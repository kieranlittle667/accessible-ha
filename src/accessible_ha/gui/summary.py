"""What needs attention, shown once after connecting."""

from __future__ import annotations

import wx

from accessible_ha.gui.lists import set_rows, type_to_find
from accessible_ha.maintenance import SummaryRow


class StartupSummaryDialog(wx.Dialog):
    """Ends with wx.ID_OPEN to go to the selected row, or wx.ID_CLOSE."""

    def __init__(self, parent: wx.Window, rows: list[SummaryRow]) -> None:
        super().__init__(parent, title="Startup summary", size=(640, 520))
        self.rows = rows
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
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        buttons.Add(open_button, 0, wx.RIGHT, 8)
        buttons.Add(close_button, 0)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self.list.Bind(wx.EVT_LISTBOX, lambda _event: self.show_details())
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _event: self.EndModal(wx.ID_OPEN))
        type_to_find(self.list)
        open_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_OPEN))
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        open_button.SetDefault()
        set_rows(self.list, [row.label for row in rows], 0)
        self.show_details()
        self.list.SetFocus()

    def selected_row(self) -> SummaryRow:
        return self.rows[max(self.list.GetSelection(), 0)]

    def show_details(self) -> None:
        self.details.SetValue(self.selected_row().details)
