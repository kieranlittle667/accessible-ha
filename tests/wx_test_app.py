import time
from collections.abc import Callable

import wx


def get_wx_app() -> wx.App:
    app = wx.GetApp()
    if app is None:
        app = wx.App(False)
    return app


def wait_until(ready: Callable[[], object], seconds: float = 5) -> None:
    """Run events until something has happened. Timers need a real event loop, not wx.Yield."""
    deadline = time.monotonic() + seconds
    loop = wx.GUIEventLoop()

    def check() -> None:
        if ready() or time.monotonic() > deadline:
            loop.Exit()
        else:
            wx.CallLater(5, check)

    wx.CallLater(5, check)
    loop.Run()
    assert ready(), "Timed out waiting."


def run_events(seconds: float = 0.1) -> None:
    """Give anything still on its way time to arrive."""
    end = time.monotonic() + seconds
    wait_until(lambda: time.monotonic() >= end)
