import json
import threading
import unittest
from unittest.mock import Mock, patch

import websocket
import wx

from accessible_ha.gui.main_frame import (
    AUTO_REFRESH_INTERVAL_MS,
    LIVE_SAFETY_REFRESH_INTERVAL_MS,
    MainFrame,
)
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.live_socket import LiveStateSubscription
from accessible_ha.models import Entity, EntityCollection
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app

SETTINGS = ConnectionSettings.create("https://ha.example")


class ScriptedSocket:
    """Plays back server messages; a callable item raises or runs a side effect."""

    def __init__(self, script) -> None:
        self.script = list(script)
        self.sent = []
        self.closed = False

    def settimeout(self, _seconds) -> None:
        pass

    def send(self, text) -> None:
        self.sent.append(json.loads(text))

    def recv(self):
        if not self.script:
            raise websocket.WebSocketConnectionClosedException("done")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)

    def close(self) -> None:
        self.closed = True


def _event(entity_id, new_state, message_id=1):
    return {"id": message_id, "type": "event", "event": {"event_type": "state_changed",
            "data": {"entity_id": entity_id, "new_state": new_state}}}


HANDSHAKE = [{"type": "auth_required"}, {"type": "auth_ok"}, {"id": 1, "type": "result", "success": True, "result": None}]


def _run(script, *, stop_after=None):
    socket = ScriptedSocket(script)
    events, statuses = [], []
    subscription = LiveStateSubscription(
        SETTINGS, lambda: "tok", lambda e, s: events.append((e, s)),
        lambda connected, message: statuses.append((connected, message)),
        connect=lambda *a, **k: socket, ping_seconds=0.01, max_backoff=0.01,
    )
    return subscription, socket, events, statuses


class SubscriptionTests(unittest.TestCase):
    def test_authenticates_subscribes_and_reports_changes_and_removals(self) -> None:
        light = {"entity_id": "light.a", "state": "on", "attributes": {}}
        sub, socket, events, statuses = _run([*HANDSHAKE, _event("light.a", light), _event("light.b", None), {"type": "pong"}])
        with self.assertRaises(websocket.WebSocketConnectionClosedException):
            sub._session()
        self.assertEqual(socket.sent[0], {"type": "auth", "access_token": "tok"})
        self.assertEqual(socket.sent[1], {"id": 1, "type": "subscribe_events", "event_type": "state_changed"})
        self.assertEqual(events, [("light.a", light), ("light.b", None)])
        self.assertEqual(statuses[0][0], True)
        self.assertTrue(socket.closed)

    def test_events_for_other_subscriptions_and_malformed_events_are_ignored(self) -> None:
        sub, _socket, events, _ = _run([*HANDSHAKE, _event("light.a", {}, message_id=99), {"id": 1, "type": "event", "event": {}},
                                        {"id": 1, "type": "event", "event": {"data": {"entity_id": 5}}}])
        with self.assertRaises(websocket.WebSocketConnectionClosedException):
            sub._session()
        self.assertEqual(events, [])

    def test_quiet_connection_is_pinged_and_dead_one_is_dropped(self) -> None:
        timeout = websocket.WebSocketTimeoutException("quiet")
        sub, socket, _events, _ = _run([*HANDSHAKE, timeout, {"type": "pong"}, timeout, timeout])
        with self.assertRaisesRegex(RuntimeError, "stopped answering"):
            sub._session()
        pings = [m for m in socket.sent if m.get("type") == "ping"]
        self.assertEqual(len(pings), 2)
        self.assertEqual([m["id"] for m in pings], [2, 3])

    def test_rejected_token_stops_retrying(self) -> None:
        sub, _socket, _events, statuses = _run([{"type": "auth_required"}, {"type": "auth_invalid"}])
        sub.run()  # returns instead of looping
        self.assertEqual(statuses, [(False, "Home Assistant rejected the token for live updates.")])

    def test_expired_sign_in_is_renewed_once_then_reconnects(self) -> None:
        sockets = [ScriptedSocket([{"type": "auth_required"}, {"type": "auth_invalid"}]), ScriptedSocket(HANDSHAKE)]
        token, statuses = ["old"], []
        second = sockets[1]
        sub = LiveStateSubscription(
            SETTINGS, lambda: token[0], lambda *a: None, lambda c, m: statuses.append(c),
            connect=lambda *a, **k: sockets.pop(0), ping_seconds=0.01, max_backoff=0.01,
            renew_token=lambda: token.__setitem__(0, "new"),
        )
        sub._stop_requested.wait = lambda delay: not sockets
        sub.run()
        self.assertEqual(second.sent[0]["access_token"], "new")
        self.assertEqual(statuses, [True, False])

    def test_a_good_connection_resets_the_wait_before_retrying(self) -> None:
        sockets = [ScriptedSocket([ConnectionResetError()]) for _ in range(3)] + [ScriptedSocket(HANDSHAKE)]
        waits = []
        sub = LiveStateSubscription(
            SETTINGS, lambda: "t", lambda *a: None, lambda *a: None,
            connect=lambda *a, **k: sockets.pop(0), ping_seconds=0.01, max_backoff=60,
        )
        sub._stop_requested.wait = lambda delay: waits.append(delay) or not sockets
        sub.run()
        self.assertEqual(waits, [2.0, 4.0, 8.0, 2.0])

    def test_refused_subscription_and_stop(self) -> None:
        sub, _socket, _events, _ = _run([*HANDSHAKE[:2], {"id": 1, "type": "result", "success": False}])
        with self.assertRaisesRegex(RuntimeError, "refused"):
            sub._session()
        sub2, socket2, _e, statuses2 = _run([])
        sub2.stop()
        sub2.run()
        self.assertEqual(statuses2, [])

    def test_reconnects_after_a_drop_and_reports_it(self) -> None:
        sockets = [ScriptedSocket([*HANDSHAKE, ConnectionResetError("reset")]), ScriptedSocket(HANDSHAKE)]
        statuses = []
        sub = LiveStateSubscription(
            SETTINGS, lambda: "t", lambda *a: None, lambda c, m: statuses.append(c),
            connect=lambda *a, **k: sockets.pop(0), ping_seconds=0.01, max_backoff=0.01,
        )
        sub._stop_requested.wait = lambda delay: not sockets  # stop once both sessions were used
        sub.run()
        self.assertEqual(statuses, [True, False, True, False])


class ApplyStateChangeTests(unittest.TestCase):
    def _controller(self):
        client = Mock()
        client.states.return_value = [Entity("light.a", "A", "off")]
        client.entity_areas.return_value = {"light.a": "Hall"}
        controller = LiveEntityController(client)
        controller.refresh()
        return controller

    def test_update_add_hidden_and_remove(self) -> None:
        controller = self._controller()
        controller.entities.get("light.a").favorite = True
        self.assertFalse(controller.apply_state_change(
            "light.a", {"entity_id": "light.a", "state": "on", "attributes": {"friendly_name": "A lamp"}}))
        updated = controller.entities.get("light.a")
        self.assertEqual((updated.state, updated.name, updated.area, updated.favorite), ("on", "A lamp", "Hall", True))
        self.assertTrue(controller.apply_state_change("light.new", {"entity_id": "light.new", "state": "on", "attributes": {}}))
        self.assertEqual(controller.entities.get("light.new").area, "Unassigned")
        self.assertTrue(controller.apply_state_change("light.new", None))
        self.assertIsNone(controller.entities.get("light.new"))
        self.assertFalse(controller.apply_state_change("light.nothing", None))
        self.assertFalse(controller.apply_state_change("bad", {"entity_id": "bad", "state": "on"}))

    def test_hidden_and_diagnostic_entities_stay_so_after_a_change(self) -> None:
        controller = self._controller()
        entity = controller.entities.get("light.a")
        entity.hidden, entity.category = True, "diagnostic"
        controller.apply_state_change("light.a", {"entity_id": "light.a", "state": "on", "attributes": {}})
        updated = controller.entities.get("light.a")
        self.assertEqual((updated.hidden, updated.category), (True, "diagnostic"))

    def test_collection_positions_survive_removal(self) -> None:
        collection = EntityCollection([Entity("a.1", "1", "x"), Entity("a.2", "2", "x"), Entity("a.3", "3", "x")])
        collection.remove("a.1")
        collection.upsert(Entity("a.3", "three", "y"))
        self.assertEqual(collection.get("a.3").name, "three")
        self.assertEqual([e.entity_id for e in collection.all()], ["a.2", "a.3"])


class FrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def _frame(self):
        controller = LiveEntityController(DummyClient([Entity("light.a", "Lamp", "off")]))
        controller.refresh()
        frame = MainFrame(controller, MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        return frame, controller

    def test_pushed_change_updates_the_visible_list_after_the_debounce(self) -> None:
        frame, controller = self._frame()
        frame.go_to_view(frame.view_order.index("All entities"))
        with patch("accessible_ha.gui.main_frame.wx.CallLater") as later:
            frame._on_live_event(controller, "light.a", {"entity_id": "light.a", "state": "on", "attributes": {"friendly_name": "Lamp"}})
            frame._on_live_event(controller, "light.a", {"entity_id": "light.a", "state": "off", "attributes": {"friendly_name": "Lamp"}})
        self.assertEqual(later.call_count, 1)  # burst coalesced into one redraw
        frame._flush_live_changes()
        self.assertEqual(frame.item_list.GetString(0), "Lamp, off")

    def test_favourites_survive_a_change_pushed_after_a_background_refresh(self) -> None:
        frame, controller = self._frame()
        frame.favourite_entity_ids = {"light.a"}
        frame._apply_favourites()
        controller.refresh()  # Replaces every entity, as the background thread does.
        with patch("accessible_ha.gui.main_frame.wx.CallLater"):
            frame._on_live_event(controller, "lock.door", {"entity_id": "lock.door", "state": "locked", "attributes": {}})
        self.assertEqual([e.entity_id for e in frame.entity_collection.favorites()], ["light.a"])

    def test_new_domain_adds_a_view(self) -> None:
        frame, controller = self._frame()
        with patch("accessible_ha.gui.main_frame.wx.CallLater"):
            frame._on_live_event(controller, "lock.door", {"entity_id": "lock.door", "state": "locked", "attributes": {"friendly_name": "Door"}})
        frame._flush_live_changes()
        self.assertIn("Locks", frame.views.GetStrings())

    def test_events_from_an_old_connection_are_ignored(self) -> None:
        frame, controller = self._frame()
        other = LiveEntityController(DummyClient([]))
        frame._on_live_event(other, "light.z", {"entity_id": "light.z", "state": "on", "attributes": {}})
        self.assertIsNone(controller.entities.get("light.z"))

    def test_polling_slows_while_live_and_returns_to_normal_when_lost(self) -> None:
        frame, controller = self._frame()
        frame.go_to_view(frame.view_order.index("All entities"))
        frame._on_live_status(controller, True, "ok")
        self.assertEqual(frame._refresh_interval_ms(), LIVE_SAFETY_REFRESH_INTERVAL_MS)
        frame.go_to_view(frame.view_order.index("Logbook"))
        self.assertEqual(frame._refresh_interval_ms(), AUTO_REFRESH_INTERVAL_MS)
        frame._on_live_status(controller, False, "lost")
        self.assertEqual(frame._refresh_interval_ms(), AUTO_REFRESH_INTERVAL_MS)
        self.assertIn("lost", frame.status_bar.GetStatusText())


if __name__ == "__main__":
    unittest.main()
