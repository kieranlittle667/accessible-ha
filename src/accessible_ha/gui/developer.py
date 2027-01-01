"""Accessible equivalents of Home Assistant Developer Tools."""

from __future__ import annotations

import json
from collections.abc import Callable

import wx
from wx.lib.scrolledpanel import ScrolledPanel

from accessible_ha.action_yaml import ActionYamlError, dump, dump_action, load, parse_action
from accessible_ha.gui.dialogs import AccessibleDialog, show_status
from accessible_ha.gui.lists import MENU_TYPEAHEAD_RESET_SECONDS, AfterPause, set_rows, type_to_find
from accessible_ha.gui.network_task import NetworkTaskCancelled, run_network_task
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.models import Entity


class DeveloperToolsDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title="Developer Tools", size=(580, 380))
        self.client = client
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Choose a tool and press Open."
                ),
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Tools:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.tools = wx.ListBox(
            self,
            choices=[
                "Actions",
                "States",
                "Events",
                "Template",
            ],
            style=wx.LB_SINGLE,
        )
        self.tools.SetName("Developer tools")
        self.tools.SetSelection(0)
        sizer.Add(self.tools, 1, wx.ALL | wx.EXPAND, 10)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        open_button = wx.Button(self, label="&Open selected tool...")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        buttons.Add(open_button, 0, wx.RIGHT, 8)
        buttons.Add(close_button, 0)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        open_button.Bind(wx.EVT_BUTTON, self.on_open)
        self.tools.Bind(wx.EVT_LISTBOX_DCLICK, self.on_open)
        type_to_find(self.tools, MENU_TYPEAHEAD_RESET_SECONDS)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.tools.SetFocus()

    def on_open(self, _event: wx.CommandEvent) -> None:
        selection = self.tools.GetSelection()
        if selection == 0:
            dialog: wx.Dialog = ActionRunnerDialog(self, self.client)
        elif selection == 1:
            dialog = StatesDialog(self, self.client)
        elif selection == 2:
            dialog = EventRunnerDialog(self, self.client)
        else:
            dialog = TemplateDialog(self, self.client)
        dialog.ShowModal()
        dialog.Destroy()
        self.tools.SetFocus()


class ActionField:
    """One of an action's fields. Leaving it empty, or at Not set, leaves it out."""

    def __init__(self, parent: wx.Window, sizer: wx.Sizer, name: str, label: str, info: dict[str, object]) -> None:
        self.selector = info.get("selector")
        kind, options = _selector(self.selector)
        self.values: list[object] = []  # what each choice after Not set sends
        self.media_type: wx.TextCtrl | None = None
        choices: list[str] = []
        if kind == "boolean":
            self.values, choices = [True, False], ["Yes", "No"]
        elif kind == "select" and not options.get("multiple") and not options.get("custom_value"):
            for option in options.get("options") or ():
                value = option.get("value") if isinstance(option, dict) else option
                self.values.append(value)
                choices.append(str(option.get("label") or value) if isinstance(option, dict) else str(option))
        required = ", required" if info.get("required") else ""
        name = f" ({name})" if name else ""

        def add(control_label: str, make: Callable[[], wx.Window]) -> wx.Window:
            # The label has to be made first, as Windows names a control after the one before it.
            sizer.Add(wx.StaticText(parent, label=f"{control_label}{required}{name}:"), 0, wx.TOP, 6)
            control = make()
            control.SetName(f"{control_label}{required}")
            sizer.Add(control, 0, wx.TOP | wx.EXPAND, 4)
            return control

        if self.values:
            self.control = add(label, lambda: wx.Choice(parent, choices=["Not set", *choices]))
            self.control.SetSelection(0)
        elif kind == "media":
            self.control = add(f"{label} content ID, such as a web address", lambda: wx.TextCtrl(parent))
            self.media_type = add(f"{label} content type, such as music or video/mp4", lambda: wx.TextCtrl(parent))
        else:
            style = wx.TE_PASSWORD if kind == "text" and options.get("type") == "password" else 0
            self.control = add(label, lambda: wx.TextCtrl(parent, style=style))

    def value(self) -> object:
        """What to send, or None to leave the field out."""
        if self.values:
            index = self.control.GetSelection()
            return self.values[index - 1] if index > 0 else None
        text = self.control.GetValue().strip()
        if self.media_type is not None:
            media = {"media_content_id": text, "media_content_type": self.media_type.GetValue().strip()}
            return {key: item for key, item in media.items() if item} or None
        return _field_value(text, self.selector) if text else None

    def set_value(self, value: object) -> bool:
        """Show a value. False, leaving the field empty, if it can't be shown exactly."""
        if value is None:
            return False
        if self.values:
            for index, choice in enumerate(self.values, 1):
                if choice == value and type(choice) is type(value):
                    self.control.SetSelection(index)
                    return True
            return False
        if self.media_type is not None:
            parts = value if isinstance(value, dict) else {}
            self.control.SetValue(str(parts.get("media_content_id") or ""))
            self.media_type.SetValue(str(parts.get("media_content_type") or ""))
        else:
            self.control.SetValue(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
        if json.dumps(self.value()) == json.dumps(value):
            return True
        self.control.SetValue("")
        if self.media_type is not None:
            self.media_type.SetValue("")
        return False


class ActionRunnerDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title="Run an Action", size=(760, 710))
        self.client = client
        self.actions: list[tuple[str, str, dict[str, object]]] = []
        self.entities: list[Entity] = []
        self.areas: list[tuple[str, str]] = []
        self.devices: list[tuple[str, str]] = []
        self.texts: dict[str, str] = {}  # Home Assistant's names and descriptions, by translation key
        self._listed_domains: frozenset[str] | None | str = "nothing listed"  # what the targets were listed for
        self.target_choices: list[tuple[str, str]] = []  # (data key, id) matching list rows after "No target"
        self.field_controls: dict[str, ActionField] = {}
        outer = wx.BoxSizer(wx.VERTICAL)
        self.yaml_mode = wx.CheckBox(self, label="Edit as &YAML")
        outer.Add(self.yaml_mode, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        self.form = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self.form, label="&Actions:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.action_list = wx.ListBox(self.form, style=wx.LB_SINGLE)
        self.action_list.SetMinSize((200, 110))
        self.action_list.SetName("Available actions")
        sizer.Add(self.action_list, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self.form, label="A&bout this action:"), 0, wx.LEFT | wx.RIGHT, 10)
        self.about = wx.TextCtrl(self.form, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 60))
        self.about.SetName("About this action")
        sizer.Add(self.about, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self.form, label="&Target:"), 0, wx.LEFT | wx.RIGHT, 10)
        # A minimum width too, or every layout measures the text of every target.
        self.target_list = wx.ListBox(self.form, style=wx.LB_SINGLE, size=(200, 90))
        self.target_list.SetMinSize((200, 90))
        self.target_list.SetName("Action target")
        sizer.Add(self.target_list, 0, wx.ALL | wx.EXPAND, 10)
        # Some actions have more fields than fit. It scrolls to the one with the focus.
        self.fields_panel = ScrolledPanel(self.form, size=(-1, 110))
        self.fields_panel.SetMinSize((-1, 110))
        self.fields_sizer = wx.BoxSizer(wx.VERTICAL)
        self.fields_panel.SetSizer(self.fields_sizer)
        sizer.Add(self.fields_panel, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        sizer.Add(
            wx.StaticText(self.form, label="Additional &data, YAML or JSON (optional):"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )
        self.data = _code_box(self.form, "{}", size=(-1, 60))
        self.data.SetName("Additional action data, YAML or JSON")
        sizer.Add(self.data, 0, wx.ALL | wx.EXPAND, 10)
        self.form.SetSizer(sizer)
        outer.Add(self.form, 1, wx.EXPAND)

        self.yaml_panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self.yaml_panel, label="Action YA&ML:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.yaml = _code_box(self.yaml_panel)
        self.yaml.SetName("Action YAML")
        sizer.Add(self.yaml, 1, wx.ALL | wx.EXPAND, 10)
        self.yaml_panel.SetSizer(sizer)
        self.yaml_panel.Hide()
        outer.Add(self.yaml_panel, 1, wx.EXPAND)

        self.status = wx.StaticText(self, label="")
        outer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.finish_layout(outer, self.action_list)
        # The window stays open after running, to hear how it went and change something.
        self.FindWindow(wx.ID_OK).SetLabel("&Run")
        self.FindWindow(wx.ID_CANCEL).SetLabel("&Close")
        self.action_pause = AfterPause(self, lambda: self.on_action_change(None))
        self.action_list.Bind(wx.EVT_LISTBOX, lambda _event: self.action_pause.request())
        self.action_list.Bind(wx.EVT_KILL_FOCUS, self.on_leave_actions)
        type_to_find(self.action_list)
        type_to_find(self.target_list)
        self.yaml_mode.Bind(wx.EVT_CHECKBOX, self.on_yaml_mode)
        self.Bind(wx.EVT_BUTTON, self.on_run, id=wx.ID_OK)
        self.load_actions()

    def load_actions(self) -> None:
        try:
            descriptions, self.entities = run_network_task(
                self, lambda: (self.client.action_descriptions(), self.client.states()),
                "Loading actions and targets...",
            )
            self.areas, self.devices, self.texts = [], [], {}
            try:
                registries, texts = run_network_task(
                    self, lambda: (
                        _or_none(self.client.target_registries),
                        _or_none(lambda: self.client.translations("services", sorted(descriptions))),
                    ), "Loading areas, devices and descriptions...")
                if isinstance(registries, tuple) and len(registries) == 2:
                    self.areas, self.devices = registries
                if isinstance(texts, dict):
                    self.texts = texts
            except HomeAssistantRequestError:
                pass  # Cancelled. Entity targets still work.
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            return
        self.actions = []
        for domain, domain_actions in descriptions.items():
            if not isinstance(domain_actions, dict):
                continue
            for action, description in domain_actions.items():
                details = description if isinstance(description, dict) else {}
                self.actions.append((str(domain), str(action), details))
        self.actions.sort(key=lambda entry: f"{entry[0]}.{entry[1]}".casefold())
        set_rows(self.action_list, [f"{domain}.{action}" for domain, action, _details in self.actions],
                 0 if self.actions else wx.NOT_FOUND)
        if self.actions:
            self.on_action_change(None)

    def selected_action(self) -> tuple[str, str, dict[str, object]] | None:
        index = self.action_list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.actions):
            return None
        return self.actions[index]

    def on_leave_actions(self, event: wx.FocusEvent) -> None:
        self.action_pause.finish()  # the targets and fields must be ready to move to
        event.Skip()

    def on_action_change(self, _event: wx.CommandEvent | None) -> None:
        selected = self.selected_action()
        if selected is None:
            return
        domain, action, details = selected
        self._list_targets(_target_domains(details))
        for child in self.fields_panel.GetChildren():
            child.Destroy()
        self.fields_sizer.Clear()
        self.field_controls = {}

        def text(info: dict[str, object], key: str, kind: str) -> str:
            found = info.get(kind) or self.texts.get(f"component.{domain}.services.{action}{key}.{kind}")
            return " ".join(found.split()) if isinstance(found, str) else ""

        about = [text(details, "", "name"), text(details, "", "description")]
        for field_name, info in _action_fields(details.get("fields")):
            key = f".fields.{field_name}"
            label = text(info, key, "name") or field_name.replace("_", " ").title()
            self.field_controls[field_name] = ActionField(
                self.fields_panel, self.fields_sizer, field_name, label, info)
            description = text(info, key, "description")
            if description:
                about.append(f"{label}: {description}")
        self.about.SetValue("\n".join(line for line in about if line) or "Home Assistant has no description.")
        self.fields_panel.Show(bool(self.field_controls))  # empty, Tab could still stop on it
        self.form.Layout()
        self.fields_panel.SetupScrolling(scroll_x=False)

    def _list_targets(self, domains: set[str] | None) -> None:
        listed_for = None if domains is None else frozenset(domains)
        if listed_for == self._listed_domains:
            self.target_list.SetSelection(0)
            return
        self._listed_domains = listed_for
        labels = ["No target"]
        self.target_choices = []
        if domains is not None:
            entities = [entity for entity in self.entities if not domains or entity.domain in domains]
            labels += [entity.spoken_label() for entity in entities]
            self.target_choices += [("entity_id", entity.entity_id) for entity in entities]
            # Home Assistant acts on the matching entities in an area or device, so any
            # action with a target takes both, even if its description only lists entities.
            labels += [f"Area: {name}" for _id, name in self.areas]
            self.target_choices += [("area_id", area_id) for area_id, _name in self.areas]
            labels += [f"Device: {name}" for _id, name in self.devices]
            self.target_choices += [("device_id", device_id) for device_id, _name in self.devices]
        set_rows(self.target_list, labels, 0)

    def _from_form(self) -> tuple[str, str, dict[str, object], dict[str, object]] | None:
        """The (domain, action, target, data) filled in, or None after saying what's wrong."""
        self.action_pause.finish()
        selected = self.selected_action()
        if selected is None:
            show_status(self.status, "Choose an action.")
            self.action_list.SetFocus()
            return None
        data = _data_object(self.data, self.status)
        if data is None:
            return None
        target: dict[str, object] = {}
        target_index = self.target_list.GetSelection()
        if 0 < target_index <= len(self.target_choices):
            key, identifier = self.target_choices[target_index - 1]
            target[key] = identifier
        for name, field in self.field_controls.items():
            value = field.value()
            if value is not None:
                data[name] = value
        return selected[0], selected[1], target, data

    def _from_yaml(self) -> tuple[str, str, dict[str, object], dict[str, object]] | None:
        try:
            return parse_action(self.yaml.GetValue())
        except ActionYamlError as error:
            _show_yaml_error(self.yaml, self.status, error)
            return None

    def on_yaml_mode(self, _event: wx.CommandEvent) -> None:
        """Carry what's been entered over to the other way of editing it."""
        self.status.SetLabel("")
        use_yaml = self.yaml_mode.GetValue()
        if use_yaml:
            entered = self._from_form()
            if entered is None:
                self.yaml_mode.SetValue(False)
                return
            domain, action, target, data = entered
            # Nothing chosen yet, so leave the box empty to paste into.
            untouched = self.action_list.GetSelection() == 0 and not target and not data
            self.yaml.SetValue("" if untouched else dump_action(f"{domain}.{action}", target, data))
        elif self.yaml.GetValue().strip():
            entered = self._from_yaml()
            if entered is None or not self._fill_form(*entered):
                self.yaml_mode.SetValue(True)
                return
        self.form.Show(not use_yaml)
        self.yaml_panel.Show(use_yaml)
        self.Layout()

    def _fill_form(self, domain: str, action: str, target: dict[str, object], data: dict[str, object]) -> bool:
        index = self.action_list.FindString(f"{domain}.{action}")
        if index == wx.NOT_FOUND:
            show_status(self.status, f"{domain}.{action} isn't in the list of actions, so it can only be edited as YAML.")
            return False
        self.action_list.SetSelection(index)
        self.on_action_change(None)
        remaining = {**data, **target}
        for row, (key, identifier) in enumerate(self.target_choices, 1):
            if len(target) == 1 and target.get(key) in (identifier, [identifier]):
                self.target_list.SetSelection(row)
                del remaining[key]
                break
        for name, field in self.field_controls.items():
            if name in remaining and field.set_value(remaining[name]):
                del remaining[name]
        self.data.SetValue(dump(remaining) if remaining else "{}")  # whatever has no control of its own
        return True

    def on_run(self, _event: wx.CommandEvent) -> None:
        entered = self._from_yaml() if self.yaml_mode.GetValue() else self._from_form()
        if entered is None:
            return
        domain, action, target, data = entered
        details = next((entry[2] for entry in self.actions if entry[:2] == (domain, action)), {})
        payload = {**data, **target}
        name = f"{domain}.{action}"
        self.status.SetLabel("")
        try:
            if not isinstance(details.get("response"), dict):
                run_network_task(self, lambda: self.client.call_developer_action(domain, action, payload),
                                 "Running action...")
                show_status(self.status, f"{name} ran.")
                return
            result = run_network_task(self, lambda: self.client.call_developer_action(
                domain, action, payload, return_response=True), "Running action...")
        except NetworkTaskCancelled as error:
            show_status(self.status, str(error))  # it may still have run
            return
        except HomeAssistantRequestError as error:
            show_status(self.status, f"{name} failed: {error}")
            return
        self.status.SetLabel(f"{name} ran.")
        self._show_response(result)

    def _show_response(self, result: object) -> None:
        dialog = wx.Dialog(self, title="Action response", size=(700, 500))
        sizer = wx.BoxSizer(wx.VERTICAL)
        output = wx.TextCtrl(dialog, value=dump(result) if result else "The action ran, but sent no response.",
                             style=wx.TE_MULTILINE | wx.TE_READONLY)
        output.SetName("Action response")
        sizer.Add(output, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(dialog.CreateStdDialogButtonSizer(wx.OK), 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        dialog.SetSizer(sizer)
        output.SetFocus()
        try:
            dialog.ShowModal()
        finally:
            dialog.Destroy()


class StatesDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title="Developer States", size=(760, 610))
        self.client = client
        self.all_entities: list[Entity] = []
        self.entities: list[Entity] = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Inspect live represented states. Setting a state changes Home "
                    "Assistant's representation and does not directly control the device."
                ),
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Filter:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.filter = wx.TextCtrl(self)
        self.filter.SetName("Filter states")
        sizer.Add(self.filter, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Entities:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.list.SetName("Developer state entities")
        sizer.Add(self.list, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&State details:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName("Represented state details")
        sizer.Add(self.details, 1, wx.ALL | wx.EXPAND, 10)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        edit_button = wx.Button(self, label="&Set represented state...")
        refresh_button = wx.Button(self, label="&Refresh")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        for button in (edit_button, refresh_button, close_button):
            buttons.Add(button, 0, wx.RIGHT, 8)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self.list.Bind(wx.EVT_LISTBOX, lambda _event: self.show_details())
        type_to_find(self.list)
        self.filter_pause = AfterPause(self, self.apply_filter)
        self.filter.Bind(wx.EVT_TEXT, lambda _event: self.filter_pause.request())
        self.filter.Bind(wx.EVT_KILL_FOCUS, self.on_leave_filter)
        edit_button.Bind(wx.EVT_BUTTON, self.on_edit)
        refresh_button.Bind(wx.EVT_BUTTON, lambda _event: self.refresh_entities())
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.refresh_entities()
        self.list.SetFocus()

    def selected_entity(self) -> Entity | None:
        index = self.list.GetSelection()
        return self.entities[index] if index != wx.NOT_FOUND and index < len(self.entities) else None

    def refresh_entities(self) -> None:
        try:
            self.all_entities = sorted(run_network_task(self, self.client.states, "Loading entities..."),
                                       key=lambda entity: entity.name.casefold())
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            return
        self.apply_filter()

    def on_leave_filter(self, event: wx.FocusEvent) -> None:
        self.filter_pause.finish()
        event.Skip()

    def apply_filter(self) -> None:
        selected = self.selected_entity()
        query = self.filter.GetValue().strip().casefold()
        self.entities = [
            entity
            for entity in self.all_entities
            if not query
            or query in entity.name.casefold()
            or query in entity.entity_id.casefold()
        ]
        index = next(
            (index for index, entity in enumerate(self.entities)
             if selected is not None and entity.entity_id == selected.entity_id),
            0,
        )
        set_rows(self.list, [entity.spoken_label() for entity in self.entities],
                 index if self.entities else wx.NOT_FOUND)
        self.show_details()

    def show_details(self) -> None:
        entity = self.selected_entity()
        self.details.SetValue(entity.details_text() if entity else "No entities available.")

    def on_edit(self, _event: wx.CommandEvent) -> None:
        entity = self.selected_entity()
        if entity is None:
            return
        dialog = RepresentedStateEditorDialog(self, entity, self.client)
        if dialog.ShowModal() == wx.ID_OK:
            show_status(self.status, f"Represented state set for {entity.name}.")
            self.refresh_entities()
        dialog.Destroy()
        self.list.SetFocus()


class RepresentedStateEditorDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, entity: Entity, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title=f"Set represented state for {entity.name}", size=(650, 540))
        self.entity = entity
        self.client = client
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label="This changes the represented state only; it does not directly control the device.",
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&State:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.state = wx.TextCtrl(self, value=entity.state)
        self.state.SetName("New represented state")
        sizer.Add(self.state, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Attributes, YAML or JSON:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.attributes = _code_box(self, json.dumps(entity.attributes, indent=2, sort_keys=True))
        self.attributes.SetName("Represented state attributes, YAML or JSON")
        sizer.Add(self.attributes, 1, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.finish_layout(sizer, self.state)
        self.Bind(wx.EVT_BUTTON, self.on_save, id=wx.ID_OK)

    def on_save(self, _event: wx.CommandEvent) -> None:
        if not self.state.GetValue().strip():
            show_status(self.status, "Enter a state value.")
            self.state.SetFocus()
            return
        attributes = _data_object(self.attributes, self.status)
        if attributes is None:
            return
        try:
            state = self.state.GetValue().strip()
            run_network_task(self, lambda: self.client.set_state(self.entity.entity_id, state, attributes),
                             "Setting represented state...")
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            return
        self.EndModal(wx.ID_OK)


class EventRunnerDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title="Fire Home Assistant Event", size=(650, 620))
        self.client = client
        self.events: list[tuple[str, int]] = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Events:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.event_list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.event_list.SetName("Available events")
        sizer.Add(self.event_list, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="Event &type:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.event_type = wx.TextCtrl(self)
        self.event_type.SetName("Event type")
        sizer.Add(self.event_type, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="Event &data, YAML or JSON:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.data = _code_box(self, "{}")
        self.data.SetName("Event data, YAML or JSON")
        sizer.Add(self.data, 1, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.finish_layout(sizer, self.event_list)
        self.event_list.Bind(wx.EVT_LISTBOX, self.on_event_change)
        type_to_find(self.event_list)
        self.Bind(wx.EVT_BUTTON, self.on_fire, id=wx.ID_OK)
        self.load_events()

    def load_events(self) -> None:
        try:
            self.events = run_network_task(self, self.client.event_types, "Loading events...")
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            self.event_type.SetFocus()  # An event type can still be typed.
            return
        self.event_list.Set([
            f"{name}, {count} {'listener' if count == 1 else 'listeners'}"
            for name, count in self.events
        ])
        if self.events:
            self.event_list.SetSelection(0)
            self.on_event_change(None)
        else:
            self.event_type.SetFocus()  # Nothing to choose, so start where it can be typed.

    def on_event_change(self, _event: wx.CommandEvent | None) -> None:
        index = self.event_list.GetSelection()
        if 0 <= index < len(self.events):
            self.event_type.SetValue(self.events[index][0])

    def on_fire(self, _event: wx.CommandEvent) -> None:
        event_type = self.event_type.GetValue().strip()
        if not event_type:
            show_status(self.status, "Enter an event type.")
            self.event_type.SetFocus()
            return
        data = _data_object(self.data, self.status)
        if data is None:
            return
        try:
            run_network_task(self, lambda: self.client.fire_event(event_type, data), "Firing event...")
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            return
        self.EndModal(wx.ID_OK)


def _code_box(parent: wx.Window, value: str = "", size: tuple[int, int] = (-1, -1)) -> wx.TextCtrl:
    box = wx.TextCtrl(parent, value=value, style=wx.TE_MULTILINE, size=size)
    if wx.Platform == "__WXMAC__" and hasattr(box, "OSXDisableAllSmartSubstitutions"):
        box.OSXDisableAllSmartSubstitutions()  # curly quotes would break it
    return box


def _show_yaml_error(control: wx.TextCtrl, status: wx.StaticText, error: ActionYamlError) -> None:
    show_status(status, str(error))
    if error.line is not None:
        control.SetInsertionPoint(max(control.XYToPosition(0, error.line), 0))
    control.SetFocus()


def _data_object(control: wx.TextCtrl, status: wx.StaticText) -> dict[str, object] | None:
    try:
        value = load(control.GetValue())
        if value is None:
            return {}  # left empty
        if not isinstance(value, dict):
            raise ActionYamlError("The data must be names and values, such as brightness: 50.")
    except ActionYamlError as error:
        _show_yaml_error(control, status, error)
        return None
    return value


def _or_none(operation: Callable[[], object]) -> object:
    """For extras that can be restricted or missing, and that the tool works without."""
    try:
        return operation()
    except HomeAssistantRequestError:
        return None


def _selector(selector: object) -> tuple[str | None, dict[str, object]]:
    """The kind of value a field takes, and that kind's options."""
    kind, options = next(iter(selector.items()), (None, None)) if isinstance(selector, dict) else (None, None)
    return kind, options if isinstance(options, dict) else {}


def _target_domains(details: dict[str, object]) -> set[str] | None:
    target = details.get("target")
    if not isinstance(target, dict):
        return None
    entity = target.get("entity")
    entries = entity if isinstance(entity, list) else [entity]
    domains: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        domain = entry.get("domain")
        if isinstance(domain, str):
            domains.add(domain)
        elif isinstance(domain, list):
            domains.update(str(value) for value in domain)
    return domains


def _action_fields(fields: object) -> list[tuple[str, dict[str, object]]]:
    """An action's fields in order, including those Home Assistant groups in sections."""
    found: list[tuple[str, dict[str, object]]] = []
    for name, definition in fields.items() if isinstance(fields, dict) else ():
        info = definition if isinstance(definition, dict) else {}
        if isinstance(info.get("fields"), dict):
            found.extend(_action_fields(info["fields"]))
        else:
            found.append((str(name), info))
    return found


def _field_value(value: str, selector: object = None) -> object:
    """Convert text typed into a field using the field's declared selector.

    Home Assistant describes each field's type. A text field containing 123 or
    true must stay a string; only number, boolean and structured selectors are
    converted. Without a selector, JSON is tried and plain text is the fallback.
    """
    kind, options = _selector(selector)
    if kind == "select" and options.get("multiple"):
        kind = None  # takes a list
    if kind in {"text", "entity", "device", "area", "select", "time", "date", "datetime",
                "icon", "color_temp", "template", "state", "theme", "language"}:
        return value
    if kind == "boolean":
        lowered = value.strip().casefold()
        if lowered in {"true", "yes", "on", "1"}:
            return True
        if lowered in {"false", "no", "off", "0"}:
            return False
        return value
    if kind == "number":
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if number.is_integer() else number
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


class TemplateDialog(wx.Dialog):
    """Render a Jinja template on the server and read the result."""

    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient) -> None:
        super().__init__(parent, title="Template", size=(700, 560))
        self.client = client
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Template:"), 0, wx.ALL, 10)
        self.template = wx.TextCtrl(self, value="{{ states('sun.sun') }}", style=wx.TE_MULTILINE)
        self.template.SetName("Template")
        sizer.Add(self.template, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Result:"), 0, wx.ALL, 10)
        self.result = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.result.SetName("Template result")
        sizer.Add(self.result, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        render_button = wx.Button(self, label="&Render")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        buttons.Add(render_button, 0, wx.RIGHT, 8)
        buttons.Add(close_button, 0)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        render_button.Bind(wx.EVT_BUTTON, self.on_render)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.template.SetFocus()

    def on_render(self, _event: wx.CommandEvent) -> None:
        text = self.template.GetValue()
        if not text.strip():
            show_status(self.status, "Enter a template.")
            self.template.SetFocus()
            return
        try:
            self.result.SetValue(run_network_task(
                self, lambda: self.client.render_template(text), "Rendering template..."))
        except HomeAssistantRequestError as error:
            self.result.SetValue("")
            show_status(self.status, str(error))
            self.template.SetFocus()
            return
        self.status.SetLabel("Rendered.")
        self.result.SetFocus()
