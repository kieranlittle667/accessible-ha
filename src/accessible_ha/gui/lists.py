"""What the app's lists share: typing to find a row, quick filling, and waiting for a pause."""

from __future__ import annotations

from collections.abc import Callable
import threading
import time
from typing import Any

import wx

# Letters typed within this long of each other spell out a name.
TYPEAHEAD_RESET_SECONDS = 1.0
# Shorter in lists of places to go, where people also press one letter after another to move about.
MENU_TYPEAHEAD_RESET_SECONDS = 0.3
# How long to stay on a row before slow work for it starts.
PAUSE_MS = 150


class TypeAhead:
    """Finds the row for each letter typed in a list."""

    def __init__(self, pause: float = TYPEAHEAD_RESET_SECONDS) -> None:
        self.pause = pause
        self.text = ""
        self.last_at: float | None = None

    def in_progress(self, now: float | None = None) -> bool:
        """True while a name may be only part typed, when Space belongs to the name."""
        if not self.text or self.last_at is None:
            return False
        return (time.monotonic() if now is None else now) - self.last_at <= TYPEAHEAD_RESET_SECONDS

    def find(self, labels: list[str], current: int, character: str, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        if self.last_at is None or now - self.last_at > self.pause:
            self.text = ""
        self.last_at = now
        letter = character.casefold()
        query = f"{self.text}{letter}"
        names = [label.casefold() for label in labels]
        index = wx.NOT_FOUND
        if self.text and self.text != letter:
            # More of the same name can keep to the current row.
            index = _next_name(names, query, max(current, 0))
        if index == wx.NOT_FOUND:
            # A letter by itself, or one that doesn't continue the name, moves on to the next match.
            query = letter
            index = _next_name(names, query, current + 1)
        self.text = "" if index == wx.NOT_FOUND else query
        return index


def _next_name(names: list[str], prefix: str, start: int) -> int:
    """The first name from start onwards, wrapping round, that begins with prefix."""
    for position in (*range(start, len(names)), *range(min(start, len(names)))):
        if names[position].startswith(prefix):
            return position
    return wx.NOT_FOUND


def type_to_find(target: wx.ListBox, pause: float = TYPEAHEAD_RESET_SECONDS) -> TypeAhead:
    """Let a name be typed in a list. A plain Windows list only takes one letter at a time."""
    typeahead = TypeAhead(pause)

    def on_char(event: wx.KeyEvent) -> None:
        key = event.GetUnicodeKey()
        character = chr(key) if key > 32 or key == 32 and typeahead.in_progress() else ""
        if not character.isprintable() or not character or event.HasModifiers():
            event.Skip()
            return
        index = typeahead.find(target.GetStrings(), target.GetSelection(), character)
        if index in (wx.NOT_FOUND, target.GetSelection()):
            return
        target.SetSelection(index)
        # Selecting a row from code sends no event, so tell the dialog as an arrow key would.
        selected = wx.CommandEvent(wx.wxEVT_LISTBOX, target.GetId())
        selected.SetEventObject(target)
        selected.SetInt(index)
        target.GetEventHandler().ProcessEvent(selected)

    target.Bind(wx.EVT_CHAR, on_char)
    return typeahead


def set_rows(target: wx.ListBox, labels: list[str], selection: int = wx.NOT_FOUND) -> None:
    """Replace a list's rows. Redrawing for each one makes a long list take a second or more."""
    target.Freeze()
    try:
        target.Set(labels)
        if selection != wx.NOT_FOUND:
            target.SetSelection(selection)
    finally:
        target.Thaw()


class AfterPause:
    """Runs an action once requests for it stop, so passing over a row costs nothing."""

    def __init__(self, window: wx.Window, action: Callable[[], None]) -> None:
        self.window = window
        self.action = action
        self.timer: wx.CallLater | None = None

    def request(self) -> None:
        self.cancel()
        self.timer = wx.CallLater(PAUSE_MS, self.finish)

    def cancel(self) -> None:
        if self.timer is not None:
            self.timer.Stop()
            self.timer = None

    def finish(self) -> None:
        """Do it now if it's still waiting."""
        if self.timer is None:
            return
        self.cancel()
        if self.window:  # False once wx has destroyed it
            self.action()


def load_in_background(
    window: wx.Window, operation: Callable[[], Any], done: Callable[[Any, Exception | None], None]
) -> None:
    """Call done(result, error) when the operation ends, unless the window has gone by then."""

    def finish(result: Any, error: Exception | None) -> None:
        if window:
            done(result, error)

    def work() -> None:
        try:
            result, error = operation(), None
        except Exception as caught:
            result, error = None, caught
        if wx.GetApp() is not None:  # None if the app closed first
            wx.CallAfter(finish, result, error)

    threading.Thread(target=work, daemon=True).start()
