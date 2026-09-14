import threading
from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.gui.developer import ActionRunnerDialog, _target_domains
from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.gui.network_task import run_network_task
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app


def test_network_task_executes_off_ui_thread_and_propagates_errors():
    app = get_wx_app()
    parent = wx.Frame(None)
    try:
        worker_id = run_network_task(parent, threading.get_ident)
        assert worker_id != threading.get_ident()
        def fail():
            raise ValueError("network failed")
        with pytest.raises(ValueError, match="network failed"):
            run_network_task(parent, fail)
    finally:
        parent.Destroy()


def test_live_constructor_and_view_rendering_only_read_cache():
    app = get_wx_app()
    controller = LiveEntityController(DummyClient())
    controller.refresh = Mock(side_effect=AssertionError("network on UI thread"))
    controller.activity = Mock(side_effect=AssertionError("network on UI thread"))
    frame = MainFrame(controller, MemoryConfig())
    try:
        frame.refresh_views()
        controller.refresh.assert_not_called()
        controller.activity.assert_not_called()
    finally:
        frame.Destroy()


def test_live_action_schedules_worker_and_prevents_duplicate_submission():
    app = get_wx_app()
    entity = Entity("light.hall", "Hall", "on")
    controller = LiveEntityController(DummyClient([entity]))
    controller.refresh()
    controller.perform_action = Mock()
    frame = MainFrame(controller, MemoryConfig())
    try:
        with patch("accessible_ha.gui.main_frame.threading.Thread") as thread:
            frame.execute_entity_action(entity, "Turn off")
            frame.execute_entity_action(entity, "Turn off")
        thread.assert_called_once()
        controller.perform_action.assert_not_called()
        with patch.object(frame, "_request_auto_refresh") as refresh, patch.object(frame, "announce_after_focus"):
            frame._complete_live_action(controller, "Turn off sent.")
        assert not frame.action_in_progress
        refresh.assert_called_once_with(queue_if_busy=True)
    finally:
        frame.Destroy()


def test_stale_refresh_does_not_clear_new_connection_worker():
    app = get_wx_app()
    controller = LiveEntityController(DummyClient())
    frame = MainFrame(controller, MemoryConfig())
    try:
        frame.auto_refresh_in_progress = True
        frame.pending_auto_refresh_manual = True
        frame._complete_auto_refresh(LiveEntityController(DummyClient()), None)
        assert frame.auto_refresh_in_progress
        assert frame.pending_auto_refresh_manual
    finally:
        frame.Destroy()


def test_generic_action_targets_include_all_domains():
    app = get_wx_app()
    parent = wx.Frame(None)
    client = Mock()
    client.action_descriptions.return_value = {"homeassistant": {"turn_off": {"target": {}}}}
    client.states.return_value = [Entity("light.hall", "Hall", "on"), Entity("switch.fan", "Fan", "on")]
    dialog = ActionRunnerDialog(parent, client)
    try:
        assert len(dialog.target_entities) == 2
        assert _target_domains({}) is None
        assert _target_domains({"target": {}}) == set()
    finally:
        dialog.Destroy()
        parent.Destroy()
