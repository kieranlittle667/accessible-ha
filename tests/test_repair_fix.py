import io
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import pytest
import wx

from accessible_ha import repair_fix
from accessible_ha.administration import AdministrationItem, LiveAdministrationController
from accessible_ha.gui import repairs
from accessible_ha.gui.administration import LiveAdministrationDialog
from accessible_ha.gui.repairs import RepairFixDialog, fix_repair
from accessible_ha.gui.summary import StartupSummaryDialog
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.maintenance import SummaryRow, load_repairs, repair_link
from accessible_ha.repair_fix import RepairFix
from tests.wx_test_app import get_wx_app

ISSUE = {"domain": "hassio", "issue_id": "abc", "translation_key": "full", "is_fixable": True, "severity": "error",
         "translation_placeholders": {"disk": "sda"}, "learn_more_url": "homeassistant://config/storage"}
MANUAL = {"domain": "hue", "issue_id": "yaml", "severity": "warning", "learn_more_url": "https://example.test/guide"}
PREFIX = "component.hassio.issues.full"
TEXTS = {
    f"{PREFIX}.title": "The disk is full",
    f"{PREFIX}.fix_flow.step.menu.description": "**{disk}** has {free} left.",
    f"{PREFIX}.fix_flow.step.menu.menu_options.clear": "Clear old backups",
    f"{PREFIX}.fix_flow.step.clear.title": "Clear backups",
    f"{PREFIX}.fix_flow.step.clear.data.keep": "Backups to keep",
    f"{PREFIX}.fix_flow.step.clear.submit": "Clear them",
    f"{PREFIX}.fix_flow.error.too_few": "Keep at least one.",
    f"{PREFIX}.fix_flow.abort.busy": "A backup is running.",
    "component.hassio.selector.kind.options.auto": "Automatic",
}
MENU = {"type": "menu", "flow_id": "f1", "step_id": "menu", "menu_options": ["clear", "reboot_now"],
        "description_placeholders": {"free": "1 GB"}}
FORM = {"type": "form", "flow_id": "f1", "step_id": "clear", "errors": None, "data_schema": [
    {"name": "keep", "required": True, "type": "integer", "default": 3},
    {"name": "all", "required": True, "type": "boolean"},
    {"name": "kind", "selector": {"select": {"options": ["auto", "manual"], "translation_key": "kind"}}},
]}
DONE = {"type": "create_entry", "flow_id": "f1"}


@pytest.fixture(scope="module", autouse=True)
def app():
    yield get_wx_app()


@pytest.fixture
def parent():
    parent = wx.Frame(None)
    parent.announce_after_focus = Mock()
    yield parent
    parent.Destroy()


@pytest.fixture
def client():
    client = Mock()
    client.connection.base_url = "https://ha.example"
    client.translations.return_value = TEXTS
    client.websocket_command.return_value = {"issues": [ISSUE, MANUAL]}
    return client


@pytest.fixture
def fix(client):
    return RepairFix(client, ISSUE, "The disk is full")


def test_a_choice_of_fixes_leads_to_a_form(client, fix):
    client.start_repair_fix.return_value = MENU
    step = fix.start(Event())
    client.start_repair_fix.assert_called_once_with("hassio", "abc")
    assert (step.kind, step.text) == ("menu", "sda has 1 GB left.")
    assert step.options == [("clear", "Clear old backups"), ("reboot_now", "reboot_now")]
    client.submit_repair_fix.return_value = FORM
    step = fix.submit({"next_step_id": "clear"}, Event())
    client.submit_repair_fix.assert_called_once_with("f1", {"next_step_id": "clear"})
    assert (step.kind, step.title, step.submit) == ("form", "Clear backups", "Clear them")
    assert [(field.label, field.value) for field in step.fields] == [
        ("Backups to keep", 3), ("All", False), ("Kind", None)]
    assert step.fields[2].info["selector"]["select"]["options"][0] == {"value": "auto", "label": "Automatic"}


def test_how_a_fix_ended(client, fix):
    client.start_repair_fix.return_value = DONE
    assert fix.start(Event()).text == "Repair fixed. The disk is full."
    client.start_repair_fix.return_value = {**DONE, "next_flow": ["config_flow", "x"]}
    assert "more to set up" in fix.start(Event()).text
    client.start_repair_fix.return_value = {"type": "abort", "flow_id": "f1", "reason": "busy"}
    assert fix.start(Event()).text == "The fix stopped. A backup is running."
    fix.cancel()
    client.cancel_repair_fix.assert_not_called()


def test_a_fix_that_takes_a_while_is_followed(client, fix, monkeypatch):
    monkeypatch.setattr(repair_fix, "PROGRESS_POLL_SECONDS", 0)
    working = {"type": "progress", "flow_id": "f1", "step_id": "work"}
    client.start_repair_fix.return_value = working
    client.repair_fix_step.side_effect = [working, DONE]
    assert fix.start(Event()).kind == "fixed"
    assert client.repair_fix_step.call_count == 2


def test_a_fix_given_up_on_is_cancelled(client, fix):
    client.start_repair_fix.return_value = FORM
    stop = Event()
    stop.set()
    fix.start(stop)
    client.cancel_repair_fix.assert_called_once_with("f1")


@pytest.mark.parametrize("step", [
    {"type": "external", "flow_id": "f1", "step_id": "web", "url": "https://example.test"},
    {"type": "form", "flow_id": "f1", "step_id": "s", "data_schema": [{"name": "more", "type": "expandable", "schema": []}]},
])
def test_steps_the_app_cannot_show_are_left_to_home_assistant(client, fix, step):
    client.start_repair_fix.return_value = step
    assert "Home Assistant's own Repairs page" in fix.start(Event()).text
    client.cancel_repair_fix.assert_called_once_with("f1")


def test_the_window_works_through_the_steps(client, fix, parent):
    client.start_repair_fix.return_value = MENU
    dialog = RepairFixDialog(parent, fix, fix.start(Event()))
    assert dialog.options.IsShown() and not dialog.fields_panel.IsShown()
    client.submit_repair_fix.return_value = FORM
    dialog.on_submit(None)
    client.submit_repair_fix.assert_called_with("f1", {"next_step_id": "clear"})
    assert not dialog.options.IsShown() and dialog.fields_panel.IsShown()
    assert dialog.FindWindow(wx.ID_OK).GetLabel() == "Clear them"
    dialog.fields["keep"].control.SetValue("0")
    dialog.fields["kind"].control.SetStringSelection("Automatic")
    client.submit_repair_fix.return_value = {**FORM, "errors": {"keep": "too_few"}}
    dialog.on_submit(None)
    client.submit_repair_fix.assert_called_with("f1", {"keep": 0, "all": False, "kind": "auto"})
    parent.announce_after_focus.assert_called_with("Keep at least one.")
    assert [field.value() for field in dialog.fields.values()] == [0, False, "auto"]
    client.submit_repair_fix.side_effect = HomeAssistantRequestError("No answer.")
    dialog.on_submit(None)
    assert dialog.status.GetLabel() == "No answer." and dialog.step.kind == "form"
    client.submit_repair_fix.side_effect = None
    client.submit_repair_fix.return_value = DONE
    with patch.object(dialog, "EndModal") as end:
        dialog.on_submit(None)
    end.assert_called_once()
    assert dialog.step.kind == "fixed"
    dialog.Destroy()


def test_closing_the_window_cancels_the_fix(client, parent):
    client.start_repair_fix.return_value = FORM
    cancelled = Event()
    client.cancel_repair_fix.side_effect = lambda _flow_id: cancelled.set()
    with patch.object(RepairFixDialog, "ShowModal", return_value=wx.ID_CANCEL):
        assert fix_repair(parent, client, ISSUE, "The disk is full") == (False, "Fix cancelled.")
    assert cancelled.wait(5)


def test_a_fix_that_cannot_start_says_why(client, parent):
    client.start_repair_fix.side_effect = HomeAssistantRequestError("Not fixable.")
    assert fix_repair(parent, client, ISSUE, "The disk is full") == (False, "Not fixable.")


@pytest.mark.parametrize("link, opened", [
    ("https://example.test/a", "https://example.test/a"), ("/config/logs", "https://ha.example/config/logs"),
    ("homeassistant://config/storage", "https://ha.example/config/storage"),
    ("file:///c:/x", ""), ("javascript:x", ""), (None, ""),
])
def test_links_open_web_pages_only(link, opened):
    assert repair_link({"learn_more_url": link}, "https://ha.example/") == opened


# The Administration centre

@pytest.fixture
def admin(client, parent):
    live = Mock(client=client)
    announce = Mock()
    dialog = LiveAdministrationDialog(parent, LiveAdministrationController(live), announce, "Repairs", "hassio/abc")
    dialog.announced = announce
    yield dialog
    dialog.Destroy()


def test_a_repair_is_fixed_from_administration(admin, client):
    assert admin.fix_button.IsEnabled() and admin.link_button.IsEnabled() and admin.ignore_button.IsEnabled()
    client.start_repair_fix.return_value = DONE
    client.websocket_command.return_value = {"issues": [MANUAL]}
    admin.on_fix(None)
    admin.announced.assert_called_with("Repair fixed. The disk is full.")
    assert [item.item_id for item in admin.items] == ["hue/yaml"]
    assert not admin.fix_button.IsEnabled() and admin.link_button.IsEnabled()
    assert "no automatic fix" in admin.details.GetValue()
    with patch.object(repairs.webbrowser, "open", return_value=True) as browser:
        admin.on_link(None)
    browser.assert_called_once_with("https://example.test/guide")


def test_warnings_are_cleared_in_home_assistant(client):
    live = LiveAdministrationController(Mock(client=client))
    client.system_log.return_value = [{"level": "ERROR", "message": ["Failed"]}]
    client.error_log.return_value = ""
    warnings, log = live.items("Logs")
    assert live.can_dismiss(warnings) and live.is_warnings(warnings) and not live.can_dismiss(log)
    assert live.dismiss(warnings) == "Warnings and errors cleared."
    client.call_developer_action.assert_called_once_with("system_log", "clear")
    client.system_log.return_value = []
    assert not live.can_dismiss(live.items("Logs")[0])


def test_the_dismiss_button_says_what_it_clears(admin):
    for item, label in (
        (AdministrationItem("logs", "Logs", "Warnings and errors", "1 entries", {"entries": 1}, "x"), "Clear warnings"),
        (AdministrationItem("n", "Notifications", "Hello", "", {}, "x"), "Dismiss"),
    ):
        admin.items = [item]
        admin._show_items()
        assert admin.dismiss_button.GetLabelText() == label and admin.dismiss_button.IsEnabled()


# The startup summary

@pytest.fixture
def summary(client, parent):
    rows = [SummaryRow(repair.title, repair.details, "Repairs", repair.item_id, repair) for repair in load_repairs(client)]
    dialog = StartupSummaryDialog(parent, [*rows, SummaryRow("Core", "Update", "Updates", "update.core")], client)
    yield dialog
    dialog.Destroy()


def test_repairs_are_dealt_with_in_the_startup_summary(summary, client, parent):
    client.start_repair_fix.return_value = DONE
    summary.on_fix(None)
    parent.announce_after_focus.assert_called_with("Repair fixed. The disk is full.")
    assert summary.list.GetStrings()[0].startswith("hue") and not summary.fix_button.IsEnabled()
    summary.on_ignore(None)
    client.websocket_command.assert_called_with(
        {"id": 1, "type": "repairs/ignore_issue", "domain": "hue", "issue_id": "yaml", "ignore": True})
    assert summary.list.GetStrings() == ["Core"]
    assert not (summary.ignore_button.IsEnabled() or summary.link_button.IsEnabled())


def test_a_repair_that_was_not_dealt_with_stays(summary, client):
    client.websocket_command.side_effect = HomeAssistantRequestError("Unauthorized.")
    summary.on_ignore(None)
    client.start_repair_fix.return_value = {"type": "abort", "flow_id": "f1", "reason": "busy"}
    summary.on_fix(None)
    assert summary.list.GetCount() == 3 and summary.status.GetLabel() == "The fix stopped. A backup is running."


def test_the_summary_closes_after_the_last_item(summary):
    del summary.rows[1:]
    with patch.object(summary, "EndModal") as end:
        summary.on_ignore(None)
    end.assert_called_once_with(wx.ID_CLOSE)


# What is sent

def test_the_requests_home_assistant_expects():
    rest = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
    with patch.object(rest, "_request", return_value={}) as request:
        rest.start_repair_fix("hue", "a/b")
        rest.repair_fix_step("f/1")
        rest.submit_repair_fix("f1", {})
        rest.cancel_repair_fix("f1")
    path = "/api/repairs/issues/fix"
    assert [call.args for call in request.call_args_list] == [
        ("POST", path, {"handler": "hue", "issue_id": "a/b"}), ("GET", f"{path}/f%2F1", None),
        ("POST", f"{path}/f1", {}), ("DELETE", f"{path}/f1", None)]


def test_a_rejected_form_says_which_field():
    rest = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
    error = HTTPError("https://ha.example", 400, "Bad", {}, io.BytesIO(b'{"errors": {"keep": "expected int"}}'))
    with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=error):
        with pytest.raises(HomeAssistantRequestError, match="keep: expected int"):
            rest.submit_repair_fix("f1", {})
