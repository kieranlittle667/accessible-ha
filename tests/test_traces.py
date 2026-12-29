import unittest
from unittest.mock import Mock

import wx

from accessible_ha.administration import LiveAdministrationController, describe_trace, trace_label
from accessible_ha.gui.administration import TraceDialog
from accessible_ha.homeassistant.websocket_commands import get_trace, list_traces
from accessible_ha.models import Entity, EntityCollection
from tests.wx_test_app import get_wx_app, wait_until

RUNS = [
    {"run_id": "1", "timestamp": {"start": "2026-12-06T08:00:00+00:00"}, "script_execution": "finished", "last_step": "action/0"},
    {"run_id": "2", "timestamp": {"start": "2026-12-06T09:00:00+00:00"}, "script_execution": "failed_conditions", "last_step": "condition/0"},
]
TRACE = {
    "timestamp": {"start": "2026-12-06T09:00:00+00:00", "finish": "2026-12-06T09:00:01+00:00"},
    "script_execution": "failed_conditions",
    "trigger": "state of binary_sensor.hall",
    "trace": {
        "trigger/0": [{"timestamp": "2026-12-06T09:00:00.1", "result": {"result": True}}],
        "condition/0": [{"timestamp": "2026-12-06T09:00:00.2", "result": {"result": False}}],
    },
}


def _controller(commands):
    live = Mock()
    live.cached_entities.return_value = EntityCollection(
        [Entity("automation.hall", "Hall", "on", attributes={"id": "abc"})])
    live.client.websocket_command.side_effect = commands
    return LiveAdministrationController(live), live


class TraceTests(unittest.TestCase):
    def test_commands(self) -> None:
        self.assertEqual(list_traces(3, "automation", "abc"),
                         {"id": 3, "type": "trace/list", "domain": "automation", "item_id": "abc"})
        self.assertEqual(get_trace(4, "script", "s", "r")["run_id"], "r")

    def test_runs_are_listed_newest_first_and_labelled(self) -> None:
        controller, live = _controller(lambda command: RUNS)
        item = controller.items("Automations")[0]
        runs = controller.traces(item)
        self.assertEqual([run["run_id"] for run in runs], ["2", "1"])
        self.assertEqual(live.client.websocket_command.call_args.args[0]["item_id"], "abc")
        self.assertIn("failed conditions", trace_label(runs[0]))
        self.assertIn("last step condition/0", trace_label(runs[0]))

    def test_trace_text_explains_why_it_stopped(self) -> None:
        text = describe_trace(TRACE)
        self.assertIn("Outcome: stopped because a condition was not met", text)
        self.assertIn("Trigger: state of binary_sensor.hall", text)
        self.assertLess(text.index("trigger/0: condition met"), text.index("condition/0: condition not met"))

    def test_errors_are_reported(self) -> None:
        text = describe_trace({"error": "boom", "script_execution": "error",
                               "trace": {"action/0": [{"timestamp": "1", "error": "Service not found"}]}})
        self.assertIn("Error: boom", text)
        self.assertIn("action/0: error: Service not found", text)

    def test_invalid_responses_are_rejected(self) -> None:
        from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
        controller, _ = _controller(lambda command: "nope")
        item = controller.items("Automations")[0]
        with self.assertRaises(HomeAssistantRequestError):
            controller.traces(item)
        with self.assertRaises(HomeAssistantRequestError):
            controller.trace_text(item, "1")

    def test_item_without_a_configuration_id_cannot_be_traced(self) -> None:
        live = Mock()
        live.cached_entities.return_value = EntityCollection([Entity("automation.yaml", "Yaml", "on")])
        controller = LiveAdministrationController(live)
        with self.assertRaises(ValueError):
            controller.traces(controller.items("Automations")[0])


class TraceDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_dialog_shows_first_run_details(self) -> None:
        controller, _ = _controller(lambda command: TRACE)
        item = controller.items("Automations")[0]
        parent = wx.Frame(None)
        dialog = TraceDialog(parent, controller, item, sorted(RUNS, key=lambda r: r["run_id"], reverse=True))
        wait_until(lambda: "Loading" not in dialog.details.GetValue())
        self.assertIn("condition not met", dialog.details.GetValue())
        dialog.Destroy()
        parent.Destroy()

    def test_dialog_without_runs_says_so(self) -> None:
        controller, _ = _controller(lambda command: [])
        parent = wx.Frame(None)
        dialog = TraceDialog(parent, controller, controller.items("Automations")[0], [])
        self.assertIn("no recent runs", dialog.status.GetLabel())
        dialog.Destroy()
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
