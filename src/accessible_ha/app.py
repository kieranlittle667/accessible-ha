"""Application startup for the native wxPython client."""

from __future__ import annotations


def main() -> None:
    import argparse
    import os
    from pathlib import Path
    import sys

    from accessible_ha.linux import restore_library_path
    from accessible_ha.tls import use_bundled_certificates

    # This must come first. Modules that make HTTPS requests, such as the updater, set up
    # their connection when imported, with whatever certificates are trusted by then.
    use_bundled_certificates()
    restore_library_path()

    from accessible_ha.updater import (
        apply_update_from_command_line, cleanup_stale_updaters, remove_old_versions_in_background,
    )

    if sys.argv[1:] == ["--check-tls"]:
        # Used by the packaging smoke test: one verified HTTPS request, then exit.
        from urllib.error import HTTPError
        from urllib.request import Request

        from accessible_ha.updater import urlopen  # the same connection an update check uses

        try:
            with urlopen(Request("https://api.github.com/", headers={"User-Agent": "accessible-ha"}), timeout=30) as reply:
                print(f"HTTPS check passed ({reply.status}).")
        except HTTPError as error:  # any HTTP answer, such as a rate limit, means the certificate verified
            print(f"HTTPS check passed (HTTP {error.code}).")
        return
    if apply_update_from_command_line(sys.argv[1:]):
        return
    cleanup_stale_updaters()
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # Programs the app starts, such as a web browser, share its working folder,
        # and would keep the app folder from being moved or deleted.
        os.chdir(Path.home())

    import wx

    from accessible_ha.demo import BlankEntityController, DemoEntityController
    from accessible_ha.gui.main_frame import MainFrame

    parser = argparse.ArgumentParser(description="accessible-ha desktop client")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="start with sample Home Assistant data instead of a blank disconnected list",
    )
    args = parser.parse_args()

    app = wx.App(redirect=False)
    # Keep the legacy wx configuration namespace so upgrades retain settings.
    app.SetAppName("accessible-ha")
    app.SetVendorName("Kieran Little")
    controller = DemoEntityController() if args.demo else BlankEntityController()
    frame = MainFrame(controller)
    frame.Show()
    wx.CallAfter(frame.activate_initial_focus)
    if not args.demo:
        wx.CallAfter(frame.report_last_update)
        wx.CallAfter(frame.restore_saved_connection)
        wx.CallAfter(frame.start_automatic_update_checks)
        wx.CallAfter(remove_old_versions_in_background)
    app.MainLoop()


if __name__ == "__main__":
    main()
