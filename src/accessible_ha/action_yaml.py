"""Actions written as YAML, the way Home Assistant's own Developer tools take them."""

from __future__ import annotations

import json
import re

import yaml

# Keys an action copied from an automation can have, which make no difference to running it once.
_IGNORED_KEYS = ("alias", "metadata", "response_variable", "continue_on_error")


class ActionYamlError(ValueError):
    """Says what is wrong, and which line it's on if that is known (from 0)."""

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line


class _Loader(yaml.SafeLoader):
    """Reads plain values as Home Assistant's action editor does.

    PyYAML follows YAML 1.1, where on, off, yes and no are booleans, 12:30:00 is
    a number and 2026-01-01 is a date. The editor keeps all of those as text.
    """

    yaml_implicit_resolvers: dict = {}


for _tag, _pattern, _first in (
    ("bool", r"true|True|TRUE|false|False|FALSE", "tTfF"),
    ("int", r"[-+]?(?:0|[1-9][0-9]*)", "-+0123456789"),
    ("float", r"[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+][0-9]+)?", "-+0123456789."),
    ("null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
    ("merge", r"<<", "<"),
):
    _Loader.add_implicit_resolver(f"tag:yaml.org,2002:{_tag}", re.compile(rf"(?:{_pattern})\Z"), list(_first))


def load(text: str) -> object:
    """Read YAML or JSON into values that can be sent to Home Assistant."""
    try:
        return json.loads(text)  # YAML doesn't allow the tabs some JSON is indented with
    except ValueError:
        pass
    try:
        value = yaml.load(text, Loader=_Loader)  # nosec B506 - a SafeLoader
        return json.loads(json.dumps(value))
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        problem = error.problem or error.context or "it can't be read"
        if mark is None:
            raise ActionYamlError(f"The YAML is invalid: {problem}.") from error
        raise ActionYamlError(f"The YAML is invalid at line {mark.line + 1}: {problem}.", mark.line) from error
    except yaml.YAMLError as error:
        raise ActionYamlError(f"The YAML is invalid: {' '.join(str(error).split())}.") from error
    except (TypeError, ValueError, RecursionError) as error:
        raise ActionYamlError("The YAML has a value that can't be sent to Home Assistant.") from error


def dump(value: object) -> str:
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=float("inf"))


def dump_action(name: str, target: dict[str, object], data: dict[str, object]) -> str:
    return dump({"action": name, **({"target": target} if target else {}), "data": data})


def parse_action(text: str) -> tuple[str, str, dict[str, object], dict[str, object]]:
    """The (domain, action, target, data) of an action written as YAML."""
    value = load(text)
    if isinstance(value, list) and len(value) == 1:
        value = value[0]  # copied from an automation's list of actions
    if isinstance(value, list) and value:
        raise ActionYamlError("Enter one action at a time.")
    if not isinstance(value, dict):
        raise ActionYamlError("Enter an action, starting with a line such as action: light.turn_on.")
    step = {key: item for key, item in value.items() if key not in _IGNORED_KEYS}
    name = step.pop("action", None) or step.pop("service", None)  # service is the older name
    domain, _dot, action = name.partition(".") if isinstance(name, str) else ("", "", "")
    if not domain or not action:
        raise ActionYamlError("The YAML needs a line saying which action to run, such as action: light.turn_on.")
    target = _mapping(step.pop("target", None), "target")
    data = _mapping(step.pop("data", None), "data")
    if "entity_id" in step:  # also allowed outside target
        target.setdefault("entity_id", step.pop("entity_id"))
    if step:
        raise ActionYamlError(f"{next(iter(step))} can't be used here. Put the action's options under data.")
    return domain, action, target, data


def _mapping(value: object, key: str) -> dict[str, object]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ActionYamlError(f"The lines under {key} must be names and values, such as entity_id: light.hall.")
    return dict(value)
