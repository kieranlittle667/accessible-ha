"""Application startup for the native wxPython client."""

from __future__ import annotations


def main() -> None:
    import wx

    from accessible_ha.demo import DemoEntityController
    from accessible_ha.gui.main_frame import MainFrame

    app = wx.App(redirect=False)
    app.SetAppName("Accessible Home Assistant")
    app.SetVendorName("Kieran Little")
    frame = MainFrame(DemoEntityController())
    frame.Show()
    wx.CallAfter(frame.activate_initial_focus)
    wx.CallAfter(frame.restore_saved_connection)
    app.MainLoop()


if __name__ == "__main__":
    main()
