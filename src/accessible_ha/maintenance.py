"""What needs attention in Home Assistant: repairs, updates, integrations, batteries and unavailable entities."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import re
from typing import TYPE_CHECKING

from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_commands import ignore_repair, list_config_entries, list_repairs
from accessible_ha.models import Entity

if TYPE_CHECKING:
    from accessible_ha.homeassistant.live_controller import LiveEntityController

SEVERITIES = ("critical", "error", "warning")
DEFAULT_BATTERY_LEVEL = 20
# The states of an integration that isn't working, in Home Assistant's words, the worst first.
PROBLEM_STATES = {
    "setup_error": "failed to set up",
    "migration_error": "migration error",
    "failed_unload": "failed to unload",
    "setup_retry": "failed setup, will retry",
    "not_loaded": "not loaded",
}
RELOADABLE_STATES = {"setup_error", "setup_retry", "not_loaded"}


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
class IntegrationProblem:
    """An integration that has been set up but isn't working."""

    entry_id: str
    name: str
    integration: str
    state: str
    reason: str

    @property
    def summary(self) -> str:
        state = PROBLEM_STATES[self.state]
        return state if self.integration == self.name else f"{self.integration}, {state}"

    @property
    def can_reload(self) -> bool:
        return self.state in RELOADABLE_STATES

    def details(self) -> str:
        lines = [self.name, f"Integration: {self.integration}",
                 f"State: {PROBLEM_STATES[self.state]}", f"Reason: {self.reason or 'not given, check the logs'}"]
        if not self.can_reload:
            lines.append("Restart Home Assistant to try this integration again.")
        return "\n".join(lines)


@dataclass(slots=True)
class LowBattery:
    entity: Entity
    level: float | None  # None if it only reports that it's low

    @property
    def summary(self) -> str:
        text = "low" if self.level is None else f"{self.level:g}%"
        return text if self.entity.area == "Unassigned" else f"{text}, {self.entity.area}"

    def details(self, integration: str) -> str:
        lines = [self.entity.name, f"Battery: {'low' if self.level is None else f'{self.level:g}%'}"]
        if self.entity.area != "Unassigned":
            lines.append(f"Area: {self.entity.area}")
        if integration:
            lines.append(f"Integration: {integration}")
        return "\n".join([*lines, f"Entity: {self.entity.entity_id}"])


@dataclass(slots=True)
class SummaryRow:
    """Something to show after connecting, and where to find it."""

    label: str
    details: str
    section: str  # an Administration category, or "Updates"
    item_id: str
    repair: Repair | None = None


def set_repair_ignored(client, issue: dict[str, object], ignore: bool) -> None:
    client.websocket_command(ignore_repair(1, _text(issue, "domain"), _text(issue, "issue_id"), ignore))


def repair_link(issue: dict[str, object], base_url: str) -> str:
    """Where a repair says to read more, which can be a page in Home Assistant itself."""
    link = _text(issue, "learn_more_url")
    if link.startswith("homeassistant://"):
        link = "/" + link.removeprefix("homeassistant://")
    if link.startswith("/"):
        return base_url.rstrip("/") + link
    return link if link.startswith(("https://", "http://")) else ""


def load_repairs(client) -> list[Repair]:
    """Repairs with Home Assistant's own titles and descriptions, the most serious first."""
    data = client.websocket_command(list_repairs(1))
    issues = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(issues, list):
        raise HomeAssistantRequestError("Home Assistant returned an invalid repairs list.")
    issues = [issue for issue in issues if isinstance(issue, dict)]
    texts = translations(client, "issues", (_text(issue, "domain") for issue in issues))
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
        return readable(found, placeholders if isinstance(placeholders, dict) else {})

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
    lines.append("Can be fixed: choose Fix" if issue.get("is_fixable") else "Home Assistant has no automatic fix for this")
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


def integration_problems(client) -> list[IntegrationProblem]:
    """Integrations that aren't working, leaving out any that are disabled or were never added."""
    data = client.websocket_command(list_config_entries(1))
    if not isinstance(data, list):
        raise HomeAssistantRequestError("Home Assistant returned an invalid integrations list.")
    entries = [
        entry for entry in data
        if isinstance(entry, dict) and _text(entry, "state") in PROBLEM_STATES and _text(entry, "entry_id")
        and not entry.get("disabled_by") and entry.get("source") != "ignore"
    ]
    names = integration_names(client, (_text(entry, "domain") for entry in entries))
    texts = translations(client, "exceptions", (
        _reason_domain(entry) for entry in entries if _text(entry, "error_reason_translation_key")))
    problems = []
    for entry in entries:
        domain = _text(entry, "domain")
        integration = names.get(domain, domain or "Unknown integration")
        key = f"component.{_reason_domain(entry)}.exceptions.{_text(entry, 'error_reason_translation_key')}.message"
        placeholders = entry.get("error_reason_translation_placeholders")
        reason = readable(texts.get(key) or _text(entry, "reason"),
                           placeholders if isinstance(placeholders, dict) else {})
        problems.append(IntegrationProblem(
            _text(entry, "entry_id"), _text(entry, "title") or integration, integration, _text(entry, "state"), reason))
    states = list(PROBLEM_STATES)
    return sorted(problems, key=lambda problem: (states.index(problem.state), problem.name.casefold()))


def _reason_domain(entry: dict[str, object]) -> str:
    return _text(entry, "error_reason_translation_domain") or _text(entry, "domain")


def low_batteries(entities: Iterable[Entity], level: int = DEFAULT_BATTERY_LEVEL) -> list[LowBattery]:
    """Batteries at or below a level, the lowest first, then any that only say they're low."""
    found = []
    for entity in entities:
        if entity.hidden or entity.attributes.get("device_class") != "battery":
            continue
        if entity.domain == "binary_sensor" and entity.state == "on":
            found.append(LowBattery(entity, None))
        elif entity.domain == "sensor":
            try:
                charge = float(entity.state)
            except ValueError:
                continue  # unavailable or unknown
            if charge <= level:
                found.append(LowBattery(entity, charge))
    return sorted(found, key=lambda battery: (
        battery.level is None, battery.level or 0, battery.entity.name.casefold()))


def startup_summary(controller: LiveEntityController, wanted: set[str]) -> tuple[list[SummaryRow], str]:
    """Rows for whatever was asked for, and why any of it couldn't be read."""
    rows: list[SummaryRow] = []
    problem = ""
    entities = controller.cached_entities()
    if "repairs" in wanted:
        try:
            rows += [
                SummaryRow(f"{repair.title}, repair, {repair.severity}", repair.details, "Repairs", repair.item_id,
                           repair)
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
    titles = translations(client, "title", wanted)
    return {
        integration: titles.get(f"component.{integration}.title") or integration.replace("_", " ")
        for integration in wanted
    }


def translations(client, category: str, integrations: Iterable[str]) -> dict[str, str]:
    wanted = sorted({integration for integration in integrations if integration})
    if not wanted:
        return {}
    try:
        texts = client.translations(category, wanted)
    except HomeAssistantRequestError:
        return {}  # the internal names still say something
    return texts if isinstance(texts, dict) else {}


def readable(text: str, placeholders: dict[str, object]) -> str:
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
