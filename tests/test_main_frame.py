import random
import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.demo import BlankEntityController, DemoEntityController
from accessible_ha.gui.main_frame import GLOBAL_HOTKEY_KEY, MainFrame, SAVED_INSTANCE_URL_KEY
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import ActivityEntry, Entity
from accessible_ha.updater import Release, ReleaseAsset
from tests.wx_test_app import get_wx_app


class MainFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def setUp(self) -> None:
        self.config = MemoryConfig()

    def _destroy_frame(self, frame: MainFrame) -> None:
        if frame:
            frame.Destroy()
        wx.Yield()

    def test_main_navigation_uses_views_and_items_lists(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        self.assertEqual(frame.views.GetString(0), "Logbook")
        self.assertIn("Lights", frame.views.GetStrings())
        self.assertNotIn("System", frame.views.GetStrings())
        self.assertNotIn("Scenes and scripts", frame.views.GetStrings())
        self.assertEqual(
            frame.views.GetStrings()[1:],
            sorted(frame.views.GetStrings()[1:], key=str.casefold),
        )
        self.assertFalse(hasattr(frame, "notebook"))
        frame.Destroy()

    def test_logbook_is_initial_view_and_contains_activity_entries(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        self.assertIsInstance(frame.selected_item(), ActivityEntry)
        self.assertEqual(frame.current_view(), "Logbook")
        frame.Destroy()

    def test_blank_startup_has_no_demo_entities(self) -> None:
        frame = MainFrame(BlankEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        self.assertEqual(frame.status_bar.GetStatusText(1), "Instance: Not connected")
        self.assertEqual(frame.item_list.GetCount(), 0)
        self.assertEqual(frame.entity_collection.all(), [])
        self.assertIn("Not connected", frame.status_bar.GetStatusText())
        frame.Destroy()

    def test_views_can_be_reordered_and_restored(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.views.SetSelection(0)
        frame.move_selected_view(1)
        self.assertEqual(frame.views.GetString(1), "Logbook")
        frame.Destroy()
        restored = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, restored)
        self.assertEqual(restored.views.GetString(1), "Logbook")
        restored.Destroy()

    def test_new_views_join_a_saved_order_alphabetically(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        self.config.Write("view_order_v2", "Switches|Logbook|Areas|Scenes|Sensors")
        self.assertEqual(
            frame._load_view_order(["Logbook", "Areas", "Buttons", "Scenes", "Scripts", "Sensors", "Sun", "Switches"]),
            ["Switches", "Logbook", "Areas", "Buttons", "Scenes", "Scripts", "Sensors", "Sun"],
        )
        frame.Destroy()

    def test_shift_f1_checks_for_updates(self) -> None:
        with patch.object(MainFrame, "on_check_for_updates") as check:
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            self.assertIn("Shift+F1", frame.check_updates_menu_item.GetItemLabel())
            frame.ProcessEvent(
                wx.CommandEvent(wx.wxEVT_MENU, frame.check_updates_menu_item.GetId())
            )
            check.assert_called_once()

    def test_rebuilding_views_reuses_native_menu_ids(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        original_ids = [int(item_id) for item_id in frame.view_menu_ids]

        for _ in range(100):
            frame.rebuild_view_list(frame.current_view())

        self.assertEqual([int(item_id) for item_id in frame.view_menu_ids], original_ids)
        self.assertEqual(len(frame.view_menu_items), len(frame.view_order))
        frame.Destroy()

    def test_favourite_choice_is_saved_and_restored(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("fan")[0]
        frame.set_favourite(entity, True)
        frame.Destroy()
        restored = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, restored)
        self.assertIn("Bedroom fan", [item.name for item in restored.entity_collection.favorites()])
        restored.Destroy()

    def test_live_logbook_polling_runs_while_connected(self) -> None:
        client = DummyClient()
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("Logbook"))
        self.assertTrue(frame.auto_refresh_timer.IsRunning())
        self.assertEqual(frame.auto_refresh_timer.GetInterval(), 10_000)
        frame.go_to_view(frame.view_order.index("All entities"))
        self.assertTrue(frame.auto_refresh_timer.IsRunning())
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_logbook_timer_queues_background_refresh_without_network_work_in_ui_handler(
        self, thread
    ) -> None:
        client = DummyClient()
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        controller.refresh_activity = Mock()
        frame.on_auto_refresh_timer(None)
        thread.assert_called_once()
        thread.return_value.start.assert_called_once_with()
        self.assertEqual(thread.call_args.kwargs["args"], (controller, "Logbook", False))
        controller.refresh_activity.assert_not_called()
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_auto_refresh_queues_the_current_entity_view_in_the_background(self, thread) -> None:
        client = DummyClient()
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("All entities"))
        controller.refresh = Mock()

        frame.on_auto_refresh_timer(None)

        self.assertEqual(
            thread.call_args.kwargs["args"],
            (controller, "All entities", False),
        )
        controller.refresh.assert_not_called()
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_manual_logbook_refresh_runs_in_background(self, thread) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        controller.refresh_activity = Mock()

        frame.on_refresh(None)

        self.assertEqual(thread.call_args.kwargs["args"], (controller, "Logbook", True))
        thread.return_value.start.assert_called_once_with()
        controller.refresh_activity.assert_not_called()
        self.assertEqual(frame.status_bar.GetStatusText(), "Refreshing Logbook...")
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_manual_refresh_is_queued_when_auto_refresh_is_busy(self, thread) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)

        frame.on_auto_refresh_timer(None)
        frame.on_refresh(None)

        self.assertEqual(frame.pending_auto_refresh_view, "Logbook")
        self.assertTrue(frame.pending_auto_refresh_manual)
        self.assertEqual(
            frame.status_bar.GetStatusText(),
            "Refresh queued for Logbook.",
        )

        frame._complete_auto_refresh(controller, None, "Logbook")

        self.assertEqual(thread.call_count, 2)
        self.assertEqual(thread.call_args.kwargs["args"], (controller, "Logbook", True))
        self.assertEqual(frame.status_bar.GetStatusText(), "Refreshing Logbook...")
        frame.Destroy()

    def test_manual_logbook_refresh_updates_items_and_reports_completion(self) -> None:
        old = ActivityEntry("2026-05-26T10:00:00+00:00", "Old", "changed")
        new = ActivityEntry("2026-05-26T11:00:00+00:00", "New", "changed")
        client = DummyClient(logbook_entries=[old])
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        client._logbook_entries = [new, old]

        controller.refresh_activity()
        frame._complete_auto_refresh(controller, None, "Logbook", True)

        self.assertEqual(frame.items[0], new)
        self.assertEqual(frame.status_bar.GetStatusText(), "Logbook refreshed.")
        frame.Destroy()

    def test_unchanged_refresh_does_not_rebuild_the_native_item_list(self) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.refresh_views()

        with (
            patch.object(frame.item_list, "Set") as set_items,
            patch.object(frame.item_list, "SetString") as set_string,
            patch.object(frame.item_list, "SetSelection") as set_selection,
        ):
            frame.refresh_views()

        set_items.assert_not_called()
        set_string.assert_not_called()
        set_selection.assert_not_called()
        frame.Destroy()

    def test_minimizing_stops_polling_and_restoring_refreshes(self) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        iconize = Mock()
        iconize.IsIconized.return_value = True

        frame.on_iconize(iconize)

        self.assertFalse(frame.auto_refresh_timer.IsRunning())
        iconize.IsIconized.return_value = False
        with patch.object(frame, "_request_auto_refresh") as refresh:
            frame.on_iconize(iconize)
        self.assertTrue(frame.auto_refresh_timer.IsRunning())
        refresh.assert_called_once_with(queue_if_busy=True)
        self.assertEqual(iconize.Skip.call_count, 2)
        frame.Destroy()

    def test_unexpected_refresh_error_does_not_disable_future_refreshes(self) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        controller.refresh_activity = Mock(side_effect=RuntimeError("unexpected response"))
        frame.auto_refresh_in_progress = True

        with patch(
            "accessible_ha.gui.main_frame.wx.CallAfter",
            side_effect=lambda callback, *args: callback(*args),
        ):
            frame._refresh_current_view_in_background(controller, "Logbook")

        self.assertFalse(frame.auto_refresh_in_progress)
        self.assertEqual(
            frame.status_bar.GetStatusText(),
            "Refresh failed: unexpected response",
        )
        frame.Destroy()

    def test_logbook_refresh_preserves_selected_activity_when_newer_entries_arrive(self) -> None:
        older = ActivityEntry("2026-05-26T10:00:00+00:00", "Older", "changed")
        selected = ActivityEntry("2026-05-26T11:00:00+00:00", "Selected", "changed")
        newer = ActivityEntry("2026-05-26T12:00:00+00:00", "Newer", "changed")
        client = DummyClient(logbook_entries=[selected, older])
        controller = LiveEntityController(client)
        controller.refresh()
        controller.activity()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("Logbook"))
        frame.item_list.SetSelection(0)
        client._logbook_entries = [newer, selected, older]
        controller.refresh_activity()
        frame._complete_auto_refresh(controller, None)
        self.assertEqual(frame.selected_item(), selected)
        frame.Destroy()

    def test_item_typeahead_accumulates_letters_for_prefix_navigation(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.item_list.Set(["Alpha", "Met Office", "Thermostat"])
        frame._select_by_typeahead(frame.item_list, "m", now=1.0)
        frame._select_by_typeahead(frame.item_list, "e", now=1.1)
        frame._select_by_typeahead(frame.item_list, "t", now=1.2)
        self.assertEqual(frame.item_list.GetStringSelection(), "Met Office")
        frame.Destroy()

    def test_repeated_single_letter_cycles_matching_items(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.item_list.Set(["Map", "Met Office", "Music", "Thermostat"])
        frame._select_by_typeahead(frame.item_list, "m", now=1.0)
        self.assertEqual(frame.item_list.GetStringSelection(), "Map")
        frame._select_by_typeahead(frame.item_list, "m", now=1.1)
        self.assertEqual(frame.item_list.GetStringSelection(), "Met Office")
        frame._select_by_typeahead(frame.item_list, "m", now=1.2)
        self.assertEqual(frame.item_list.GetStringSelection(), "Music")
        frame._select_by_typeahead(frame.item_list, "m", now=1.3)
        self.assertEqual(frame.item_list.GetStringSelection(), "Map")
        frame.Destroy()

    def test_a_letter_moves_on_from_the_current_view_after_a_pause(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.views.Set(["Logbook", "Scenes", "Scripts", "Sensors", "Switches"])
        frame.views.SetSelection(0)
        visited = []
        with patch.object(frame, "refresh_views"):
            for press in range(5):
                frame._select_by_typeahead(frame.views, "s", now=1.0 + press * 5)
                visited.append(frame.views.GetStringSelection())
        self.assertEqual(visited, ["Scenes", "Scripts", "Sensors", "Switches", "Scenes"])
        frame.Destroy()

    def _type(self, frame, target, letters, gap):
        visited = []
        for press, character in enumerate(letters):
            frame._select_by_typeahead(target, character, now=1.0 + press * gap)
            visited.append(target.GetStringSelection())
        return visited

    def test_views_take_single_letters_or_a_quickly_typed_name(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        views = ["Logbook", "All entities", "Assist satellites", "Events", "Scenes", "Scripts", "Sensors"]
        for letters, gap, expected in (
            ("ass", 0.4, ["All entities", "Scenes", "Scripts"]),
            ("ass", 2.0, ["All entities", "Scenes", "Scripts"]),
            ("ass", 0.1, ["All entities", "Assist satellites", "Assist satellites"]),
            # A letter that doesn't continue the name moves on by itself.
            ("ase", 0.1, ["All entities", "Assist satellites", "Events"]),
            ("sss", 0.1, ["Scenes", "Scripts", "Sensors"]),
            ("sens", 0.2, ["Scenes", "Sensors", "Sensors", "Sensors"]),
            ("scr", 0.2, ["Scenes", "Scenes", "Scripts"]),
        ):
            with self.subTest(letters=letters, gap=gap):
                frame.views.Set(views)
                frame.views.SetSelection(0)
                frame.views_typeahead.text = ""
                self.assertEqual(self._type(frame, frame.views, letters, gap), expected)
        frame.Destroy()

    def test_a_name_can_be_typed_slowly_in_items(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.item_list.Set(["Freezer", "Front door", "Oven", "Fridge", "Front light", "Shed"])
        frame.item_list.SetSelection(3)
        # The search carries on from the current row instead of going back to the top.
        self.assertEqual(self._type(frame, frame.item_list, "front l", 0.8)[-1], "Front light")
        frame.items_typeahead.text = ""
        self.assertEqual(self._type(frame, frame.item_list, "fs", 1.2), ["Freezer", "Shed"])
        frame.Destroy()

    def test_space_does_not_run_an_action_after_a_short_pause_in_typing(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame._select_by_typeahead(frame.item_list, "f", now=1.0)
        self.assertTrue(frame._typeahead_in_progress(frame.item_list, now=1.8))
        frame.Destroy()

    def _long_view_frame(self, count=250):
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        for number in range(count):
            controller.entities.upsert(Entity(f"sensor.s{number:03}", f"Sensor {number:03}", "1"))
        for number in range(3):
            controller.entities.upsert(Entity(f"switch.s{number}", f"Switch {number}", "on"))
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        # Steps are run by hand below, so the real timer must not add any.
        frame.view_load_timer = Mock()
        frame._request_auto_refresh = Mock()
        return frame, controller

    def _move_to(self, frame, view) -> None:
        frame.views.SetSelection(frame.view_order.index(view))
        frame.on_view_changed(None)

    def test_moving_past_long_views_loads_nothing_until_the_user_stops(self) -> None:
        frame, _controller = self._long_view_frame()
        with patch.object(frame, "_read_view", wraps=frame._read_view) as read_view:
            for view in ("All entities", "Sensors", "Switches"):
                self._move_to(frame, view)
                self.assertEqual(frame.item_list.GetCount(), 0)
                self.assertIsNone(frame.selected_item())
            frame._select_by_typeahead(frame.views, "s")
            read_view.assert_not_called()
            frame._request_auto_refresh.assert_not_called()
        self.assertEqual(frame.current_view(), "Sensors")
        frame.on_view_load_timer(None)
        self.assertEqual(frame.item_list.GetCount(), 100)
        self.assertEqual(frame.selected_item().name, "Sensor 000")
        self._move_to(frame, "Switches")
        frame.on_view_load_timer(None)
        self.assertEqual(
            list(frame.item_list.GetStrings()), [item.spoken_label() for item in frame.items]
        )
        self.assertEqual(frame.item_list.GetCount(), 3)
        frame._request_auto_refresh.assert_called_once_with(queue_if_busy=True)
        frame.Destroy()

    def test_the_timer_loads_the_view_the_user_stopped_on(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        self._move_to(frame, "Lights")
        self.assertTrue(frame.view_load_timer.IsRunning())
        frame.view_load_timer.Notify()
        self.assertGreater(frame.item_list.GetCount(), 0)
        self.assertEqual(frame.item_list.GetCount(), len(frame.items))
        self.assertFalse(frame.view_load_timer.IsRunning())
        frame.Destroy()

    def test_entering_the_items_list_finishes_loading_it(self) -> None:
        for enter in (
            lambda frame: frame.on_open_view(None),
            lambda frame: frame.on_item_list_focus(Mock()),
        ):
            for steps in range(3):
                with self.subTest(steps=steps):
                    frame, _controller = self._long_view_frame()
                    self._move_to(frame, "Sensors")
                    for _step in range(steps):
                        frame.on_view_load_timer(None)
                    enter(frame)
                    self.assertEqual(
                        list(frame.item_list.GetStrings()),
                        [item.spoken_label() for item in frame.items],
                    )
                    self.assertEqual(frame.item_list.GetCount(), 250)
                    self.assertEqual(frame.item_list.GetSelection(), 0)
                    frame.Destroy()

    def test_changes_during_loading_are_shown_once_it_finishes(self) -> None:
        frame, controller = self._long_view_frame()
        self._move_to(frame, "Sensors")
        frame.on_view_load_timer(None)
        controller.entities.upsert(Entity("sensor.s001", "Sensor 001", "99"))
        with patch.object(frame, "refresh_views", wraps=frame.refresh_views) as refresh:
            frame._flush_live_changes()
            refresh.assert_not_called()
            self.assertEqual(frame.item_list.GetCount(), 100)
            frame.on_view_load_timer(None)
            frame.on_view_load_timer(None)
            refresh.assert_called_once_with()
        self.assertEqual(frame.item_list.GetCount(), 250)
        self.assertIn("99", frame.item_list.GetString(1))
        frame.Destroy()

    def test_selected_item_is_kept_when_the_next_view_contains_it(self) -> None:
        frame, _controller = self._long_view_frame()
        self._move_to(frame, "Sensors")
        frame.on_open_view(None)
        frame.item_list.SetSelection(180)
        self._move_to(frame, "Switches")
        self._move_to(frame, "All entities")
        for _step in range(3):
            frame.on_view_load_timer(None)
        self.assertEqual(frame.selected_item().name, "Sensor 180")
        frame.Destroy()

    def _logbook_frame(self, entries):
        client = DummyClient(logbook_entries=entries)
        controller = LiveEntityController(client)
        controller.refresh()
        controller.activity()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("Logbook"))
        return frame, client, controller

    def test_new_logbook_entries_leave_existing_rows_alone(self) -> None:
        entries = [
            ActivityEntry(f"2026-05-{day:02}T10:00:00+00:00", f"Entry {day}", "changed")
            for day in range(28, 0, -1)
        ]
        # The full list keeps its length, as new entries push out the oldest.
        frame, client, controller = self._logbook_frame(entries[2:])
        frame.item_list.SetSelection(3)
        selected = frame.selected_item()
        client._logbook_entries = entries
        with patch("accessible_ha.homeassistant.live_controller.MAX_CACHED_ACTIVITY_ENTRIES", 26):
            controller.refresh_activity()
        with (
            patch.object(frame.item_list, "Set") as set_items,
            patch.object(frame.item_list, "SetString") as set_string,
        ):
            frame._complete_auto_refresh(controller, None)
        set_items.assert_not_called()
        set_string.assert_not_called()
        self.assertEqual(
            list(frame.item_list.GetStrings()), [item.spoken_label() for item in entries[:26]]
        )
        self.assertEqual(frame.item_list.GetSelection(), 5)
        self.assertEqual(frame.selected_item(), selected)
        frame.Destroy()

    def test_item_list_matches_after_any_mix_of_changes(self) -> None:
        frame, _client, _controller = self._logbook_frame([])
        randomiser = random.Random(1)

        def entry(number):
            return ActivityEntry("", f"Entry {number}", "changed")

        for _round in range(20):
            numbers = sorted(randomiser.sample(range(40), randomiser.randint(0, 40)))
            for changes in range(3):
                frame.items = [entry(number) for number in numbers]
                labels = [f"{number} {randomiser.choice('aaaaaab')}" for number in numbers]
                selection = randomiser.randrange(len(numbers)) if numbers else wx.NOT_FOUND
                frame._sync_item_list(labels, selection)
                self.assertEqual(list(frame.item_list.GetStrings()), labels)
                self.assertEqual(frame.item_list.GetSelection(), selection)
                numbers = sorted(
                    set(numbers) ^ set(randomiser.sample(range(40), randomiser.randint(0, 4)))
                )
        frame.Destroy()

    def test_home_moves_to_top_of_views_and_items(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.views.SetSelection(2)
        view_home = Mock()
        view_home.GetKeyCode.return_value = wx.WXK_HOME
        frame.on_view_key(view_home)
        self.assertEqual(frame.views.GetSelection(), 0)
        frame.item_list.Set(["First", "Second", "Third"])
        frame.item_list.SetSelection(2)
        item_home = Mock()
        item_home.GetKeyCode.return_value = wx.WXK_HOME
        frame.on_item_key(item_home)
        self.assertEqual(frame.item_list.GetSelection(), 0)
        frame.Destroy()

    def test_macos_option_up_down_moves_within_list_without_reordering_views(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Darwin"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            self.assertNotIn("Alt+Up", frame.move_up_menu_item.GetItemLabel())
            self.assertNotIn("Alt+Down", frame.move_down_menu_item.GetItemLabel())
            original_order = list(frame.view_order)
            frame.views.SetSelection(2)
            option_up = Mock()
            option_up.GetKeyCode.return_value = wx.WXK_UP
            option_up.AltDown.return_value = True
            option_up.ControlDown.return_value = False
            option_up.ShiftDown.return_value = False
            option_up.MetaDown.return_value = False
            frame.on_view_key(option_up)
            self.assertEqual(frame.views.GetSelection(), 0)
            self.assertEqual(frame.view_order, original_order)
            option_down = Mock()
            option_down.GetKeyCode.return_value = wx.WXK_DOWN
            option_down.AltDown.return_value = True
            option_down.ControlDown.return_value = False
            option_down.ShiftDown.return_value = False
            option_down.MetaDown.return_value = False
            frame.on_view_key(option_down)
            self.assertEqual(frame.views.GetSelection(), len(frame.view_order) - 1)
            self.assertEqual(frame.view_order, original_order)
            frame.Destroy()

    def test_non_macos_keeps_view_reorder_accelerators(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Windows"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            self.assertIn("Alt+Up", frame.move_up_menu_item.GetItemLabel())
            self.assertIn("Alt+Down", frame.move_down_menu_item.GetItemLabel())
            frame.Destroy()

    def test_macos_refresh_uses_command_r_accelerator(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Darwin"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            accelerator = frame.refresh_menu_item.GetAccel()
            self.assertIsNotNone(accelerator)
            self.assertEqual(accelerator.GetKeyCode(), ord("R"))
            self.assertEqual(accelerator.GetFlags(), wx.ACCEL_CTRL)
            frame.Destroy()

    def test_non_macos_refresh_keeps_f5_accelerator(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Windows"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            self.assertIn("F5", frame.refresh_menu_item.GetItemLabel())
            self.assertNotIn("Cmd+R", frame.refresh_menu_item.GetItemLabel())
            frame.Destroy()

    def test_plain_r_remains_typeahead_in_both_macos_lists(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Darwin"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            for target in (frame.views, frame.item_list):
                with self.subTest(list_name=target.GetName()):
                    target.Set(["Alpha", "Radio", "Remote"])
                    event = Mock()
                    event.ControlDown.return_value = False
                    event.MetaDown.return_value = False
                    event.AltDown.return_value = False
                    event.GetUnicodeKey.return_value = ord("r")
                    with patch.object(frame, "refresh_views"), patch.object(frame, "on_selection"), \
                            patch.object(frame, "_request_auto_refresh"), patch.object(frame, "_update_auto_refresh"):
                        self.assertTrue(frame._handle_typeahead_key(event, target))
                        self.assertEqual(target.GetStringSelection(), "Radio")
                        self.assertTrue(frame._handle_typeahead_key(event, target))
                        self.assertEqual(target.GetStringSelection(), "Remote")
                        event.MetaDown.return_value = True
                        self.assertFalse(frame._handle_typeahead_key(event, target))

    def test_typeahead_prefix_does_not_carry_between_lists(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.views.Set(["Media players"])
        frame._select_by_typeahead(frame.views, "m", now=1.0)
        frame.item_list.Set(["Met Office"])
        frame._select_by_typeahead(frame.item_list, "m", now=1.1)
        self.assertEqual(frame.item_list.GetStringSelection(), "Met Office")
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_manual_update_check_runs_network_work_in_background(self, thread) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.on_check_for_updates(None)
        self.assertTrue(frame.update_check_in_progress)
        self.assertEqual(thread.call_args.kwargs["args"], (True,))
        self.assertTrue(thread.call_args.kwargs["daemon"])
        self.assertEqual(frame.status_bar.GetStatusText(), "Checking GitHub for updates...")
        frame.Destroy()

    def test_manual_update_check_reports_current_version(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        release = Release("v0.1.8", "https://example.test", "notes", ())
        frame.update_check_in_progress = True
        with patch("accessible_ha.gui.main_frame.wx.MessageBox") as message:
            frame._complete_update_check([release], None, True)
        self.assertFalse(frame.update_check_in_progress)
        self.assertIn("up to date", message.call_args.args[0])
        self.assertIn("up to date", frame.status_bar.GetStatusText())
        frame.Destroy()

    def test_new_release_opens_update_available_flow(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        release = Release(
            "v99.0.0",
            "https://example.test/release",
            "notes",
            (ReleaseAsset("accessible-ha-Windows.zip", "https://example.test/app.zip"),),
        )
        with patch.object(frame, "_show_update_available") as show:
            frame._complete_update_check([release], None, False)
        show.assert_called_once_with(release, [release])
        frame.Destroy()

    def test_no_second_update_check_while_the_update_window_is_open(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        release = Release("v99.0.0", "https://example.test/release", "notes", ())
        busy = []

        def while_open(*_args) -> None:
            with patch("accessible_ha.gui.main_frame.threading.Thread") as thread:
                frame.on_update_check_timer(None)
            busy.append(thread.called)

        with patch.object(frame, "_show_update_available", side_effect=while_open):
            frame._complete_update_check([release], None, False)
        self.assertEqual(busy, [False])
        self.assertFalse(frame.update_check_in_progress)

    def test_scheduled_update_waits_until_no_dialog_is_open(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        release = Release("v99.0.0", "https://example.test/release", "notes", ())
        with patch.object(frame, "_dialog_is_open", return_value=True), \
                patch.object(frame, "_show_update_available") as show:
            frame._complete_update_check([release], None, False)
        show.assert_not_called()
        self.assertTrue(frame.update_check_in_progress)
        self.assertIsNotNone(frame.pending_update_offer)
        frame.pending_update_offer.Stop()
        with patch.object(frame, "_dialog_is_open", return_value=False), \
                patch.object(frame, "_show_update_available") as show:
            frame._offer_update(release, [release], False)
        show.assert_called_once_with(release, [release])
        self.assertFalse(frame.update_check_in_progress)

    def test_manual_update_check_shows_its_answer_straight_away(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        release = Release("v99.0.0", "https://example.test/release", "notes", ())
        with patch.object(frame, "_dialog_is_open", return_value=True), \
                patch.object(frame, "_show_update_available") as show:
            frame._complete_update_check([release], None, True)
        show.assert_called_once_with(release, [release])

    def test_primary_action_executes_first_operating_action_without_dialog(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("light")[0]
        frame.items = [entity]
        frame.item_list.Set([entity.spoken_label()])
        frame.item_list.SetSelection(0)
        with patch.object(frame, "execute_entity_action") as execute:
            frame.on_primary_action(None)
        execute.assert_called_once_with(entity, "Turn off")
        frame.Destroy()

    def test_secondary_action_opens_first_adjustable_control(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("media_player")[0]
        frame.items = [entity]
        frame.item_list.Set([entity.spoken_label()])
        frame.item_list.SetSelection(0)
        with patch.object(frame, "show_secondary_control") as show:
            frame.on_secondary_action(None)
        self.assertEqual(show.call_args.args[0], entity)
        self.assertEqual(show.call_args.args[1].action, "Set volume")
        frame.Destroy()

    def test_actions_menu_reflects_selected_entity_actions(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("media_player")[0]
        frame.items = [entity]
        frame.item_list.Set([entity.spoken_label()])
        frame.item_list.SetSelection(0)
        frame.on_selection(None)
        self.assertEqual(frame.primary_menu_item.GetItemLabelText(), entity.primary_action())
        self.assertEqual(frame.secondary_menu_item.GetItemLabelText(), "Set volume")
        self.assertTrue(frame.secondary_menu_item.IsEnabled())
        frame.Destroy()

    def test_actions_menu_disables_secondary_action_for_logbook_entry(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("Logbook"))
        frame.on_selection(None)
        self.assertEqual(frame.primary_menu_item.GetItemLabelText(), "View details")
        self.assertEqual(frame.secondary_menu_item.GetItemLabelText(), "No secondary control")
        self.assertFalse(frame.secondary_menu_item.IsEnabled())
        frame.Destroy()

    def test_shift_enter_uses_secondary_and_space_uses_primary(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        with (
            patch.object(frame, "on_secondary_action") as secondary,
            patch.object(frame, "on_primary_action") as primary,
        ):
            shifted_enter = Mock()
            shifted_enter.GetKeyCode.return_value = wx.WXK_RETURN
            shifted_enter.ShiftDown.return_value = True
            frame.on_item_key(shifted_enter)
            space = Mock()
            space.GetKeyCode.return_value = wx.WXK_SPACE
            space.ControlDown.return_value = False
            space.AltDown.return_value = False
            frame.on_item_key(space)
        secondary.assert_called_once_with(None)
        primary.assert_called_once_with(None)
        frame.Destroy()

    def test_space_while_typing_a_name_does_not_run_the_action(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.item_list.Set(["Front door", "Front door lock", "Frontier"])
        frame._select_by_typeahead(frame.item_list, "f")
        with (
            patch.object(frame, "on_primary_action") as primary,
            patch.object(frame, "_select_by_typeahead", return_value=True) as typeahead,
        ):
            space = Mock()
            space.GetKeyCode.return_value = wx.WXK_SPACE
            space.GetUnicodeKey.return_value = ord(" ")
            space.ControlDown.return_value = False
            space.AltDown.return_value = False
            space.MetaDown.return_value = False
            space.ShiftDown.return_value = False
            frame.on_item_key(space)
        primary.assert_not_called()
        typeahead.assert_called_once_with(frame.item_list, " ")
        frame.Destroy()

    def test_space_runs_the_action_again_once_typeahead_has_expired(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.item_list.Set(["Front door"])
        frame._select_by_typeahead(frame.item_list, "f", now=1.0)
        self.assertTrue(frame._typeahead_in_progress(frame.item_list, now=1.5))
        self.assertFalse(frame._typeahead_in_progress(frame.item_list, now=5.0))
        self.assertFalse(frame._typeahead_in_progress(frame.views, now=1.5))
        frame.Destroy()

    def test_shift_f10_and_applications_key_open_more_actions(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        with patch.object(frame, "on_item_context_menu") as context:
            shifted_f10 = Mock()
            shifted_f10.GetKeyCode.return_value = wx.WXK_F10
            shifted_f10.ShiftDown.return_value = True
            frame.on_item_key(shifted_f10)
            applications = Mock()
            applications.GetKeyCode.return_value = wx.WXK_WINDOWS_MENU
            applications.ShiftDown.return_value = False
            frame.on_item_key(applications)
        self.assertEqual(context.call_count, 2)
        frame.Destroy()

    def test_macos_more_actions_uses_context_menu_copy(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Darwin"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            entity = frame.entity_collection.in_domains("light")[0]
            frame.items = [entity]
            frame.item_list.Set([entity.spoken_label()])
            frame.item_list.SetSelection(0)
            frame.on_selection(None)
            self.assertEqual(frame.more_actions_menu_item.GetItemLabel(), "More actions... (Option+M)")
            self.assertIn("Context menu or Option M: more actions.", frame.status_bar.GetStatusText())
            self.assertNotIn("Shift F10", frame.status_bar.GetStatusText())
            frame.Destroy()

    def test_macos_option_m_opens_more_actions(self) -> None:
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Darwin"):
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            with patch.object(frame, "on_item_context_menu") as context:
                event = Mock()
                event.GetKeyCode.return_value = ord("M")
                event.AltDown.return_value = True
                event.ShiftDown.return_value = False
                event.ControlDown.return_value = False
                event.MetaDown.return_value = False
                frame.on_item_key(event)
            context.assert_called_once_with(None)
            frame.Destroy()

    def test_macos_context_menu_bridge_is_refreshed_with_action_menu(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.macos_context_menu = Mock()
        frame.update_action_menu()
        frame.macos_context_menu.refresh.assert_called_once_with()
        frame.Destroy()

    def test_context_menu_uses_event_position_for_pointer_invocation(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("light")[0]
        frame.items = [entity]
        frame.item_list.Set([entity.spoken_label()])
        frame.item_list.SetSelection(0)
        event = Mock()
        event.GetPosition.return_value = wx.Point(40, 50)
        with (
            patch.object(frame.item_list, "ScreenToClient", return_value=wx.Point(4, 5)),
            patch.object(frame.item_list, "PopupMenu") as popup,
        ):
            frame.on_item_context_menu(event)
        self.assertEqual(popup.call_args.args[1], wx.Point(4, 5))
        frame.Destroy()

    def test_context_menu_has_keyboard_position_without_pointer_event(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        entity = frame.entity_collection.in_domains("light")[0]
        frame.items = [entity]
        frame.item_list.Set([entity.spoken_label()])
        frame.item_list.SetSelection(0)
        with patch.object(frame.item_list, "PopupMenu") as popup:
            frame.on_item_context_menu(None)
        self.assertIsInstance(popup.call_args.args[1], wx.Point)
        frame.Destroy()

    def test_entity_domain_view_is_alphabetical_and_can_be_hidden(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.go_to_view(frame.view_order.index("Lights"))
        names = [item.name for item in frame.items]
        self.assertEqual(names, sorted(names, key=str.casefold))
        frame.hidden_domains.add("fan")
        frame._save_hidden_domains()
        frame.rebuild_view_list()
        self.assertNotIn("Fans", frame.views.GetStrings())
        frame.Destroy()
        restored = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, restored)
        self.assertNotIn("Fans", restored.views.GetStrings())
        restored.Destroy()


    def test_direct_destroy_stops_event_sources_before_native_destruction(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.auto_refresh_timer.Start(10_000)
        frame.update_check_timer.Start(10_000)
        frame.announce_after_focus("Pending announcement")
        announcement = frame.pending_announcement
        frame.global_hotkey_registered = True

        with (
            patch.object(wx.Frame, "Destroy", return_value=True) as destroy,
            patch.object(frame, "UnregisterHotKey") as unregister,
            patch.object(frame.speech, "shutdown") as shutdown,
        ):
            self.assertTrue(frame.Destroy())
            self.assertTrue(frame.closing)
            self.assertFalse(frame.auto_refresh_timer.IsRunning())
            self.assertFalse(frame.update_check_timer.IsRunning())
            self.assertFalse(announcement.IsRunning())
            self.assertIsNone(frame.pending_announcement)
            self.assertFalse(frame.global_hotkey_registered)
            frame.on_close(Mock())
            unregister.assert_called_once_with(frame.global_hotkey_id)
            shutdown.assert_called_once_with()
            destroy.assert_called_once_with()

    def test_late_callbacks_do_not_restart_work_after_shutdown(self) -> None:
        controller = LiveEntityController(DummyClient())
        controller.refresh()
        frame = MainFrame(controller, self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame._shutdown()

        with (
            patch("accessible_ha.gui.main_frame.threading.Thread") as thread,
            patch("accessible_ha.gui.main_frame.wx.CallLater") as call_later,
            patch.object(frame, "Raise") as raise_window,
            patch.object(frame.speech, "speak") as speak,
        ):
            frame._update_auto_refresh()
            frame.on_auto_refresh_timer(None)
            frame.on_update_check_timer(None)
            frame.activate_initial_focus()
            frame.announce_after_focus("Too late")
            frame._announce("Already queued")
        self.assertFalse(frame.auto_refresh_timer.IsRunning())
        thread.assert_not_called()
        call_later.assert_not_called()
        raise_window.assert_not_called()
        speak.assert_not_called()

    def test_destroyed_frames_leave_no_timer_work_for_next_event_pump(self) -> None:
        with patch("accessible_ha.gui.main_frame.threading.Thread") as thread:
            for _ in range(3):
                controller = LiveEntityController(DummyClient())
                controller.refresh()
                frame = MainFrame(controller, self.config)
                self.addCleanup(self._destroy_frame, frame)
                frame.auto_refresh_timer.Start(10)
                frame.update_check_timer.Start(10)
                frame.announce_after_focus("Cancelled on destruction")
                frame.Destroy()
                wx.MilliSleep(30)
                wx.Yield()
            thread.assert_not_called()

    def test_launch_focus_is_applied_to_views_list(self) -> None:
        frame = MainFrame(DemoEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        frame.Show()
        frame.activate_initial_focus()
        wx.Yield()
        focus = wx.Window.FindFocus()
        if focus is None and wx.Platform == "__WXMAC__":
            self.assertTrue(frame.views.AcceptsFocus())
        else:
            self.assertIs(focus, frame.views)
        frame.Destroy()

    def test_connection_uses_stored_browser_login_when_no_api_token(self) -> None:
        credentials = DummyCredentialStore()
        credentials.refresh_value = '{"client_id": "http://127.0.0.1:9/", "refresh_token": "r"}'
        frame = MainFrame(DemoEntityController(), self.config, credentials)
        self.addCleanup(self._destroy_frame, frame)
        client = DummyClient([Entity("light.hall", "Hall light", "on")])
        with (
            patch("accessible_ha.gui.main_frame.refresh_access_token", return_value="fresh") as refresh,
            patch("accessible_ha.gui.main_frame.HomeAssistantRestClient", return_value=client) as rest,
            patch("accessible_ha.gui.main_frame.wx.CallAfter", side_effect=lambda func, *args: func(*args)),
        ):
            connected = frame._connect_live(ConnectionSettings.create("https://ha.example"), announce=False)
        self.assertTrue(connected)
        self.assertEqual(refresh.call_args.args[1:], ("http://127.0.0.1:9/", "r"))
        self.assertEqual(rest.call_args.args[1], "fresh")
        self.assertTrue(callable(rest.call_args.args[2]))

    def test_successful_connection_saves_address_without_storing_token_in_config(self) -> None:
        credentials = DummyCredentialStore()
        frame = MainFrame(DemoEntityController(), self.config, credentials)
        self.addCleanup(self._destroy_frame, frame)
        client = DummyClient([Entity("light.hall", "Hall light", "on")])
        with (
            patch("accessible_ha.gui.main_frame.HomeAssistantRestClient", return_value=client),
            patch("accessible_ha.gui.main_frame.wx.CallAfter", side_effect=lambda func, *args: func(*args)),
        ):
            connected = frame._connect_live(
                ConnectionSettings.create("https://ha.example"),
                "saved-in-vault-only",
                announce=False,
            )
        self.assertTrue(connected)
        self.assertEqual(self.config.Read(SAVED_INSTANCE_URL_KEY), "https://ha.example")
        self.assertNotIn("saved-in-vault-only", self.config.values.values())
        self.assertEqual(credentials.saved_token, ("https://ha.example", "saved-in-vault-only"))
        frame.Destroy()

    def test_saved_connection_reconnects_using_vaulted_token(self) -> None:
        self.config.Write(SAVED_INSTANCE_URL_KEY, "https://ha.example")
        credentials = DummyCredentialStore("vaulted-token")
        frame = MainFrame(DemoEntityController(), self.config, credentials)
        self.addCleanup(self._destroy_frame, frame)
        client = DummyClient([Entity("light.hall", "Hall light", "on")])
        with (
            patch("accessible_ha.gui.main_frame.HomeAssistantRestClient", return_value=client),
            patch("accessible_ha.gui.main_frame.wx.CallAfter", side_effect=lambda func, *args: func(*args)),
        ):
            frame._restore_saved_connection_worker(ConnectionSettings.create("https://ha.example"))
        self.assertIsInstance(frame.controller, LiveEntityController)
        self.assertEqual(credentials.loaded_url, "https://ha.example")
        self.assertEqual(frame.status_bar.GetStatusText(1), "Instance: https://ha.example")
        frame.Destroy()

    @patch("accessible_ha.gui.main_frame.threading.Thread")
    def test_saved_connection_restore_starts_background_worker(self, thread) -> None:
        self.config.Write(SAVED_INSTANCE_URL_KEY, "https://ha.example")
        frame = MainFrame(DemoEntityController(), self.config, DummyCredentialStore("token"))
        self.addCleanup(self._destroy_frame, frame)
        frame.restore_saved_connection()
        thread.assert_called_once()
        self.assertTrue(thread.call_args.kwargs["daemon"])
        thread.return_value.start.assert_called_once_with()
        frame.Destroy()

    def test_global_hotkey_registration_uses_saved_shortcut_and_can_raise_window(self) -> None:
        self.config.Write(GLOBAL_HOTKEY_KEY, "Ctrl+Alt+H")
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Windows"),                 patch.object(MainFrame, "RegisterHotKey", return_value=True) as register:
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
        register.assert_called_once_with(frame.global_hotkey_id, wx.MOD_CONTROL | wx.MOD_ALT, ord("H"))
        self.assertTrue(frame.global_hotkey_registered)
        with (
            patch.object(frame, "IsIconized", return_value=True),
            patch.object(frame, "Iconize") as iconize,
            patch.object(frame, "Raise") as raise_window,
            patch("accessible_ha.gui.main_frame.wx.CallAfter") as call_after,
        ):
            frame.on_global_hotkey(None)
        iconize.assert_called_once_with(False)
        raise_window.assert_called_once_with()
        call_after.assert_called_once_with(frame.activate_initial_focus)
        with patch.object(frame, "UnregisterHotKey") as unregister:
            frame.on_close(Mock())
        unregister.assert_called_once_with(frame.global_hotkey_id)
        frame.Destroy()

    def test_global_hotkey_is_reported_unavailable_on_linux(self) -> None:
        self.config.Write(GLOBAL_HOTKEY_KEY, "Ctrl+Alt+H")
        with patch("accessible_ha.gui.main_frame.platform.system", return_value="Linux"),                 patch.object(MainFrame, "RegisterHotKey") as register:
            frame = MainFrame(DemoEntityController(), self.config)
            self.addCleanup(self._destroy_frame, frame)
            self.assertEqual(frame._apply_global_hotkey("Ctrl+Alt+H"), "Global hotkeys are not available on Linux.")
        register.assert_not_called()
        self.assertFalse(frame.global_hotkey_registered)

    def test_disconnected_administration_does_not_show_demo_content(self) -> None:
        frame = MainFrame(BlankEntityController(), self.config)
        self.addCleanup(self._destroy_frame, frame)
        with patch("accessible_ha.gui.administration.AdministrationDialog") as dialog:
            frame.on_administration(None)
        dialog.assert_not_called()
        self.assertIn("Connect to Home Assistant", frame.status_bar.GetStatusText())
        frame.Destroy()


if __name__ == "__main__":
    unittest.main()


class MemoryConfig:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def Read(self, key: str, default: str = "") -> str:
        return self.values.get(key, default)

    def Write(self, key: str, value: str) -> None:
        self.values[key] = value

    def Flush(self) -> None:
        pass


class DummyClient:
    def __init__(self, states=None, logbook_entries=None) -> None:
        self._states = states or []
        self._logbook_entries = logbook_entries or []

    def states(self):
        return self._states

    def entity_areas(self):
        return {}

    def logbook(self, _timestamp=None):
        return list(self._logbook_entries)


class DummyCredentialStore:
    def __init__(self, loaded_token=None) -> None:
        self.loaded_token = loaded_token
        self.loaded_url = None
        self.saved_token = None

    def load_api_token(self, instance_url):
        self.loaded_url = instance_url
        return self.loaded_token

    def save_api_token(self, instance_url, token):
        self.saved_token = (instance_url, token)

    refresh_value = None
    refresh_saved = None
    api_deleted = None
    refresh_deleted = None

    def load_refresh_token(self, instance_url):
        return self.refresh_value

    def save_refresh_token(self, instance_url, value):
        self.refresh_saved = (instance_url, value)

    def delete_api_token(self, instance_url):
        self.api_deleted = instance_url

    def delete_refresh_token(self, instance_url):
        self.refresh_deleted = instance_url
