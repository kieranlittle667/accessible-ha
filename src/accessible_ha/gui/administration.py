"""Keyboard-first administration dialogs for Home Assistant configuration."""

from __future__ import annotations

import json
from typing import Callable

import wx
from accessible_ha.gui.network_task import run_network_task

from accessible_ha.administration import (
    ADMIN_SECTIONS,
    LIVE_ADMIN_SECTIONS,
    AdministrationItem,
    DemoAdministrationController,
    LiveAdministrationController,
    trace_label,
)
from accessible_ha.gui.dialogs import AccessibleDialog, show_status
from accessible_ha.gui.repairs import fix_repair, open_repair_link
from accessible_ha.gui.lists import (
    MENU_TYPEAHEAD_RESET_SECONDS, AfterPause, load_in_background, set_rows, type_to_find,
)
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError


class ConfigurationEditorDialog(AccessibleDialog):
    def __init__(
        self, parent: wx.Window, section: str, item: AdministrationItem | None = None
    ) -> None:
        verb = "Edit" if item else "Add"
        super().__init__(parent, title=f"{verb} {section}", size=(640, 520))
        self.section = section
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Name:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.name = wx.TextCtrl(self, value=item.name if item else "")
        self.name.SetName("Name")
        sizer.Add(self.name, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(
            wx.StaticText(self, label="&Configuration:"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )
        initial = item.configuration_text() if item else "{}"
        self.configuration = wx.TextCtrl(self, value=initial, style=wx.TE_MULTILINE)
        self.configuration.SetName("Configuration")
        sizer.Add(self.configuration, 1, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.finish_layout(sizer, self.name)
        self.Bind(wx.EVT_BUTTON, self._validate, id=wx.ID_OK)

    def _validate(self, _event: wx.CommandEvent) -> None:
        if not self.name.GetValue().strip():
            show_status(self.status, "A name is required.")
            self.name.SetFocus()
            return
        try:
            configuration = json.loads(self.configuration.GetValue())
        except json.JSONDecodeError as error:
            show_status(self.status, f"Configuration is invalid: {error.msg}.")
            self.configuration.SetFocus()
            return
        if not isinstance(configuration, dict):
            show_status(self.status, "Configuration must be a JSON object.")
            self.configuration.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def values(self) -> tuple[str, dict[str, object]]:
        configuration = json.loads(self.configuration.GetValue())
        return self.name.GetValue().strip(), configuration


class LiveJsonEditorDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, item: AdministrationItem, configuration: dict[str, object]) -> None:
        super().__init__(parent, title=f"Edit {item.name}", size=(700, 600))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Configuration:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.configuration = wx.TextCtrl(
            self,
            value=json.dumps(configuration, indent=2, sort_keys=True),
            style=wx.TE_MULTILINE,
        )
        self.configuration.SetName(f"Configuration for {item.name}")
        sizer.Add(self.configuration, 1, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.finish_layout(sizer, self.configuration)
        self.Bind(wx.EVT_BUTTON, self._validate, id=wx.ID_OK)

    def _validate(self, _event: wx.CommandEvent) -> None:
        try:
            configuration = json.loads(self.configuration.GetValue())
        except json.JSONDecodeError as error:
            show_status(self.status, f"Configuration is invalid: {error.msg}.")
            self.configuration.SetFocus()
            return
        if not isinstance(configuration, dict):
            show_status(self.status, "Configuration must be a JSON object.")
            self.configuration.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def value(self) -> dict[str, object]:
        return json.loads(self.configuration.GetValue())


class TraceDialog(wx.Dialog):
    """Read why an automation or script did, or did not, do something."""

    def __init__(self, parent: wx.Window, controller: LiveAdministrationController,
                 item: AdministrationItem, runs: list[dict[str, object]]) -> None:
        super().__init__(parent, title=f"Traces for {item.name}", size=(720, 600))
        self.controller = controller
        self.item = item
        self.runs = runs
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Recent runs, newest first:"), 0, wx.ALL, 10)
        self.run_list = wx.ListBox(self, choices=[trace_label(run) for run in runs], style=wx.LB_SINGLE)
        self.run_list.SetName("Recent runs")
        sizer.Add(self.run_list, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&What happened:"), 0, wx.ALL, 10)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName("Trace details")
        sizer.Add(self.details, 2, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="" if runs else "Home Assistant has no recent runs recorded.")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        sizer.Add(close_button, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self._loading: object | None = None  # identifies the trace being waited for
        self.run_pause = AfterPause(self, self.show_selected)
        self.run_list.Bind(wx.EVT_LISTBOX, self.on_run_change)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        if runs:
            self.run_list.SetSelection(0)
            self.show_selected()
        self.run_list.SetFocus()

    def on_run_change(self, _event: wx.CommandEvent) -> None:
        self._loading = None  # a trace still on its way is for another run
        self.details.SetValue("Loading trace...")
        self.run_pause.request()

    def show_selected(self) -> None:
        index = self.run_list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.runs):
            return
        run_id = str(self.runs[index]["run_id"])
        self._loading = loading = object()
        self.details.SetValue("Loading trace...")

        def loaded(text: str | None, error: Exception | None) -> None:
            if self._loading is not loading:
                return
            self._loading = None
            self.details.SetValue(text or "")
            if error is not None:
                show_status(self.status, str(error))
            else:
                # The text changing isn't read out, so say so if that's where the focus is.
                show_status(self.status, "Trace loaded." if self.details.HasFocus() else "")

        load_in_background(self, lambda: self.controller.trace_text(self.item, run_id), loaded)


class AdministrationDialog(wx.Dialog):
    def __init__(
        self,
        parent: wx.Window,
        controller: DemoAdministrationController,
        announce: Callable[[str], None],
    ) -> None:
        super().__init__(parent, title="Administration Centre", size=(760, 610))
        self.controller = controller
        self.announce = announce
        self.items: list[AdministrationItem] = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Sample administration items are shown until you connect to Home Assistant."
                ),
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Manage:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.section = wx.Choice(self, choices=list(ADMIN_SECTIONS))
        self.section.SetName("Administration category")
        self.section.SetSelection(0)
        sizer.Add(self.section, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Items:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.list.SetName("Configuration items")
        sizer.Add(self.list, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Details:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName("Configuration details")
        sizer.Add(self.details, 1, wx.ALL | wx.EXPAND, 10)

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.add_button = wx.Button(self, label="&Add...")
        self.edit_button = wx.Button(self, label="&Edit...")
        self.delete_button = wx.Button(self, label="&Delete...")
        self.perform_button = wx.Button(self, label="&Run or update")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        for button in (
            self.add_button,
            self.edit_button,
            self.delete_button,
            self.perform_button,
            close_button,
        ):
            buttons.Add(button, 0, wx.RIGHT, 8)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()

        self.section.Bind(wx.EVT_CHOICE, self.on_section_change)
        self.list.Bind(wx.EVT_LISTBOX, self.on_item_change)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self.on_edit)
        type_to_find(self.list)
        self.add_button.Bind(wx.EVT_BUTTON, self.on_add)
        self.edit_button.Bind(wx.EVT_BUTTON, self.on_edit)
        self.delete_button.Bind(wx.EVT_BUTTON, self.on_delete)
        self.perform_button.Bind(wx.EVT_BUTTON, self.on_perform)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.refresh_items()
        self.section.SetFocus()

    def selected_section(self) -> str:
        return self.section.GetStringSelection()

    def selected_item(self) -> AdministrationItem | None:
        selection = self.list.GetSelection()
        if selection == wx.NOT_FOUND or selection >= len(self.items):
            return None
        return self.items[selection]

    def refresh_items(self, keep_id: str | None = None) -> None:
        self.items = self.controller.items(self.selected_section())
        self.list.Set([item.spoken_label() for item in self.items])
        if self.items:
            index = next(
                (i for i, item in enumerate(self.items) if item.item_id == keep_id),
                0,
            )
            self.list.SetSelection(index)
        self.show_details()

    def show_details(self) -> None:
        item = self.selected_item()
        self.details.SetValue(item.configuration_text() if item else "No items in this category.")

    def on_section_change(self, _event: wx.CommandEvent) -> None:
        self.refresh_items()

    def on_item_change(self, _event: wx.CommandEvent) -> None:
        self.show_details()

    def on_add(self, _event: wx.CommandEvent) -> None:
        dialog = ConfigurationEditorDialog(self, self.selected_section())
        if dialog.ShowModal() == wx.ID_OK:
            name, configuration = dialog.values()
            result = self.controller.create(self.selected_section(), name, configuration)
            self.refresh_items()
            self._report(result)
        dialog.Destroy()

    def on_edit(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None:
            return
        dialog = ConfigurationEditorDialog(self, item.section, item)
        if dialog.ShowModal() == wx.ID_OK:
            name, configuration = dialog.values()
            result = self.controller.update(item, name, configuration)
            self.refresh_items(item.item_id)
            self._report(result)
        dialog.Destroy()

    def on_delete(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None:
            return
        confirmation = wx.MessageDialog(
            self,
            f"Delete {item.name} from {item.section.lower()}?",
            "Confirm deletion",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        if confirmation.ShowModal() == wx.ID_YES:
            result = self.controller.delete(item)
            self.refresh_items()
            self._report(result)
        confirmation.Destroy()

    def on_perform(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None:
            return
        result = self.controller.perform(item)
        self.refresh_items(item.item_id)
        self._report(result)

    def _report(self, message: str) -> None:
        self.status.SetLabel(message)
        self.list.SetFocus()
        self.announce(message)


class LiveAdministrationDialog(wx.Dialog):
    EMPTY = {
        "Repairs": "No repairs needed.",
        "Integrations with problems": "No integrations with problems.",
        "Low batteries": "No low batteries.",
        "Maintenance": "No unavailable entities.",
    }

    def __init__(
        self,
        parent: wx.Window,
        controller: LiveAdministrationController,
        announce: Callable[[str], None],
        section: str = LIVE_ADMIN_SECTIONS[0],
        item_id: str | None = None,
    ) -> None:
        super().__init__(parent, title="Administration Centre", size=(760, 610))
        self.controller = controller
        self.announce = announce
        self.items: list[AdministrationItem] = []
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="Manage your Home Assistant setup."), 0, wx.ALL | wx.EXPAND, 10)
        columns = wx.BoxSizer(wx.HORIZONTAL)
        categories = wx.BoxSizer(wx.VERTICAL)
        categories.Add(wx.StaticText(self, label="&Manage:"), 0, wx.BOTTOM, 4)
        self.section = wx.ListBox(self, choices=list(LIVE_ADMIN_SECTIONS), style=wx.LB_SINGLE)
        self.section.SetName("Administration categories")
        self.section.SetStringSelection(section)
        categories.Add(self.section, 1, wx.EXPAND)
        columns.Add(categories, 0, wx.ALL | wx.EXPAND, 10)
        records = wx.BoxSizer(wx.VERTICAL)
        records.Add(wx.StaticText(self, label="&Items:"), 0, wx.BOTTOM, 4)
        self.list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.list.SetName("Administration items")
        records.Add(self.list, 1, wx.EXPAND)
        columns.Add(records, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(columns, 1, wx.EXPAND)
        sizer.Add(wx.StaticText(self, label="&Details:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName("Item details")
        sizer.Add(self.details, 1, wx.ALL | wx.EXPAND, 10)
        actions = wx.WrapSizer(wx.HORIZONTAL)
        self.edit_button = wx.Button(self, label="&Edit...")
        self.trace_button = wx.Button(self, label="&Traces...")

        self.run_button = wx.Button(self, label="R&un")
        self.toggle_button = wx.Button(self, label="E&nable or disable")
        self.new_button = wx.Button(self, label="&New...")
        self.delete_button = wx.Button(self, label="&Delete...")

        self.dismiss_button = wx.Button(self, label="D&ismiss")
        self.fix_button = wx.Button(self, label="&Fix...")
        self.link_button = wx.Button(self, label="M&ore information")
        self.ignore_button = wx.Button(self, label="I&gnore")
        self.reload_button = wx.Button(self, label="Re&load")
        self.refresh_button = wx.Button(self, label="&Refresh")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        for button in (
            self.edit_button,
            self.trace_button,

            self.run_button,
            self.toggle_button,
            self.new_button,
            self.delete_button,

            self.dismiss_button,
            self.fix_button,
            self.link_button,
            self.ignore_button,
            self.reload_button,
            self.refresh_button,
            close_button,
        ):
            actions.Add(button, 0, wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(actions, 0, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self._loading: object | None = None  # identifies the category being waited for
        self.section_pause = AfterPause(self, self._load_section)
        self.section.Bind(wx.EVT_LISTBOX, self.on_section_change)
        self.list.Bind(wx.EVT_LISTBOX, self.on_item_change)
        type_to_find(self.section, MENU_TYPEAHEAD_RESET_SECONDS)
        type_to_find(self.list)
        self.edit_button.Bind(wx.EVT_BUTTON, self.on_edit)
        self.trace_button.Bind(wx.EVT_BUTTON, self.on_traces)

        self.run_button.Bind(wx.EVT_BUTTON, self.on_run)
        self.toggle_button.Bind(wx.EVT_BUTTON, self.on_toggle)
        self.new_button.Bind(wx.EVT_BUTTON, self.on_new)
        self.delete_button.Bind(wx.EVT_BUTTON, self.on_delete)

        self.dismiss_button.Bind(wx.EVT_BUTTON, self.on_dismiss)
        self.fix_button.Bind(wx.EVT_BUTTON, self.on_fix)
        self.link_button.Bind(wx.EVT_BUTTON, self.on_link)
        self.ignore_button.Bind(wx.EVT_BUTTON, self.on_ignore)
        self.reload_button.Bind(wx.EVT_BUTTON, self.on_reload)
        self.refresh_button.Bind(wx.EVT_BUTTON, self.on_refresh)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.refresh_items(item_id)
        # Opened at an item, start on it. Otherwise start with the categories.
        (self.section if item_id is None else self.list).SetFocus()

    def selected_section(self) -> str:
        return self.section.GetStringSelection()

    def selected_item(self) -> AdministrationItem | None:
        index = self.list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.items):
            return None
        return self.items[index]

    def _empty_text(self) -> str:
        return self.EMPTY.get(self.selected_section(), "No items in this category.")

    def refresh_items(self, keep_id: str | None = None) -> None:
        self.section_pause.cancel()
        self._loading = None
        try:
            section = self.selected_section()
            self.items = run_network_task(self, lambda: self.controller.items(section), "Loading administration...")
        except HomeAssistantRequestError as error:
            self.items = []
            self.status.SetLabel(str(error))
            self.announce(str(error))
        self._show_items(keep_id)

    def _show_items(self, keep_id: str | None = None) -> None:
        index = next((index for index, item in enumerate(self.items) if item.item_id == keep_id), 0)
        set_rows(self.list, [item.spoken_label() for item in self.items], index if self.items else wx.NOT_FOUND)
        self.show_details()

    def show_details(self) -> None:
        item = self.selected_item()
        if item is not None:
            self.details.SetValue(item.configuration_text())
        else:
            self.details.SetValue("Loading..." if self._loading else self._empty_text())
        self.edit_button.Enable(bool(item and self.controller.can_edit(item)))
        self.trace_button.Enable(bool(item and self.controller.can_trace(item)))

        self.run_button.Enable(bool(item and self.controller.can_run(item)))
        self.toggle_button.Enable(bool(item and self.controller.can_toggle(item)))
        self.delete_button.Enable(bool(item and self.controller.can_edit(item)
                                        and item.section != "Dashboards"))
        self.new_button.Enable(self.selected_section() in {"Automations", "Scripts"})

        self.dismiss_button.Enable(bool(item and self.controller.can_dismiss(item)))
        self.fix_button.Enable(bool(item and self.controller.can_fix(item)))
        self.link_button.Enable(bool(item and self.controller.has_link(item)))
        self.ignore_button.Enable(bool(item and self.controller.can_ignore(item)))
        for button, label in (
            (self.ignore_button, "Stop i&gnoring" if item and self.controller.is_ignored(item) else "I&gnore"),
            (self.dismiss_button, "Clear &warnings" if item and self.controller.is_warnings(item) else "D&ismiss"),
        ):
            if button.GetLabel() != label:
                button.SetLabel(label)
                self.Layout()
        self.reload_button.Enable(bool(item and self.controller.can_reload(item)))

    def on_section_change(self, _event: wx.CommandEvent) -> None:
        """Load the category once the user stops on it, without a dialog in the way."""
        self._loading = object()  # whatever is still on its way is for another category
        self.items = []
        self.status.SetLabel("")
        set_rows(self.list, ["Loading..."], 0)
        self.show_details()
        self.section_pause.request()

    def _load_section(self) -> None:
        section, loading = self.selected_section(), self._loading

        def loaded(items: list[AdministrationItem] | None, error: Exception | None) -> None:
            if self._loading is not loading:
                return
            self._loading = None
            self.items = items or []
            self._show_items()
            if error is not None:
                show_status(self.status, str(error))
            elif not self.items and self.list.HasFocus():
                self.announce(self._empty_text())

        load_in_background(self, lambda: self.controller.items(section), loaded)

    def on_item_change(self, _event: wx.CommandEvent) -> None:
        self.show_details()

    def on_edit(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None:
            return
        if not self.controller.can_edit(item):
            show_status(
                self.status,
                f"{item.name} does not expose configuration that can be edited here."
            )
            return
        try:
            configuration = run_network_task(self, lambda: self.controller.configuration(item),
                                             "Loading configuration...")
        except (HomeAssistantRequestError, ValueError) as error:
            self._report(str(error))
            return
        dialog = LiveJsonEditorDialog(self, item, configuration)
        # Declining or failing to save goes back to the editor, so the edits aren't lost.
        while dialog.ShowModal() == wx.ID_OK:
            if self._confirm_save(item):
                value = dialog.value()
                if self._saved(dialog, lambda: self.controller.save_configuration(item, value),
                               "Saving configuration...", item.item_id):
                    break
            dialog.configuration.SetFocus()
        dialog.Destroy()
        self.list.SetFocus()

    def _confirm_save(self, item: AdministrationItem) -> bool:
        confirmation = wx.MessageDialog(
            self,
            f"Save the edited configuration for {item.name}?",
            "Confirm configuration save",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        accepted = confirmation.ShowModal() == wx.ID_YES
        confirmation.Destroy()
        return accepted

    def _saved(self, editor: wx.Dialog, save: Callable[[], str], message: str,
               keep_id: str | None = None) -> bool:
        """Save from an editor dialog, which shows the problem if that fails."""
        try:
            result = run_network_task(self, save, message)
        except (HomeAssistantRequestError, ValueError) as error:
            show_status(editor.status, str(error))
            return False
        self.refresh_items(keep_id)
        self._report(result)
        return True

    def _report(self, message: str) -> None:
        self.status.SetLabel(message)
        self.announce(message)
        self.list.SetFocus()

    def on_traces(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None or not self.controller.can_trace(item):
            return
        try:
            runs = run_network_task(self, lambda: self.controller.traces(item), "Loading traces...")
        except (HomeAssistantRequestError, ValueError) as error:
            self.status.SetLabel(str(error))
            self.announce(str(error))
            return
        dialog = TraceDialog(self, self.controller, item, runs)
        dialog.ShowModal()
        dialog.Destroy()
        self.list.SetFocus()


    def _perform(self, operation, message: str, keep_id: str | None = None) -> None:
        try:
            result = run_network_task(self, operation, message)
            self.refresh_items(keep_id)
            self.status.SetLabel(result)
            self.announce(result)
        except (HomeAssistantRequestError, ValueError) as error:
            self.status.SetLabel(str(error))
            self.announce(str(error))
        self.list.SetFocus()

    def on_dismiss(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None or not self.controller.can_dismiss(item):
            return
        try:
            message = run_network_task(self, lambda: self.controller.dismiss(item), "Dismissing...")
            self.refresh_items()
            self.status.SetLabel(message)
            self.announce(message)
        except (HomeAssistantRequestError, ValueError) as error:
            self.status.SetLabel(str(error))
            self.announce(str(error))
        self.list.SetFocus()

    def on_fix(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None or not self.controller.can_fix(item):
            return
        fixed, message = fix_repair(self, self.controller.controller.client, item.configuration, item.name)
        self.refresh_items(None if fixed else item.item_id)
        self._report(message)

    def on_link(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is not None and self.controller.has_link(item):
            self._report(open_repair_link(self.controller.controller.client, item.configuration))

    def on_ignore(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is not None and self.controller.can_ignore(item):
            self._perform(lambda: self.controller.toggle_ignored(item), "Updating repair...", item.item_id)

    def on_reload(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is not None and self.controller.can_reload(item):
            self._perform(lambda: self.controller.reload(item), "Reloading integration...", item.item_id)

    def on_run(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is not None and self.controller.can_run(item):
            self._perform(lambda: self.controller.run(item), "Running...", item.item_id)

    def on_toggle(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is not None and self.controller.can_toggle(item):
            self._perform(lambda: self.controller.toggle(item), "Updating...", item.item_id)

    def on_new(self, _event: wx.CommandEvent) -> None:
        section = self.selected_section()
        if section not in {"Automations", "Scripts"}:
            return
        dialog = ConfigurationEditorDialog(self, section)
        while dialog.ShowModal() == wx.ID_OK:
            name, configuration = dialog.values()
            if self._saved(dialog, lambda: self.controller.create(section, name, configuration), "Creating..."):
                break
            dialog.configuration.SetFocus()
        dialog.Destroy()
        self.list.SetFocus()

    def on_delete(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        if item is None or not self.controller.can_edit(item) or item.section == "Dashboards":
            return
        confirmation = wx.MessageDialog(
            self,
            f"Permanently delete {item.name} from Home Assistant? This cannot be undone here.",
            "Confirm deletion",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        accepted = confirmation.ShowModal() == wx.ID_YES
        confirmation.Destroy()
        if accepted:
            self._perform(lambda: self.controller.delete(item), "Deleting...")


    def on_refresh(self, _event: wx.CommandEvent) -> None:
        try:
            run_network_task(self, self.controller.refresh, "Refreshing administration...")
            self.refresh_items()
            show_status(self.status, "Administration refreshed.")
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
        self.list.SetFocus()
