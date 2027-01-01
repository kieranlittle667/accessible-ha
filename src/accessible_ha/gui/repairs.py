"""Fixing a repair, for the Administration centre and the startup summary."""

from __future__ import annotations

import threading
import webbrowser

import wx

from accessible_ha.gui.developer import ActionField
from accessible_ha.gui.dialogs import AccessibleDialog, show_status
from accessible_ha.gui.lists import set_rows, type_to_find
from accessible_ha.gui.network_task import NetworkTaskCancelled, run_network_task
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.maintenance import repair_link
from accessible_ha.repair_fix import FixStep, RepairFix


def fix_repair(parent: wx.Window, client, issue: dict[str, object], title: str) -> tuple[bool, str]:
    """Work through a repair's fix. Returns whether it was fixed, and what to say about it."""
    fix, stop = RepairFix(client, issue, title), threading.Event()
    try:
        step = run_network_task(parent, lambda: fix.start(stop), "Starting the fix...", cancelled=stop)
    except HomeAssistantRequestError as error:
        return False, str(error)
    if step.kind in ("form", "menu"):
        dialog = RepairFixDialog(parent, fix, step)
        try:
            dialog.ShowModal()
            step = dialog.step
        finally:
            dialog.Destroy()
    if step.kind in ("form", "menu"):
        # Not worth waiting for, and nothing can be done if it fails.
        threading.Thread(target=fix.cancel, daemon=True).start()
        return False, "Fix cancelled."
    return step.kind == "fixed", step.text


def open_repair_link(client, issue: dict[str, object]) -> str:
    """Open a repair's guide in the browser, and return what to say about it."""
    link = repair_link(issue, client.connection.base_url)
    if link and webbrowser.open(link):
        return "Opened in your browser."
    return "Your web browser could not be opened."


class RepairFixDialog(AccessibleDialog):
    """Closes itself once the fix is over, leaving how it ended in step."""

    def __init__(self, parent: wx.Window, fix: RepairFix, step: FixStep) -> None:
        super().__init__(parent, title="Fix repair", size=(640, 520))
        self.fix = fix
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Details:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.text = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 130))
        self.text.SetName("Details")
        sizer.Add(self.text, 1, wx.ALL | wx.EXPAND, 10)
        self.options_label = wx.StaticText(self, label="C&hoose a fix:")
        sizer.Add(self.options_label, 0, wx.LEFT | wx.RIGHT, 10)
        self.options = wx.ListBox(self, style=wx.LB_SINGLE, size=(-1, 110))
        self.options.SetName("Choose a fix")
        type_to_find(self.options)
        sizer.Add(self.options, 1, wx.ALL | wx.EXPAND, 10)
        self.fields_panel = wx.Panel(self)
        self.fields_sizer = wx.BoxSizer(wx.VERTICAL)
        self.fields_panel.SetSizer(self.fields_sizer)
        sizer.Add(self.fields_panel, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        self.fields: dict[str, ActionField] = {}
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)
        self.finish_layout(sizer, self.text)
        self.Bind(wx.EVT_BUTTON, self.on_submit, id=wx.ID_OK)
        self.show_step(step)

    def show_step(self, step: FixStep, entered: dict[str, object] | None = None) -> None:
        self.step = step
        self.SetTitle(step.title)
        self.text.SetValue(step.text)
        self.options_label.Show(bool(step.options))
        self.options.Show(bool(step.options))
        set_rows(self.options, [label for _id, label in step.options], 0 if step.options else wx.NOT_FOUND)
        for child in self.fields_panel.GetChildren():
            child.Destroy()
        self.fields_sizer.Clear()
        self.fields = {}
        for field in step.fields:
            control = ActionField(self.fields_panel, self.fields_sizer, "", field.label, field.info)
            control.set_value((entered or {}).get(field.name, field.value))
            self.fields[field.name] = control
        self.fields_panel.Show(bool(step.fields))
        self.FindWindow(wx.ID_OK).SetLabel(step.submit)
        self.Layout()
        self.text.SetFocus()
        self.status.SetLabel("")
        if step.error:
            show_status(self.status, step.error)

    def on_submit(self, _event: wx.CommandEvent) -> None:
        if self.step.kind == "menu":
            answer: dict[str, object] = {"next_step_id": self.step.options[max(self.options.GetSelection(), 0)][0]}
        else:
            values = {name: field.value() for name, field in self.fields.items()}
            answer = {name: value for name, value in values.items() if value is not None}
        stop = threading.Event()
        try:
            step = run_network_task(self, lambda: self.fix.submit(answer, stop), "Fixing...", cancelled=stop)
        except NetworkTaskCancelled as error:
            self.step = FixStep("stopped", self.step.title, str(error))  # it may still have been fixed
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            return
        else:
            if step.kind in ("form", "menu"):
                self.show_step(step, answer if step.error else None)  # to correct, not enter again
                return
            self.step = step
        self.EndModal(wx.ID_OK)
