import json
import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.developer import TemplateDialog, _field_value
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from tests.wx_test_app import get_wx_app


class FieldValueTests(unittest.TestCase):
    def test_text_selector_keeps_numbers_and_booleans_as_text(self) -> None:
        self.assertEqual(_field_value("123", {"text": {}}), "123")
        self.assertEqual(_field_value("true", {"text": None}), "true")

    def test_number_and_boolean_selectors_convert(self) -> None:
        self.assertEqual(_field_value("5", {"number": {}}), 5)
        self.assertEqual(_field_value("2.5", {"number": {}}), 2.5)
        self.assertIs(_field_value("Yes", {"boolean": None}), True)
        self.assertIs(_field_value("off", {"boolean": None}), False)
        self.assertEqual(_field_value("abc", {"number": {}}), "abc")

    def test_unknown_or_missing_selector_tries_json_then_text(self) -> None:
        self.assertEqual(_field_value('{"a": 1}', {"object": {}}), {"a": 1})
        self.assertEqual(_field_value("7"), 7)
        self.assertEqual(_field_value("hello"), "hello")


class _Response:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self, _limit=-1) -> bytes:
        return self.body


class RenderTemplateTests(unittest.TestCase):
    def test_template_is_posted_and_plain_text_returned(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch("accessible_ha.homeassistant.rest_client.urlopen", return_value=_Response(b"above_horizon")) as opened:
            self.assertEqual(client.render_template("{{ states('sun.sun') }}"), "above_horizon")
        request = opened.call_args.args[0]
        self.assertEqual(request.full_url, "https://ha.example/api/template")
        self.assertEqual(json.loads(request.data), {"template": "{{ states('sun.sun') }}"})


class TemplateDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_render_shows_result_and_errors(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.render_template.return_value = "21.5"
        dialog = TemplateDialog(parent, client)
        dialog.template.SetValue("{{ 21.5 }}")
        dialog.on_render(None)
        self.assertEqual(dialog.result.GetValue(), "21.5")
        client.render_template.side_effect = HomeAssistantRequestError("TemplateError: bad")
        dialog.on_render(None)
        self.assertEqual(dialog.result.GetValue(), "")
        self.assertIn("TemplateError", dialog.status.GetLabel())
        dialog.Destroy()
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
