"""Application startup for the native wxPython client."""

from __future__ import annotations


def main() -> None:
    import argparse

    import wx

    from accessible_ha.demo import BlankEntityController, DemoEntityController
    from accessible_ha.gui.main_frame import MainFrame

    parser = argparse.ArgumentParser(description="Accessible Home Assistant desktop client")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="start with sample Home Assistant data instead of a blank disconnected list",
    )
    args = parser.parse_args()

    app = wx.App(redirect=False)
    app.SetAppName("Accessible Home Assistant")
    app.SetVendorName("Kieran Little")
    controller = DemoEntityController() if args.demo else BlankEntityController()
    frame = MainFrame(controller)
    frame.Show()
    wx.CallAfter(frame.activate_initial_focus)
    wx.CallAfter(frame.restore_saved_connection)
    app.MainLoop()


if __name__ == "__main__":
    main()
