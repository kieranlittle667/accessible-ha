"""What needs attention, shown once after connecting."""

from __future__ import annotations

import wx

from accessible_ha.gui.dialogs import show_status
from accessible_ha.gui.lists import set_rows, type_to_find
from accessible_ha.gui.network_task import run_network_task
from accessible_ha.gui.repairs import fix_repair, open_repair_link
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.maintenance import Repair, SummaryRow, repair_link, set_repair_ignored


class StartupSummaryDialog(wx.Dialog):
    """Ends with wx.ID_OPEN to go to the selected row, or wx.ID_CLOSE."""

    def __init__(self, parent: wx.Window, rows: list[SummaryRow], client) -> None:
        super().__init__(parent, title="Startup summary", size=(640, 520))
        self.rows = list(rows)
        self.client = client
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Needs attention:"), 0, wx.ALL, 10)
        self.list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.list.SetName("Needs attention")
        sizer.Add(self.list, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Details:"), 0, wx.ALL, 10)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName("Details")
        sizer.Add(self.details, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        open_button = wx.Button(self, wx.ID_OPEN, "&Open")
        self.fix_button = wx.Button(self, label="&Fix...")
        self.ignore_button = wx.Button(self, label="&Ignore")
        self.link_button = wx.Button(self, label="&More information")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        for button in (open_button, self.fix_button, self.ignore_button, self.link_button):
            buttons.Add(button, 0, wx.RIGHT, 8)
        buttons.Add(close_button, 0)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self.list.Bind(wx.EVT_LISTBOX, lambda _event: self.show_details())
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _event: self.EndModal(wx.ID_OPEN))
        type_to_find(self.list)
        open_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_OPEN))
        self.fix_button.Bind(wx.EVT_BUTTON, self.on_fix)
        self.ignore_button.Bind(wx.EVT_BUTTON, self.on_ignore)
        self.link_button.Bind(wx.EVT_BUTTON, self.on_link)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        open_button.SetDefault()
        set_rows(self.list, [row.label for row in rows], 0)
        self.show_details()
        self.list.SetFocus()

    def selected_row(self) -> SummaryRow:
        return self.rows[max(self.list.GetSelection(), 0)]

    def show_details(self) -> None:
        row = self.selected_row()
        self.details.SetValue(row.details)
        repair = row.repair
        self.fix_button.Enable(repair is not None and repair.issue.get("is_fixable") is True)
        self.ignore_button.Enable(repair is not None)
        self.link_button.Enable(
            repair is not None and bool(repair_link(repair.issue, self.client.connection.base_url)))

    def on_fix(self, _event: wx.CommandEvent) -> None:
        repair = self.selected_row().repair
        fixed, message = fix_repair(self, self.client, repair.issue, repair.title)
        self._finish(repair if fixed else None, message)

    def on_ignore(self, _event: wx.CommandEvent) -> None:
        repair = self.selected_row().repair
        try:
            run_network_task(self, lambda: set_repair_ignored(self.client, repair.issue, True), "Ignoring repair...")
        except HomeAssistantRequestError as error:
            self._finish(None, str(error))
        else:
            self._finish(repair, f"Repair ignored. {repair.title}.")

    def on_link(self, _event: wx.CommandEvent) -> None:
        self._finish(None, open_repair_link(self.client, self.selected_row().repair.issue))

    def _finish(self, dealt_with: Repair | None, message: str) -> None:
        """Say how it went and take away a row that's been dealt with, closing after the last one."""
        show_status(self.status, message)
        if dealt_with is not None:
            index = self.list.GetSelection()
            del self.rows[index]
            if not self.rows:
                self.EndModal(wx.ID_CLOSE)
                return
            set_rows(self.list, [row.label for row in self.rows], min(index, len(self.rows) - 1))
            self.show_details()
        self.list.SetFocus()
