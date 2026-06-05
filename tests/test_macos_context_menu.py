import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from accessible_ha.gui import macos_context_menu
from accessible_ha.gui.macos_context_menu import MacNativeContextMenu


class MacNativeContextMenuTests(unittest.TestCase):
    def setUp(self) -> None:
        macos_context_menu._TargetClass = None

    def test_install_attaches_native_menu_to_list_view(self) -> None:
        view = FakeScrollView()
        frame = FakeFrame(view)
        with patch.dict(
            sys.modules,
            {"AppKit": fake_appkit(), "objc": fake_objc(view)},
        ):
            bridge = MacNativeContextMenu(frame)
            self.assertTrue(bridge.install())
        self.assertIsNotNone(view.menu)
        self.assertIs(view.menu, view.content.menu)
        self.assertIs(view.menu, view.document.menu)
        self.assertEqual([item.title for item in view.document.menu.items], ["Turn off", "View details"])

    def test_native_menu_action_runs_current_frame_action(self) -> None:
        view = FakeScrollView()
        frame = FakeFrame(view)
        with patch.dict(
            sys.modules,
            {"AppKit": fake_appkit(), "objc": fake_objc(view)},
        ):
            bridge = MacNativeContextMenu(frame)
            bridge.install()
            view.document.menu.items[0].target.performContextMenuAction_(view.document.menu.items[0])
        frame.execute_item_context_action.assert_called_once_with(frame.item, "Turn off")

    def test_refresh_clears_native_menu_from_all_targets_without_selection(self) -> None:
        view = FakeScrollView()
        frame = FakeFrame(view)
        with patch.dict(
            sys.modules,
            {"AppKit": fake_appkit(), "objc": fake_objc(view)},
        ):
            bridge = MacNativeContextMenu(frame)
            bridge.install()
            frame.item = None
            bridge.refresh()
        self.assertIsNone(view.menu)
        self.assertIsNone(view.content.menu)
        self.assertIsNone(view.document.menu)

    def test_install_returns_false_when_pyobjc_is_unavailable(self) -> None:
        frame = FakeFrame(FakeScrollView())
        with patch.dict(sys.modules, {"AppKit": None, "objc": None}):
            bridge = MacNativeContextMenu(frame)
            self.assertFalse(bridge.install())


class FakeFrame:
    def __init__(self, _view) -> None:
        self.item = object()
        self.item_list = Mock()
        self.item_list.GetHandle.return_value = 1234
        self.execute_item_context_action = Mock()

    def selected_item(self):
        return self.item

    def context_actions_for_item(self, _item):
        return ["Turn off", "View details"]


class FakeScrollView:
    def __init__(self) -> None:
        self.menu = None
        self.content = FakeView()
        self.document = FakeView()

    def setMenu_(self, menu) -> None:
        self.menu = menu

    def contentView(self):
        return self.content

    def documentView(self):
        return self.document

    def respondsToSelector_(self, selector) -> bool:
        return selector == "setMenu:"


class FakeView:
    def __init__(self) -> None:
        self.menu = None

    def setMenu_(self, menu) -> None:
        self.menu = menu

    def respondsToSelector_(self, selector) -> bool:
        return selector == "setMenu:"


class FakeNSObject:
    @classmethod
    def alloc(cls):
        return cls()

    def init(self):
        return self


class FakeNSMenu(FakeNSObject):
    def initWithTitle_(self, title):
        self.title = title
        self.items = []
        return self

    def addItem_(self, item) -> None:
        self.items.append(item)


class FakeNSMenuItem(FakeNSObject):
    def initWithTitle_action_keyEquivalent_(self, title, action, key_equivalent):
        self.title = title
        self.action = action
        self.key_equivalent = key_equivalent
        self.target = None
        self._represented_object = None
        return self

    def setTarget_(self, target) -> None:
        self.target = target

    def setRepresentedObject_(self, value) -> None:
        self._represented_object = value

    def representedObject(self):
        return self._represented_object


def fake_appkit():
    return SimpleNamespace(
        NSObject=FakeNSObject,
        NSMenu=FakeNSMenu,
        NSMenuItem=FakeNSMenuItem,
    )


def fake_objc(view):
    def objc_object(*_args, **_kwargs):
        return view

    return SimpleNamespace(
        objc_object=objc_object,
        python_method=lambda func: func,
    )
