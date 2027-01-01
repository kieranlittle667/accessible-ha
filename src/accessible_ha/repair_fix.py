"""Works through the steps Home Assistant offers to fix a repair."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event

from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.maintenance import readable, translations

PROGRESS_POLL_SECONDS = 2
ELSEWHERE = "This one has to be finished on Home Assistant's own Repairs page."


@dataclass(slots=True)
class FixField:
    name: str
    label: str
    info: dict[str, object]  # its selector, and whether it's required
    value: object = None


@dataclass(slots=True)
class FixStep:
    """What to show next. A form can have no fields, when it only asks to go ahead."""

    kind: str  # "form", "menu", or once it's over "fixed" or "stopped"
    title: str
    text: str
    fields: list[FixField] = field(default_factory=list)
    options: list[tuple[str, str]] = field(default_factory=list)  # (id, label) of each menu choice
    submit: str = "Submit"
    error: str = ""


class RepairFix:
    def __init__(self, client, issue: dict[str, object], title: str) -> None:
        self.client = client
        self.issue = issue
        self.title = title
        self.domain = str(issue.get("domain") or "")
        self._flow_id: str | None = None  # set while Home Assistant is waiting for an answer
        self._texts: dict[str, str] = {}

    def start(self, stop: Event) -> FixStep:
        self._texts = {**translations(self.client, "issues", [self.domain]),
                       **translations(self.client, "selector", [self.domain])}
        return self._next(self.client.start_repair_fix(self.domain, str(self.issue.get("issue_id"))), stop)

    def submit(self, answer: dict[str, object], stop: Event) -> FixStep:
        return self._next(self.client.submit_repair_fix(self._flow_id, answer), stop)

    def cancel(self) -> None:
        """Tell Home Assistant not to wait for an answer."""
        flow_id, self._flow_id = self._flow_id, None
        if flow_id is None:
            return
        try:
            self.client.cancel_repair_fix(flow_id)
        except HomeAssistantRequestError:
            pass  # it has already gone

    def _next(self, result: dict[str, object], stop: Event) -> FixStep:
        kind = result.get("type")
        self._flow_id = str(result.get("flow_id")) if kind not in ("create_entry", "abort") else None
        while kind == "progress" and not stop.wait(PROGRESS_POLL_SECONDS):
            result = self.client.repair_fix_step(self._flow_id)
            kind = result.get("type")
        if kind in ("create_entry", "abort"):
            self._flow_id = None
        elif stop.is_set():
            self.cancel()

        if kind == "create_entry":
            text = self._text(result, f"create_entry.{result.get('description') or 'default'}")
            if result.get("next_flow"):
                text += " There's more to set up in Home Assistant, under Settings > Devices & services."
            return FixStep("fixed", self.title, f"Repair fixed. {self.title}. {text}".strip())
        if kind == "abort":
            reason = str(result.get("reason") or "")
            text = self._text(result, f"abort.{reason}") or reason.replace("_", " ")
            return FixStep("stopped", self.title, f"The fix stopped. {text or 'Home Assistant gave no reason.'}")

        step = f"step.{result.get('step_id')}"
        title = self._text(result, f"{step}.title") or self.title
        text = self._text(result, f"{step}.description")
        if kind == "menu":
            options = result.get("menu_options")
            named = options if isinstance(options, dict) else {option: "" for option in options or ()}
            return FixStep("menu", title, text or title, options=[
                (str(option), self._text(result, f"{step}.menu_options.{option}") or str(label or option))
                for option, label in named.items()])
        schema = result.get("data_schema") or []
        if kind != "form" or any("schema" in row for row in schema):  # a step on a website, or fields in sections
            self.cancel()
            return FixStep("stopped", title, ELSEWHERE)
        errors = result.get("errors")
        return FixStep(
            "form", title, text or title,
            [self._field(result, step, row) for row in schema if row.get("type") != "constant"],
            submit=self._text(result, f"{step}.submit") or ("Next" if result.get("last_step") is False else "Submit"),
            error=" ".join(self._text(result, f"error.{error}") or str(error).replace("_", " ")
                           for error in (errors.values() if isinstance(errors, dict) else ())),
        )

    def _field(self, result: dict[str, object], step: str, row: dict[str, object]) -> FixField:
        name = str(row.get("name"))
        label = self._text(result, f"{step}.data.{name}") or name.replace("_", " ").capitalize()
        description = self._text(result, f"{step}.data_description.{name}")
        selector = row.get("selector")
        if not isinstance(selector, dict):  # how older fixes describe their fields
            kind = row.get("type")
            if kind == "select":
                options = [{"value": option[0], "label": str(option[-1])} if isinstance(option, (list, tuple))
                           else option for option in row.get("options") or ()]
                selector = {"select": {"options": options}}
            else:
                selector = {{"boolean": "boolean", "integer": "number", "float": "number"}.get(kind, "text"): {}}
        options = selector.get("select")
        if isinstance(options, dict) and options.get("translation_key"):
            prefix = f"component.{self.domain}.selector.{options['translation_key']}.options"
            selector = {"select": {**options, "options": [
                {"value": option, "label": self._texts.get(f"{prefix}.{option}") or option}
                if isinstance(option, str) else option for option in options.get("options") or ()]}}
        suggested = row.get("description")
        value = suggested.get("suggested_value") if isinstance(suggested, dict) else None
        if value is None:
            value = row.get("default")
        if value is None and "boolean" in selector and row.get("required"):
            value = False
        return FixField(name, f"{label}. {description}" if description else label,
                        {"selector": selector, "required": row.get("required")}, value)

    def _text(self, result: dict[str, object], key: str) -> str:
        issue_key = self.issue.get("translation_key") or self.issue.get("issue_id")
        found = self._texts.get(f"component.{self.domain}.issues.{issue_key}.fix_flow.{key}", "")
        placeholders: dict[str, object] = {}
        for source in (self.issue.get("translation_placeholders"), result.get("description_placeholders")):
            if isinstance(source, dict):
                placeholders.update(source)
        return readable(found, placeholders)
