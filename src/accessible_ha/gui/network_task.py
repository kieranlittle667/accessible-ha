"""Run a bounded network operation while wx continues processing native events."""

from collections.abc import Callable
import threading
from typing import TypeVar

import wx

from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError


T = TypeVar("T")


class NetworkTaskCancelled(HomeAssistantRequestError):
    """The user stopped waiting. Home Assistant may still have completed the request."""


def run_network_task(
    parent: wx.Window, operation: Callable[[], T], message: str = "Waiting for Home Assistant...",
    title: str = "Home Assistant", *, cancelled: threading.Event | None = None,
    cancel_message: str = (
        "Stopped waiting for Home Assistant. It may still have completed the request, so check before repeating it."
    ),
) -> T:
    """Wait in an accessible native modal loop, never in the wx event handler.

    The wait can be cancelled with the Cancel button or Escape so a slow or
    unreachable server never traps keyboard focus. Cancelling only stops waiting:
    closing a socket does not cancel a service or configuration save on HA, so
    the request is never retried and its eventual result is ignored. An operation
    that can stop is given the cancelled event, which is set when the wait ends.
    """
    dialog = wx.Dialog(parent, title=title)
    sizer = wx.BoxSizer(wx.VERTICAL)
    label = wx.StaticText(dialog, label=message)
    sizer.Add(label, 0, wx.ALL, 20)
    cancel = wx.Button(dialog, wx.ID_CANCEL, "&Cancel")
    sizer.Add(cancel, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
    dialog.SetSizerAndFit(sizer)
    dialog.CentreOnParent()
    dialog.SetEscapeId(wx.ID_CANCEL)
    outcome: list[T] = []
    errors: list[Exception] = []
    cancelled = cancelled or threading.Event()

    def stop_waiting(_event: wx.Event) -> None:
        if not outcome and not errors:  # otherwise it finished as Cancel was pressed
            cancelled.set()
            dialog.EndModal(wx.ID_CANCEL)

    cancel.Bind(wx.EVT_BUTTON, stop_waiting)
    dialog.Bind(wx.EVT_CLOSE, stop_waiting)

    def work() -> None:
        try:
            outcome.append(operation())
        except Exception as error:
            errors.append(error)
        if not cancelled.is_set():
            wx.CallAfter(lambda: None if cancelled.is_set() else dialog.EndModal(wx.ID_OK))

    # Start only once the modal event loop is running, including with fast mocks.
    wx.CallAfter(lambda: threading.Thread(target=work, daemon=True).start())
    try:
        dialog.ShowModal()
    finally:
        dialog.Destroy()
    if cancelled.is_set():
        raise NetworkTaskCancelled(cancel_message)
    if errors:
        raise errors[0]
    return outcome[0]
