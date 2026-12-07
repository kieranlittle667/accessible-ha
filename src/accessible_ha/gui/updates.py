"""Accessible dialogs for release updates and version history."""

from __future__ import annotations

import platform
import webbrowser

import wx

from accessible_ha.updater import PROJECT_URL, Release, safe_release_page


class UpdateAvailableDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, release: Release, release_notes: str) -> None:
        super().__init__(parent, title="Update available", size=(720, 520))
        self.release = release
        manual = platform.system() == "Linux"
        self.install_id = wx.NewIdRef()
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                panel,
                label=f"accessible-ha {release.tag} is available."
                + (" Download the Linux archive from the release page and unpack it over your current copy."
                   if manual else ""),
            ),
            0,
            wx.ALL | wx.EXPAND,
            12,
        )
        notes = wx.TextCtrl(
            panel,
            value=release_notes,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        notes.SetName("Release notes")
        sizer.Add(notes, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        install = wx.Button(panel, id=self.install_id, label="&Download and install")
        release_page = wx.Button(panel, label="Open &release page")
        later = wx.Button(panel, wx.ID_CANCEL, "&Later")
        if manual:
            install.Hide()
        else:
            buttons.Add(install, 0, wx.RIGHT, 8)
        buttons.Add(release_page, 0, wx.RIGHT, 8)
        buttons.Add(later)
        sizer.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        panel.SetSizer(sizer)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        self.SetSizer(outer)
        self.SetAffirmativeId(int(self.install_id))
        self.SetEscapeId(wx.ID_CANCEL)
        self.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(int(self.install_id)), install)
        self.Bind(wx.EVT_BUTTON, self._open_release_page, release_page)
        self.CentreOnParent()
        (release_page if manual else install).SetFocus()

    def _open_release_page(self, _event: wx.CommandEvent) -> None:
        webbrowser.open(safe_release_page(self.release))


class VersionHistoryDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, release: Release, notes: str) -> None:
        super().__init__(parent, title=f"Version history - {release.version_text}", size=(720, 520))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(self, label=f"Latest release: {release.version_text}"),
            0,
            wx.ALL | wx.EXPAND,
            12,
        )
        history = wx.TextCtrl(
            self,
            value=f"Latest release: {release.version_text}\n\n{notes}",
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        history.SetName(f"Version history {release.version_text}")
        sizer.Add(history, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        release_page = wx.Button(self, label="Open &release page")
        all_releases = wx.Button(self, label="Open &all releases")
        close = wx.Button(self, wx.ID_OK, "&Close")
        buttons.Add(release_page, 0, wx.RIGHT, 8)
        buttons.Add(all_releases, 0, wx.RIGHT, 8)
        buttons.Add(close)
        sizer.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizer(sizer)
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_OK)
        self.Bind(
            wx.EVT_BUTTON,
            lambda _event: webbrowser.open(safe_release_page(release)),
            release_page,
        )
        self.Bind(
            wx.EVT_BUTTON,
            lambda _event: webbrowser.open(f"{PROJECT_URL}/releases"),
            all_releases,
        )
        self.CentreOnParent()
        close.SetFocus()
