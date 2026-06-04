"""Native macOS context menu bridge for VoiceOver's show-menu command."""

from __future__ import annotations

from ctypes import c_void_p
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from accessible_ha.gui.main_frame import MainFrame


_TargetClass = None


class MacNativeContextMenu:
    def __init__(self, frame: MainFrame) -> None:
        self.frame = frame
        self._appkit = None
        self._objc = None
        self._target = None
        self._view = None
        self._menu_targets = []
        self._menu = None

    def install(self) -> bool:
        try:
            import AppKit  # type: ignore[import-not-found]
            import objc  # type: ignore[import-not-found]
        except ImportError:
            return False

        handle = self.frame.item_list.GetHandle()
        if not handle:
            return False

        self._appkit = AppKit
        self._objc = objc
        self._view = objc.objc_object(c_void_p=int(handle))
        self._menu_targets = self._discover_menu_targets(self._view)
        target_class = _target_class(AppKit.NSObject, objc)
        self._target = target_class.alloc().init()
        self._target.setBridge_(self)
        self.refresh()
        return True

    def refresh(self) -> None:
        if self._appkit is None or self._target is None or not self._menu_targets:
            return

        item = self.frame.selected_item()
        if item is None:
            self._menu = None
            self._set_menu(None)
            return

        menu = self._appkit.NSMenu.alloc().initWithTitle_("Actions")
        for action in self.frame.context_actions_for_item(item):
            menu_item = self._appkit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                action,
                "performContextMenuAction:",
                "",
            )
            menu_item.setTarget_(self._target)
            menu_item.setRepresentedObject_(action)
            menu.addItem_(menu_item)

        self._menu = menu
        self._set_menu(menu)

    def perform(self, action: str) -> None:
        item = self.frame.selected_item()
        if item is None:
            return
        self.frame.execute_item_context_action(item, action)

    def _discover_menu_targets(self, view) -> list:
        targets = []
        for candidate in (
            view,
            _call_if_available(view, "contentView"),
            _call_if_available(view, "documentView"),
        ):
            if candidate is None or any(candidate is target for target in targets):
                continue
            if _responds_to(candidate, "setMenu:"):
                targets.append(candidate)
        return targets

    def _set_menu(self, menu) -> None:
        for target in self._menu_targets:
            target.setMenu_(menu)


def _call_if_available(target, selector: str):
    method_name = selector.rstrip(":")
    if not hasattr(target, method_name):
        return None
    try:
        return getattr(target, method_name)()
    except Exception:
        return None


def _responds_to(target, selector: str) -> bool:
    try:
        return bool(target.respondsToSelector_(selector))
    except Exception:
        return hasattr(target, selector.rstrip(":") + "_")


def _target_class(ns_object, objc):
    global _TargetClass
    if _TargetClass is not None:
        return _TargetClass

    class AccessibleHAContextMenuTarget(ns_object):
        @objc.python_method
        def setBridge_(self, bridge):
            self._bridge = bridge

        def performContextMenuAction_(self, sender):
            self._bridge.perform(str(sender.representedObject()))

    _TargetClass = AccessibleHAContextMenuTarget
    return _TargetClass
