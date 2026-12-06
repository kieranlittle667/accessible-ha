"""A read-only list of lines, for results such as calendar events."""

from __future__ import annotations

import wx


class LinesDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, title: str, heading: str, lines: list[str], empty: str) -> None:
        super().__init__(parent, title=title, size=(600, 520))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=f"&{heading}:"), 0, wx.ALL, 10)
        self.lines = wx.ListBox(self, choices=lines or [empty], style=wx.LB_SINGLE)
        self.lines.SetName(heading)
        self.lines.SetSelection(0)
        sizer.Add(self.lines, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        sizer.Add(close_button, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.lines.SetFocus()
