"""What needs attention in a Home Assistant installation: repairs, updates and unavailable entities."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import re
from typing import TYPE_CHECKING

from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_commands import list_repairs
from accessible_ha.models import Entity

if TYPE_CHECKING:
    from accessible_ha.homeassistant.live_controller import LiveEntityController

SEVERITIES = ("critical", "error", "warning")


@dataclass(slots=True)
class Repair:
    item_id: str
    title: str
    severity: str
    ignored: bool
    details: str
    issue: dict[str, object]

    @property
    def summary(self) -> str:
        return f"{self.severity}, ignored" if self.ignored else self.severity


@dataclass(slots=True)
class UnavailableEntities:
    """One integration's unavailable entities."""

    integration: str
    name: str
    offline: list[Entity] = field(default_factory=list)
    not_supplied: list[Entity] = field(default_factory=list)

    @property
    def summary(self) -> str:
        parts = []
        if self.offline:
            parts.append(f"{len(self.offline)} unavailable")
        if self.not_supplied:
            parts.append(f"{len(self.not_supplied)} not supplied")
        return ", ".join(parts)

    def details(self) -> str:
        lines = [self.name]
        if not self.integration:
            lines.append("Home Assistant doesn't say which integration these belong to.")
        if self.offline:
            lines += ["", "Unavailable:", *map(_entity_line, self.offline)]
        if self.not_supplied:
            lines += [
                "",
                "Not supplied by the integration since Home Assistant started. "
                "It may have failed to load, or these may no longer exist:",
                *map(_entity_line, self.not_supplied),
            ]
        return "\n".join(lines)


@dataclass(slots=True)
class SummaryRow:
    """Something to show after connecting, and where to find it."""

    label: str
    details: str
    section: str  # an Administration category, or "Updates"
    item_id: str


def load_repairs(client) -> list[Repair]:
    """Repairs with Home Assistant's own titles and descriptions, the most serious first."""
    data = client.websocket_command(list_repairs(1))
    issues = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(issues, list):
        raise HomeAssistantRequestError("Home Assistant returned an invalid repairs list.")
    issues = [issue for issue in issues if isinstance(issue, dict)]
    texts = _translations(client, "issues", (_text(issue, "domain") for issue in issues))
    names = integration_names(client, (_integration(issue) for issue in issues))
    repairs = [_repair(issue, texts, names) for issue in issues]
    return sorted(repairs, key=lambda repair: (
        repair.ignored,
        SEVERITIES.index(repair.severity) if repair.severity in SEVERITIES else len(SEVERITIES),
        repair.title.casefold(),
    ))


def _repair(issue: dict[str, object], texts: dict[str, str], names: dict[str, str]) -> Repair:
    domain = _text(issue, "domain") or "unknown"
    key = _text(issue, "translation_key") or _text(issue, "issue_id") or "issue"
    severity = _text(issue, "severity") or "unknown"
    prefix = f"component.{domain}.issues.{key}"
    placeholders = issue.get("translation_placeholders")

    def text(*names_to_try: str) -> str:
        found = next((texts[name] for name in names_to_try if texts.get(name)), "")
        return _readable(found, placeholders if isinstance(placeholders, dict) else {})

    title = text(f"{prefix}.title") or f"{domain}: {key.replace('_', ' ')}"
    # A repair with a fix keeps its description in the first step of the fix.
    description = text(
        f"{prefix}.description",
        f"{prefix}.fix_flow.step.init.description",
        f"{prefix}.fix_flow.step.confirm.description",
    )
    integration = _integration(issue)
    lines = [title, f"Integration: {names.get(integration, integration or 'unknown')}", f"Severity: {severity}"]
    if issue.get("ignored"):
        lines.append("Ignored")
    if description:
        lines += ["", description, ""]
    if issue.get("is_fixable"):
        lines.append("Can be fixed from Home Assistant's Repairs page")
    if issue.get("breaks_in_ha_version"):
        lines.append(f"Stops working in Home Assistant {issue['breaks_in_ha_version']}")
    if issue.get("learn_more_url"):
        lines.append(f"More information: {issue['learn_more_url']}")
    return Repair(
        f"{domain}/{issue.get('issue_id', key)}", title, severity, bool(issue.get("ignored")),
        "\n".join(lines).strip(), dict(issue),
    )


def unavailable_entities(client, entities: Iterable[Entity]) -> list[UnavailableEntities]:
    """Unavailable entities by integration, with the ones it isn't supplying kept apart."""
    platforms = getattr(client, "entity_platforms", {})
    platforms = platforms if isinstance(platforms, dict) else {}
    unavailable = [entity for entity in entities if entity.state == "unavailable"]
    names = integration_names(client, (platforms.get(entity.entity_id, "") for entity in unavailable))
    groups: dict[str, UnavailableEntities] = {}
    for entity in unavailable:
        integration = platforms.get(entity.entity_id, "")
        group = groups.setdefault(integration, UnavailableEntities(
            integration, names.get(integration, integration) if integration else "Unknown integration"))
        # Home Assistant marks entities it only knows from its own records as restored.
        (group.not_supplied if entity.attributes.get("restored") else group.offline).append(entity)
    return sorted(groups.values(), key=lambda group: (not group.integration, group.name.casefold()))


def startup_summary(controller: LiveEntityController, wanted: set[str]) -> tuple[list[SummaryRow], str]:
    """Rows for whatever was asked for, and why any of it couldn't be read."""
    rows: list[SummaryRow] = []
    problem = ""
    entities = controller.cached_entities()
    if "repairs" in wanted:
        try:
            rows += [
                SummaryRow(f"{repair.title}, repair, {repair.severity}", repair.details, "Repairs", repair.item_id)
                for repair in load_repairs(controller.client) if not repair.ignored
            ]
        except HomeAssistantRequestError as error:
            problem = f"Could not check for repairs. {error}"
    if "updates" in wanted:
        rows += [
            SummaryRow(entity.spoken_label(), entity.details_text(), "Updates", entity.entity_id)
            for entity in entities.in_domains("update") if entity.state == "on" and not entity.hidden
        ]
    if "unavailable" in wanted:
        rows += [
            SummaryRow(f"{group.name}, {group.summary}", group.details(), "Maintenance", group.integration)
            for group in unavailable_entities(controller.client, entities.all())
        ]
    return rows, problem


def integration_names(client, integrations: Iterable[str]) -> dict[str, str]:
    """What Home Assistant calls each integration, such as Philips Hue for hue."""
    wanted = {integration for integration in integrations if integration}
    titles = _translations(client, "title", wanted)
    return {
        integration: titles.get(f"component.{integration}.title") or integration.replace("_", " ")
        for integration in wanted
    }


def _translations(client, category: str, integrations: Iterable[str]) -> dict[str, str]:
    wanted = sorted({integration for integration in integrations if integration})
    if not wanted:
        return {}
    try:
        texts = client.translations(category, wanted)
    except HomeAssistantRequestError:
        return {}  # the internal names still say something
    return texts if isinstance(texts, dict) else {}


def _readable(text: str, placeholders: dict[str, object]) -> str:
    """Fill in a translated text and take out the Markdown a screen reader would read aloud."""
    text = re.sub(r"\{(\w+)\}", lambda match: str(placeholders.get(match[1], match[0])), text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 (\2)", text)
    return text.replace("**", "").replace("`", "").strip()


def _entity_line(entity: Entity) -> str:
    line = f"{entity.name}, {entity.entity_id}"
    if entity.area != "Unassigned":
        line += f", {entity.area}"
    return f"{line}, hidden" if entity.hidden else line


def _integration(issue: dict[str, object]) -> str:
    return _text(issue, "issue_domain") or _text(issue, "domain")


def _text(issue: dict[str, object], key: str) -> str:
    value = issue.get(key)
    return value if isinstance(value, str) else ""
