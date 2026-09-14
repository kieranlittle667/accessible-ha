"""Run a bounded network operation while wx continues processing native events."""

from collections.abc import Callable
import threading
from typing import TypeVar

import wx


T = TypeVar("T")


def run_network_task(parent: wx.Window, operation: Callable[[], T], message: str = "Waiting for Home Assistant...") -> T:
    """Wait in an accessible native modal loop, never in the wx event handler.

    There is deliberately no retry or cancellation of submitted operations:
    closing a socket does not cancel a service or configuration save on HA.
    Transport timeouts bound the worker. Only the worker calls ``operation``.
    """
    dialog = wx.Dialog(parent, title="Home Assistant", style=wx.DEFAULT_DIALOG_STYLE & ~wx.CLOSE_BOX)
    sizer = wx.BoxSizer(wx.VERTICAL)
    label = wx.StaticText(dialog, label=message)
    sizer.Add(label, 0, wx.ALL, 20)
    dialog.SetSizerAndFit(sizer)
    dialog.CentreOnParent()
    dialog.SetEscapeId(wx.ID_NONE)
    dialog.Bind(wx.EVT_CLOSE, lambda event: event.Veto() if event.CanVeto() else None)
    outcome: list[T] = []
    errors: list[Exception] = []

    def work() -> None:
        try:
            outcome.append(operation())
        except Exception as error:
            errors.append(error)
        wx.CallAfter(dialog.EndModal, wx.ID_OK)

    # Start only once the modal event loop is running, including with fast mocks.
    wx.CallAfter(lambda: threading.Thread(target=work, daemon=True).start())
    try:
        dialog.ShowModal()
    finally:
        dialog.Destroy()
    if errors:
        raise errors[0]
    return outcome[0]
