"""Talk to Home Assistant's Assist agent with a plain text box and a transcript list."""

from __future__ import annotations

import wx

from accessible_ha.gui.dialogs import show_status
from accessible_ha.gui.network_task import run_network_task
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient


class AssistDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, client: HomeAssistantRestClient, announce=None) -> None:
        super().__init__(parent, title="Assist", size=(640, 520))
        self.client = client
        self.announce = announce or (lambda _message: None)
        self.conversation_id: str | None = None
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Conversation:"), 0, wx.ALL, 10)
        self.transcript = wx.ListBox(self, style=wx.LB_SINGLE)
        self.transcript.SetName("Conversation")
        sizer.Add(self.transcript, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="&Ask or tell Assist:"), 0, wx.ALL, 10)
        self.entry = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.entry.SetName("Ask or tell Assist")
        sizer.Add(self.entry, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        send_button = wx.Button(self, label="&Send")
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        buttons.Add(send_button, 0, wx.RIGHT, 8)
        buttons.Add(close_button, 0)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        self.entry.Bind(wx.EVT_TEXT_ENTER, self.on_send)
        send_button.Bind(wx.EVT_BUTTON, self.on_send)
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.entry.SetFocus()

    def on_send(self, _event: wx.CommandEvent) -> None:
        text = self.entry.GetValue().strip()
        if not text:
            show_status(self.status, "Type something to say to Assist.")
            self.entry.SetFocus()
            return
        try:
            speech, self.conversation_id = run_network_task(
                self, lambda: self.client.assist(text, self.conversation_id), "Asking Assist...")
        except HomeAssistantRequestError as error:
            show_status(self.status, str(error))
            self.entry.SetFocus()
            return
        self.transcript.Append(f"You: {text}")
        self.transcript.Append(f"Assist: {speech}")
        self.transcript.SetSelection(self.transcript.GetCount() - 1)
        self.entry.SetValue("")
        show_status(self.status, "")
        self.announce(speech)
        self.entry.SetFocus()
