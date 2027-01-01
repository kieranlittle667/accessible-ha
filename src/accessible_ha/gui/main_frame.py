"""Main native frame: view navigation, content list, and restrained output."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import platform
import threading
import webbrowser

import wx

from accessible_ha.accessibility.speech import ScreenReaderOutput
from accessible_ha.administration import DemoAdministrationController
from accessible_ha.demo import BlankEntityController, DemoEntityController
from accessible_ha.gui.lists import MENU_TYPEAHEAD_RESET_SECONDS, TypeAhead, load_in_background
from accessible_ha.gui.settings import HotkeyValidationError, parse_global_hotkey
from accessible_ha.homeassistant.auth import (
    HomeAssistantOAuth,
    LoopbackLogin,
    OAuthCallbackError,
    decode_stored_login,
    encode_stored_login,
    refresh_access_token,
)
from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.live_socket import LiveStateSubscription
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.maintenance import DEFAULT_BATTERY_LEVEL, SummaryRow, startup_summary
from accessible_ha.models import ActivityEntry, Entity, EntityCollection, domain_view_label, sort_activity
from accessible_ha.security.credential_store import CredentialStore
from accessible_ha import __version__
from accessible_ha.updater import (
    PROJECT_URL,
    fetch_releases,
    format_release_notes,
    latest_release,
    parse_version,
    release_asset,
    start_self_update,
    take_macos_update_result,
    update_release_notes,
)


CORE_VIEW_LABELS = (
    "Logbook",
    "Favourites",
    "Areas",
    "All entities",
)
VIEW_ORDER_KEY = "view_order_v2"
HIDDEN_DOMAINS_KEY = "hidden_domains"
FAVOURITE_ENTITIES_KEY = "favourite_entities"
SHOW_BACKGROUND_ENTITIES_KEY = "show_hidden_and_diagnostic_entities"
SAVED_INSTANCE_URL_KEY = "saved_instance_url"
SAVED_ALLOW_INSECURE_LOCAL_KEY = "saved_allow_insecure_local"
SAVED_CA_FILE_KEY = "saved_ca_file"
GLOBAL_HOTKEY_KEY = "global_hotkey"
AUTO_REFRESH_INTERVAL_MS = 10_000
# While pushed updates are flowing, polling is only a safety net for the selected view.
LIVE_SAFETY_REFRESH_INTERVAL_MS = 60_000
LIVE_UPDATE_DEBOUNCE_MS = 300
# Moving through Views loads a view after a short pause, a few rows at a time, so key
# presses are never held up by a long list.
VIEW_LOAD_DELAY_MS = 150
VIEW_LOAD_STEP_MS = 10
VIEW_LOAD_ROWS = 100
# How often an update offer or the startup summary looks again for a moment to appear.
UPDATE_OFFER_RETRY_MS = 5_000
STARTUP_SUMMARY_KEY = "startup_summary"
BATTERY_LEVEL_KEY = "low_battery_level"
UPDATE_CHECK_FREQUENCY_KEY = "update_check_frequency"
LAST_UPDATE_CHECK_KEY = "last_update_check_utc"
UPDATE_CHECK_INTERVALS = {
    "Hourly": timedelta(hours=1),
    "Every 6 hours": timedelta(hours=6),
    "Every 12 hours": timedelta(hours=12),
    "Daily": timedelta(days=1),
    "Weekly": timedelta(days=7),
}


class MainFrame(wx.Frame):
    def __init__(
        self,
        controller: BlankEntityController | DemoEntityController | LiveEntityController,
        config=None,
        credentials=None,
    ) -> None:
        super().__init__(None, title="accessible-ha", size=(900, 640))
        self.controller = controller
        self.administration = DemoAdministrationController()
        self.credentials = credentials or CredentialStore()
        self.speech = ScreenReaderOutput()
        self.pending_announcement: wx.CallLater | None = None
        self.search_query = ""
        self.views_typeahead = TypeAhead(MENU_TYPEAHEAD_RESET_SECONDS)
        self.items_typeahead = TypeAhead()
        self.macos_context_menu = None
        self.items: list[Entity | ActivityEntry] = []
        self._shown_list: tuple[str, str] | None = None  # view and search behind self.items
        self._listed_keys: list = []  # what each row of the item list stands for
        self._loading_view: str | None = None  # view being loaded a few rows at a time
        self._loading_labels: list[str] | None = None  # None until the view has been read
        self._loading_selection = wx.NOT_FOUND
        self._loading_key = None  # item to select again if the view contains it
        self._refresh_after_loading = False
        # This internal namespace is deliberately retained for settings compatibility.
        self.config = config or self._open_config()
        self.global_hotkey_text = self.config.Read(GLOBAL_HOTKEY_KEY, "")
        self.global_hotkey_id = wx.NewIdRef()
        self.global_hotkey_registered = False
        self.hidden_domains = self._load_hidden_domains()
        self.show_background_entities = self.config.Read(SHOW_BACKGROUND_ENTITIES_KEY, "0") == "1"
        self.entity_collection = (
            self.controller.cached_entities() if isinstance(self.controller, LiveEntityController)
            else self.controller.refresh()
        )
        self.action_in_progress = False
        self.connection_in_progress = False
        self.pending_sign_in: threading.Event | None = None  # set to give up on the browser
        self.connection_lost = False

        self.live_subscription: LiveStateSubscription | None = None
        self.live_connected = False
        self._live_flush_pending = False
        self._live_structure_changed = False
        self.favourite_entity_ids = self._load_favourite_entities()
        self._apply_favourites()
        self.domain_views: dict[str, str] = {}
        self.view_order = self._load_view_order(self._available_views())
        self.Center()
        self._build_ui()
        self._build_menu()
        self._bind_events()
        self._install_macos_context_menu()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_ICONIZE, self.on_iconize)
        self.auto_refresh_timer = wx.Timer(self)
        self.update_check_timer = wx.Timer(self)
        self.view_load_timer = wx.Timer(self)
        self.update_check_in_progress = False
        self.pending_update_offer: wx.CallLater | None = None
        self.startup_summary_done = False  # it's shown for the first connection only
        self.pending_startup_summary: wx.CallLater | None = None
        self.auto_refresh_in_progress = False
        self.pending_auto_refresh_view: str | None = None
        self.pending_auto_refresh_manual = False
        self.closing = False
        self.Bind(wx.EVT_TIMER, self.on_auto_refresh_timer, self.auto_refresh_timer)
        self.Bind(wx.EVT_TIMER, self.on_update_check_timer, self.update_check_timer)
        self.Bind(wx.EVT_TIMER, self.on_view_load_timer, self.view_load_timer)
        self.Bind(wx.EVT_HOTKEY, self.on_global_hotkey, id=self.global_hotkey_id)
        self.refresh_views()
        self._update_auto_refresh()
        if isinstance(self.controller, BlankEntityController):
            self._set_instance_status("Not connected")
            self.status_bar.SetStatusText("Not connected. Use Connect to Home Assistant to begin.")
        else:
            self._set_instance_status("Demo home")
            self.status_bar.SetStatusText("Demo mode. Connect to Home Assistant is not active yet.")
        hotkey_status = self._apply_global_hotkey(self.global_hotkey_text)
        if self.global_hotkey_text and not self.global_hotkey_registered:
            self.status_bar.SetStatusText(hotkey_status)
        self.views.SetFocus()

    def activate_initial_focus(self) -> None:
        """Focus a real child after the native top-level window is visible."""
        if self.closing:
            return
        self.Raise()
        self.views.SetFocus()

    def _build_ui(self) -> None:
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        columns = wx.BoxSizer(wx.HORIZONTAL)
        view_column = wx.BoxSizer(wx.VERTICAL)
        view_column.Add(wx.StaticText(panel, label="&Views:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.views = wx.ListBox(panel, choices=list(self.view_order), style=wx.LB_SINGLE)
        self.views.SetName("Views")
        self.views.SetSelection(0)
        view_column.Add(self.views, 1, wx.ALL | wx.EXPAND, 8)
        columns.Add(view_column, 0, wx.EXPAND)

        item_column = wx.BoxSizer(wx.VERTICAL)
        item_column.Add(wx.StaticText(panel, label="&Items:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.item_list = wx.ListBox(panel, style=wx.LB_SINGLE)
        self.item_list.SetName("Items")
        item_column.Add(self.item_list, 1, wx.ALL | wx.EXPAND, 8)
        columns.Add(item_column, 1, wx.EXPAND)
        outer.Add(columns, 1, wx.EXPAND)
        panel.SetSizer(outer)
        self.status_bar = self.CreateStatusBar(2)
        self.status_bar.SetStatusWidths([-1, 280])

    def _set_instance_status(self, instance: str) -> None:
        self.status_bar.SetStatusText(f"Instance: {instance}", 1)

    def _build_menu(self) -> None:
        bar = wx.MenuBar()
        application = wx.Menu()
        connect = application.Append(-1, "Connect to Home Assistant...\tCtrl+Shift+C")
        # wx maps Ctrl to Command on macOS. "Cmd" is not a recognised
        # accelerator modifier and leaves a bare R, stealing list type-ahead.
        refresh_shortcut = "Ctrl+R" if self._is_macos() else "F5"
        self.refresh_menu_item = application.Append(-1, f"Refresh\t{refresh_shortcut}")
        application.AppendSeparator()
        exit_item = application.Append(wx.ID_EXIT, "Exit\tAlt+X")
        self.Bind(wx.EVT_MENU, self.on_connect, connect)
        self.Bind(wx.EVT_MENU, self.on_refresh, self.refresh_menu_item)
        self.Bind(wx.EVT_MENU, lambda _event: self.Close(), exit_item)
        bar.Append(application, "&Application")

        navigation = wx.Menu()
        self.navigation_menu = navigation
        self.view_menu_items: list[wx.MenuItem] = []
        self.view_menu_ids: list[wx.WindowIDRef] = []
        self._rebuild_view_menu_items()
        navigation.AppendSeparator()
        move_up_label = "Move selected view up"
        move_down_label = "Move selected view down"
        if not self._is_macos():
            move_up_label += "\tAlt+Up"
            move_down_label += "\tAlt+Down"
        self.move_up_menu_item = navigation.Append(-1, move_up_label)
        self.move_down_menu_item = navigation.Append(-1, move_down_label)
        self.Bind(
            wx.EVT_MENU,
            lambda _event: self.move_selected_view(-1),
            self.move_up_menu_item,
        )
        self.Bind(
            wx.EVT_MENU,
            lambda _event: self.move_selected_view(1),
            self.move_down_menu_item,
        )
        navigation.AppendSeparator()
        find = navigation.Append(-1, "Find entities...\tCtrl+F")
        self.Bind(wx.EVT_MENU, self.on_find, find)
        self.background_menu_item = navigation.AppendCheckItem(
            -1, "Show hidden and diagnostic entities"
        )
        self.background_menu_item.Check(self.show_background_entities)
        self.Bind(wx.EVT_MENU, self.on_toggle_background_entities, self.background_menu_item)
        settings = navigation.Append(-1, "Settings...\tCtrl+,")
        self.Bind(wx.EVT_MENU, self.on_view_settings, settings)
        bar.Append(navigation, "&Navigation")

        actions = wx.Menu()
        self.primary_menu_item = actions.Append(-1, "No item selected\tReturn")
        self.secondary_menu_item = actions.Append(
            -1, "No secondary control\tShift+Return"
        )
        self.more_actions_menu_item = actions.Append(-1, self._more_actions_menu_label())
        assist_item = actions.Append(-1, "Ask Assist...\tCtrl+Shift+S")
        self.Bind(wx.EVT_MENU, self.on_assist, assist_item)
        self.Bind(wx.EVT_MENU, self.on_primary_action, self.primary_menu_item)
        self.Bind(wx.EVT_MENU, self.on_secondary_action, self.secondary_menu_item)
        self.Bind(wx.EVT_MENU, self.on_item_context_menu, self.more_actions_menu_item)
        bar.Append(actions, "A&ctions")

        administration = wx.Menu()
        administration_centre = administration.Append(
            -1, "Administration centre...\tCtrl+Shift+A"
        )
        developer_tools = administration.Append(
            -1, "Developer tools...\tCtrl+Shift+D"
        )
        self.Bind(wx.EVT_MENU, self.on_administration, administration_centre)
        self.Bind(wx.EVT_MENU, self.on_developer_tools, developer_tools)
        bar.Append(administration, "Ad&ministration")

        help_menu = wx.Menu()
        check_updates = help_menu.Append(-1, "Check for &updates...\tShift+F1")
        version_history = help_menu.Append(-1, "&Version history...")
        help_menu.AppendSeparator()
        project_page = help_menu.Append(-1, "accessible-ha on &GitHub")
        about = help_menu.Append(wx.ID_ABOUT, "&About accessible-ha")
        self.check_updates_menu_item = check_updates
        self.Bind(wx.EVT_MENU, self.on_check_for_updates, check_updates)
        self.Bind(wx.EVT_MENU, self.on_version_history, version_history)
        self.Bind(wx.EVT_MENU, lambda _event: webbrowser.open(PROJECT_URL), project_page)
        self.Bind(wx.EVT_MENU, self.on_about, about)
        bar.Append(help_menu, "&Help")
        self.SetMenuBar(bar)
        self.update_action_menu()

    def _rebuild_view_menu_items(self) -> None:
        """Replace view entries while reusing their finite native control IDs."""
        for item in self.view_menu_items:
            self.navigation_menu.Delete(item)
        self.view_menu_items = []
        while len(self.view_menu_ids) < len(self.view_order):
            index = len(self.view_menu_ids)
            item_id = wx.NewIdRef()
            self.view_menu_ids.append(item_id)
            self.Bind(
                wx.EVT_MENU,
                lambda _event, view=index: self.go_to_view(view),
                id=item_id,
            )
        for index, label in enumerate(self.view_order):
            shortcut = f"\tCtrl+{index + 1}" if index < 9 else ""
            item = self.navigation_menu.Insert(index, self.view_menu_ids[index], f"{label}{shortcut}")
            self.view_menu_items.append(item)

    def _bind_events(self) -> None:
        self.views.Bind(wx.EVT_LISTBOX, self.on_view_changed)
        self.views.Bind(wx.EVT_LISTBOX_DCLICK, self.on_open_view)
        self.views.Bind(wx.EVT_CHAR_HOOK, self.on_view_key)
        self.item_list.Bind(wx.EVT_LISTBOX_DCLICK, self.on_primary_action)
        self.item_list.Bind(wx.EVT_CHAR_HOOK, self.on_item_key)
        self.item_list.Bind(wx.EVT_LISTBOX, self.on_selection)
        self.item_list.Bind(wx.EVT_SET_FOCUS, self.on_item_list_focus)
        self.item_list.Bind(wx.EVT_CONTEXT_MENU, self.on_item_context_menu)

    def _install_macos_context_menu(self) -> None:
        if not self._is_macos():
            return
        try:
            from accessible_ha.gui.macos_context_menu import MacNativeContextMenu
        except ImportError:
            return
        bridge = MacNativeContextMenu(self)
        if bridge.install():
            self.macos_context_menu = bridge

    def _refresh_macos_context_menu(self) -> None:
        if self.macos_context_menu is not None:
            self.macos_context_menu.refresh()

    @staticmethod
    def _open_config() -> wx.ConfigBase:
        if platform.system() == "Linux":
            from accessible_ha.linux import config_file

            return wx.FileConfig("Accessible Home Assistant", localFilename=str(config_file()))
        return wx.Config("Accessible Home Assistant")

    def current_view(self) -> str:
        return self.views.GetStringSelection()

    def _is_macos(self) -> bool:
        return platform.system() == "Darwin"

    def _more_actions_menu_label(self) -> str:
        if self._is_macos():
            return "More actions... (Option+M)"
        return "More actions...\tShift+F10"

    def _more_actions_status_hint(self) -> str:
        if self._is_macos():
            return "Context menu or Option M: more actions."
        return "Shift F10: more actions."

    def _available_views(self) -> list[str]:
        self.domain_views = {
            domain_view_label(domain): domain
            for domain in self.entity_collection.domains()
            if domain not in self.hidden_domains
        }
        other = set(CORE_VIEW_LABELS[1:]) | set(self.domain_views)
        return ["Logbook", *sorted(other, key=str.casefold)]

    def _load_view_order(self, available: list[str]) -> list[str]:
        saved = self.config.Read(VIEW_ORDER_KEY, "")
        saved_order = saved.split("|") if saved else []
        ordered = [label for label in saved_order if label in available]
        # Views that were not there when the order was saved follow their alphabetical neighbour.
        for index, label in enumerate(available):
            if label not in ordered:
                ordered.insert(ordered.index(available[index - 1]) + 1 if index else 0, label)
        return ordered

    def _load_hidden_domains(self) -> set[str]:
        saved = self.config.Read(HIDDEN_DOMAINS_KEY, "")
        return {domain for domain in saved.split("|") if domain}

    def _save_hidden_domains(self) -> None:
        self.config.Write(HIDDEN_DOMAINS_KEY, "|".join(sorted(self.hidden_domains)))
        self.config.Flush()

    def _load_favourite_entities(self) -> set[str]:
        saved = self.config.Read(FAVOURITE_ENTITIES_KEY, "__default__")
        if saved == "__default__":
            return {
                entity.entity_id
                for entity in self.entity_collection.all()
                if entity.favorite
            }
        return {entity_id for entity_id in saved.split("|") if entity_id}

    def _save_favourite_entities(self) -> None:
        self.config.Write(
            FAVOURITE_ENTITIES_KEY,
            "|".join(sorted(self.favourite_entity_ids)),
        )
        self.config.Flush()

    def _apply_favourites(self) -> None:
        for entity in self.entity_collection.all():
            entity.favorite = entity.entity_id in self.favourite_entity_ids

    def _save_view_order(self) -> None:
        order = list(self.view_order)
        saved = [label for label in self.config.Read(VIEW_ORDER_KEY, "").split("|") if label]
        # Views that are hidden or not loaded stay after the view they followed.
        for index, label in enumerate(saved):
            if label not in order:
                order.insert(order.index(saved[index - 1]) + 1 if index else 0, label)
        self.config.Write(VIEW_ORDER_KEY, "|".join(order))
        self.config.Flush()

    def _apply_global_hotkey(self, text: str) -> str:
        if self.global_hotkey_registered:
            self.UnregisterHotKey(self.global_hotkey_id)
            self.global_hotkey_registered = False
        try:
            normalized, binding = parse_global_hotkey(text)
        except HotkeyValidationError as error:
            self.global_hotkey_text = ""
            return f"Global show hotkey disabled: {error}"
        self.global_hotkey_text = normalized
        if binding is None:
            return "Global show hotkey disabled."
        modifiers, keycode = binding
        if platform.system() == "Linux":
            self.global_hotkey_registered = False
            return "Global hotkeys are not available on Linux."
        try:
            self.global_hotkey_registered = self.RegisterHotKey(
                self.global_hotkey_id, modifiers, keycode
            )
        except (NotImplementedError, RuntimeError):
            self.global_hotkey_registered = False
        if self.global_hotkey_registered:
            return f"Global show hotkey active: {normalized}."
        return f"Could not register global hotkey {normalized}; it may already be in use."

    def on_global_hotkey(self, _event: wx.HotkeyEvent) -> None:
        if self.IsIconized():
            self.Iconize(False)
        if not self.IsShown():
            self.Show()
        dialog = self._open_dialog()
        if dialog is not None:
            # The main window is disabled, so leave focus where it was in the dialog.
            dialog.Raise()
            return
        self.Raise()
        wx.CallAfter(self.activate_initial_focus)

    def _save_connection_location(self, settings: ConnectionSettings) -> None:
        self.config.Write(SAVED_INSTANCE_URL_KEY, settings.base_url)
        self.config.Write(
            SAVED_ALLOW_INSECURE_LOCAL_KEY,
            "1" if settings.base_url.lower().startswith("http://") else "0",
        )
        self.config.Write(SAVED_CA_FILE_KEY, settings.ca_file)
        self.config.Flush()

    def _saved_connection_settings(self) -> ConnectionSettings | None:
        base_url = self.config.Read(SAVED_INSTANCE_URL_KEY, "").strip()
        if not base_url:
            return None
        allow_insecure = self.config.Read(SAVED_ALLOW_INSECURE_LOCAL_KEY, "0") == "1"
        try:
            return ConnectionSettings.create(
                base_url, allow_insecure_local=allow_insecure,
                ca_file=self.config.Read(SAVED_CA_FILE_KEY, ""),
            )
        except ConnectionValidationError:
            return None

    def rebuild_view_list(self, preferred_view: str | None = None) -> None:
        self.view_order = self._load_view_order(self._available_views())
        self.views.Set(self.view_order)
        selected = (
            self.view_order.index(preferred_view)
            if preferred_view in self.view_order
            else 0
        )
        self.views.SetSelection(selected)
        self._rebuild_view_menu_items()

    def selected_item(self) -> Entity | ActivityEntry | None:
        selection = self.item_list.GetSelection()
        if selection == wx.NOT_FOUND or selection >= len(self.items):
            return None
        return self.items[selection]

    def _item_selection_key(self, item: Entity | ActivityEntry | None):
        if isinstance(item, Entity):
            return ("entity", item.entity_id)
        if isinstance(item, ActivityEntry):
            return ("activity", item.when, item.entity_id, item.name, item.message)
        return None

    def update_action_menu(self) -> None:
        item = self.selected_item()
        primary_label = "No item selected"
        primary_enabled = False
        secondary_label = "No secondary control"
        secondary_enabled = False
        if isinstance(item, Entity):
            primary_label = item.primary_action()
            primary_enabled = True
            control = item.secondary_control()
            if control is not None:
                secondary_label = control.action
                secondary_enabled = True
        elif isinstance(item, ActivityEntry):
            primary_label = "View details"
            primary_enabled = True
        self.primary_menu_item.SetItemLabel(f"{primary_label}\tReturn")
        self.primary_menu_item.Enable(primary_enabled)
        self.secondary_menu_item.SetItemLabel(f"{secondary_label}\tShift+Return")
        self.secondary_menu_item.Enable(secondary_enabled)
        self._refresh_macos_context_menu()

    def refresh_views(self) -> None:
        """Show the current view now, in full."""
        if self._loading_view is None:
            selected_key = self._item_selection_key(self.selected_item())
        else:
            selected_key = self._loading_key
            self.view_load_timer.Stop()
            self._loading_view = None
        labels, selection = self._read_view(selected_key)
        self._sync_item_list(labels, selection)
        self.update_action_menu()

    def _refresh_views_in_background(self) -> None:
        """Show changes that arrived by themselves, without holding up a view that is loading."""
        if self._loading_view is None:
            self.refresh_views()
        elif self._loading_view == self.current_view():
            self._refresh_after_loading = True
        else:
            self._load_view_soon()

    def _load_view_soon(self) -> None:
        """Load the selected view once the user stops on it."""
        if self._loading_view is None:
            self._loading_key = self._item_selection_key(self.selected_item())
        self._loading_view = self.current_view()
        self._loading_labels = None
        self._refresh_after_loading = False
        # Items from the previous view must not be acted on under the new one.
        self.items = []
        self._listed_keys = []
        self.item_list.Clear()
        self.update_action_menu()
        self.view_load_timer.StartOnce(VIEW_LOAD_DELAY_MS)

    def on_view_load_timer(self, _event: wx.TimerEvent) -> None:
        if not self.closing and self._loading_view is not None:
            self._load_rows(VIEW_LOAD_ROWS)

    def on_item_list_focus(self, event: wx.FocusEvent) -> None:
        self._finish_loading_view()
        event.Skip()

    def _finish_loading_view(self) -> None:
        if not self.closing and self._loading_view is not None:
            self._load_rows(None)

    def _load_rows(self, limit: int | None) -> None:
        self.view_load_timer.Stop()
        if self._loading_labels is None:
            self._loading_labels, self._loading_selection = self._read_view(self._loading_key)
        labels, selection = self._loading_labels, self._loading_selection
        start = self.item_list.GetCount()
        end = len(labels) if limit is None else min(start + limit, len(labels))
        if start < end:
            self.item_list.Freeze()
            try:
                self.item_list.Append(labels[start:end])
                if start <= selection < end:
                    self.item_list.SetSelection(selection)
            finally:
                self.item_list.Thaw()
            if start <= selection < end:
                self.update_action_menu()
        if end < len(labels):
            self.view_load_timer.StartOnce(VIEW_LOAD_STEP_MS)
            return
        self._loading_view = None
        self._listed_keys = [self._item_selection_key(item) for item in self.items]
        if self._refresh_after_loading:
            self.refresh_views()
        self._update_auto_refresh()
        self._request_auto_refresh(queue_if_busy=True)

    def _read_view(self, selected_key) -> tuple[list[str], int]:
        """Read the current view into self.items, giving its labels and the row to select."""
        entities = self.entity_collection
        view = self.current_view()
        shown_list = (view, self.search_query)
        # Keep the position if the selected item goes, but start another list at the top.
        previous_selection = self.item_list.GetSelection() if shown_list == self._shown_list else 0
        self._shown_list = shown_list
        if view == "Favourites":
            self.items = entities.favorites()
        elif view == "Areas":
            self.items = self._visible(entities.grouped_by_area())
        elif view == "All entities":
            self.items = self._visible(entities.search(self.search_query))
        elif view in self.domain_views:
            domain = self.domain_views[view]
            # Home Assistant files every update entity under config or diagnostic,
            # so only the user's own hiding applies to the Updates view.
            self.items = self._visible(entities.in_domains(domain), keep_categorised=domain == "update")
        else:
            try:
                self.items = sort_activity(
                    self.controller.cached_activity() if isinstance(self.controller, LiveEntityController)
                    else self.controller.activity()
                )
            except HomeAssistantRequestError as error:
                self.items = []
                self.status_bar.SetStatusText(str(error))
        labels = []
        for item in self.items:
            if isinstance(item, Entity) and view == "Areas":
                labels.append(f"{item.area}: {item.spoken_label()}")
            else:
                labels.append(item.spoken_label())
        selection = wx.NOT_FOUND
        if self.items:
            selection = next(
                (
                    index
                    for index, item in enumerate(self.items)
                    if self._item_selection_key(item) == selected_key
                ),
                previous_selection if 0 <= previous_selection < len(self.items) else 0,
            )
        return labels, selection

    def _visible(self, entities: list[Entity], keep_categorised: bool = False) -> list[Entity]:
        """Leave out hidden, diagnostic and config entities unless asked for."""
        if self.show_background_entities:
            return entities
        if keep_categorised:
            return [entity for entity in entities if not entity.hidden]
        return [entity for entity in entities if not entity.is_background]

    def on_toggle_background_entities(self, _event: wx.CommandEvent | None) -> None:
        self.show_background_entities = not self.show_background_entities
        self.config.Write(SHOW_BACKGROUND_ENTITIES_KEY, "1" if self.show_background_entities else "0")
        self.config.Flush()
        self.background_menu_item.Check(self.show_background_entities)
        self.refresh_views()
        message = (
            "Showing hidden and diagnostic entities."
            if self.show_background_entities
            else "Hiding hidden and diagnostic entities."
        )
        self.status_bar.SetStatusText(message)
        self.announce_after_focus(message)

    def _sync_item_list(self, labels: list[str], selection: int) -> None:
        current_labels = list(self.item_list.GetStrings())
        current_selection = self.item_list.GetSelection()
        current_keys = self._listed_keys
        keys = [self._item_selection_key(item) for item in self.items]
        self._listed_keys = keys
        if current_labels == labels and current_selection == selection:
            return
        self.item_list.Freeze()
        try:
            if not self._update_changed_rows(current_keys, current_labels, keys, labels):
                self.item_list.Set(labels)
            if selection == wx.NOT_FOUND:
                return
            if self.item_list.GetSelection() != selection:
                self.item_list.SetSelection(selection)
            elif selection != current_selection:
                self.item_list.EnsureVisible(selection)
        finally:
            self.item_list.Thaw()

    def _update_changed_rows(
        self, old_keys: list, old_labels: list[str], keys: list, labels: list[str]
    ) -> bool:
        """Change only the rows that differ; False if replacing the whole list is better.

        Every row written is slow and sends accessibility events, so new Logbook
        entries at the top must not rewrite all the rows they push down.
        """
        old = dict(zip(old_keys, old_labels))
        new = set(keys)
        if len(old) != len(old_labels) or len(old_keys) != len(old_labels) or len(new) != len(keys):
            return False
        if [key for key in old_keys if key in new] != [key for key in keys if key in old]:
            return False
        removed = [index for index, key in enumerate(old_keys) if key not in new]
        added = [index for index, key in enumerate(keys) if key not in old]
        renamed = [
            index for index, key in enumerate(keys) if key in old and old[key] != labels[index]
        ]
        if len(removed) + len(added) + len(renamed) > len(labels) // 2:
            return False
        for index in reversed(removed):
            self.item_list.Delete(index)
        for index in added:
            self.item_list.InsertItems([labels[index]], index)
        for index in renamed:
            self.item_list.SetString(index, labels[index])
        return True

    def go_to_view(self, index: int) -> None:
        self.views.SetSelection(index)
        self.refresh_views()
        self._update_auto_refresh()
        self._request_auto_refresh(queue_if_busy=True)
        self.item_list.SetFocus()

    def move_selected_view(self, direction: int) -> None:
        index = self.views.GetSelection()
        target = index + direction
        if index == wx.NOT_FOUND or target < 0 or target >= len(self.view_order):
            return
        self.view_order[index], self.view_order[target] = (
            self.view_order[target],
            self.view_order[index],
        )
        self.views.Set(self.view_order)
        self.views.SetSelection(target)
        for shortcut, item in enumerate(self.view_menu_items, start=1):
            accelerator = f"\tCtrl+{shortcut}" if shortcut <= 9 else ""
            item.SetItemLabel(f"{self.view_order[shortcut - 1]}{accelerator}")
        self._save_view_order()
        self.refresh_views()
        self.views.SetFocus()
        self.status_bar.SetStatusText(
            f"{self.current_view()} moved to position {target + 1}."
        )

    def on_view_changed(self, _event: wx.CommandEvent) -> None:
        self._load_view_soon()

    def on_open_view(self, _event: wx.CommandEvent) -> None:
        if self._loading_view is None:
            self.refresh_views()
        self._finish_loading_view()
        self.item_list.SetFocus()

    def on_view_key(self, event: wx.KeyEvent) -> None:
        if self._handle_list_position_key(event, self.views):
            return
        if not self._is_macos() and event.AltDown() and event.GetKeyCode() == wx.WXK_UP:
            self.move_selected_view(-1)
            return
        if not self._is_macos() and event.AltDown() and event.GetKeyCode() == wx.WXK_DOWN:
            self.move_selected_view(1)
            return
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.on_open_view(event)
            return
        if self._handle_typeahead_key(event, self.views):
            return
        event.Skip()

    def on_selection(self, _event: wx.CommandEvent) -> None:
        item = self.selected_item()
        self.update_action_menu()
        if isinstance(item, Entity):
            control = item.secondary_control()
            secondary = control.action if control is not None else "no secondary control"
            self.status_bar.SetStatusText(
                f"{item.spoken_label()}. Enter: {item.primary_action()}. "
                f"Shift Enter: {secondary}. {self._more_actions_status_hint()}"
            )
        elif item:
            self.status_bar.SetStatusText(f"{item.spoken_label()}. Press Enter for details.")

    def on_item_key(self, event: wx.KeyEvent) -> None:
        if self._handle_list_position_key(event, self.item_list):
            return
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            if event.ShiftDown():
                self.on_secondary_action(None)
            else:
                self.on_primary_action(None)
            return
        if (
            event.GetKeyCode() == wx.WXK_SPACE
            and not event.ControlDown()
            and not event.AltDown()
            and not self._typeahead_in_progress(self.item_list)
        ):
            self.on_primary_action(None)
            return
        if (
            event.GetKeyCode() == wx.WXK_F10 and event.ShiftDown()
            or event.GetKeyCode() == getattr(wx, "WXK_WINDOWS_MENU", -1)
            or self._is_macos_option_m(event)
        ):
            self.on_item_context_menu(None)
            return
        if self._handle_typeahead_key(event, self.item_list):
            return
        event.Skip()

    def _handle_list_position_key(self, event: wx.KeyEvent, target: wx.ListBox) -> bool:
        key = event.GetKeyCode()
        if key == wx.WXK_HOME or (
            self._is_macos()
            and key == wx.WXK_UP
            and event.AltDown()
            and not event.ControlDown()
            and not event.ShiftDown()
            and not event.MetaDown()
        ):
            return self._select_list_position(target, 0)
        if key == wx.WXK_END or (
            self._is_macos()
            and key == wx.WXK_DOWN
            and event.AltDown()
            and not event.ControlDown()
            and not event.ShiftDown()
            and not event.MetaDown()
        ):
            return self._select_list_position(target, target.GetCount() - 1)
        return False

    def _select_list_position(self, target: wx.ListBox, index: int) -> bool:
        if target.GetCount() == 0:
            return True
        target.SetSelection(max(0, min(index, target.GetCount() - 1)))
        if target is self.views:
            self._load_view_soon()
        else:
            self.on_selection(None)
        return True

    def _is_macos_option_m(self, event: wx.KeyEvent) -> bool:
        if not self._is_macos() or not event.AltDown() or event.ShiftDown():
            return False
        if event.ControlDown() or event.MetaDown():
            return False
        key = event.GetKeyCode()
        return key in (ord("M"), ord("m"))

    def _typeahead_in_progress(self, target: wx.ListBox, now: float | None = None) -> bool:
        """True while the user is part-way through typing a name in this list.

        Space is both "run the main action" and a character in multi-word names
        such as "front door". Without this check, typing "front door" would run
        the action of the item matching "front" (for example unlock a door).
        """
        return self._typeahead_for(target).in_progress(now)

    def _typeahead_for(self, target: wx.ListBox) -> TypeAhead:
        return self.views_typeahead if target is self.views else self.items_typeahead

    def _handle_typeahead_key(self, event: wx.KeyEvent, target: wx.ListBox) -> bool:
        if event.ControlDown() or event.AltDown() or event.MetaDown():
            return False
        key = event.GetUnicodeKey()
        if key == wx.WXK_NONE or key < 32:
            return False
        character = chr(key)
        if not character.isprintable():
            return False
        return self._select_by_typeahead(target, character)

    def _select_by_typeahead(
        self, target: wx.ListBox, character: str, now: float | None = None
    ) -> bool:
        index = self._typeahead_for(target).find(
            target.GetStrings(), target.GetSelection(), character, now
        )
        if index == wx.NOT_FOUND:
            return True
        target.SetSelection(index)
        if target is self.views:
            self._load_view_soon()
        else:
            self.on_selection(None)
        return True

    def on_primary_action(self, _event: wx.CommandEvent | None) -> None:
        item = self.selected_item()
        if item is None:
            return
        if isinstance(item, ActivityEntry):
            self.show_details(item)
            return
        action = item.primary_action()
        control = item.control_for_action(action)
        if control:
            self.show_secondary_control(item, control)
            return
        self.execute_entity_action(item, action)

    def on_secondary_action(self, _event: wx.CommandEvent | None) -> None:
        item = self.selected_item()
        if not isinstance(item, Entity):
            return
        control = item.secondary_control()
        if control is None:
            message = f"{item.name} has no secondary control."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
            return
        self.show_secondary_control(item, control)

    def show_secondary_control(self, entity: Entity, control) -> None:
        from accessible_ha.gui.dialogs import SecondaryControlDialog

        dialog = SecondaryControlDialog(self, entity, control)
        if dialog.ShowModal() == wx.ID_OK:
            self.execute_entity_action(entity, control.action, dialog.selected_value())
        dialog.Destroy()
        self.item_list.SetFocus()

    def _context_menu_position(self, event: wx.Event | None) -> wx.Point:
        if event is not None and hasattr(event, "GetPosition"):
            position = event.GetPosition()
            if position.x >= 0 and position.y >= 0:
                return self.item_list.ScreenToClient(position)
        selection = self.item_list.GetSelection()
        if selection == wx.NOT_FOUND:
            return wx.DefaultPosition
        top_item = self.item_list.GetTopItem()
        item_height = max(self.item_list.GetCharHeight() + 4, 16)
        return wx.Point(8, max(0, selection - top_item) * item_height + item_height // 2)

    def context_actions_for_item(self, item: Entity | ActivityEntry) -> list[str]:
        if not isinstance(item, Entity):
            return ["View details"]
        actions = item.available_actions()
        if "View details" in actions:
            actions.insert(actions.index("View details"), "View history")
        return actions

    def on_item_context_menu(self, event: wx.Event | None) -> None:
        item = self.selected_item()
        if item is None:
            return
        menu = wx.Menu()
        for action in self.context_actions_for_item(item):
            menu_item = menu.Append(wx.ID_ANY, action)
            menu.Bind(
                wx.EVT_MENU,
                lambda _event, selected_action=action: self.execute_item_context_action(
                    item, selected_action
                ),
                menu_item,
            )
        self.item_list.PopupMenu(menu, self._context_menu_position(event))
        menu.Destroy()

    def execute_item_context_action(self, item: Entity | ActivityEntry, action: str) -> None:
        if isinstance(item, ActivityEntry):
            self.show_details(item)
            return
        control = item.control_for_action(action)
        if control is not None:
            self.show_secondary_control(item, control)
            return
        self.execute_entity_action(item, action)

    def show_details(self, item: Entity | ActivityEntry) -> None:
        from accessible_ha.gui.dialogs import EntityDetailsDialog

        details = EntityDetailsDialog(self, item)
        details.ShowModal()
        details.Destroy()
        self.item_list.SetFocus()

    def show_history(self, entity: Entity) -> None:
        from accessible_ha.gui.dialogs import HistoryDialog
        from accessible_ha.gui.network_task import run_network_task
        from accessible_ha.models import history_lines

        if not isinstance(self.controller, LiveEntityController):
            self.status_bar.SetStatusText("History needs a connection to Home Assistant.")
            self.announce_after_focus("History needs a connection to Home Assistant.")
            return
        client = self.controller.client
        try:
            rows = run_network_task(
                self, lambda: client.history(entity.entity_id), f"Loading history for {entity.name}...")
        except HomeAssistantRequestError as error:
            self.status_bar.SetStatusText(str(error))
            self.announce_after_focus(str(error))
            return
        dialog = HistoryDialog(self, entity, history_lines(rows))
        dialog.ShowModal()
        dialog.Destroy()
        self.item_list.SetFocus()

    def show_calendar_events(self, entity: Entity) -> None:
        from accessible_ha.gui.lines_dialog import LinesDialog
        from accessible_ha.gui.network_task import run_network_task
        from accessible_ha.models import calendar_event_lines

        if not isinstance(self.controller, LiveEntityController):
            self.status_bar.SetStatusText("Calendar events need a connection to Home Assistant.")
            return
        client = self.controller.client
        try:
            events = run_network_task(
                self, lambda: client.calendar_events(entity.entity_id), f"Loading {entity.name}...")
        except HomeAssistantRequestError as error:
            self.status_bar.SetStatusText(str(error))
            self.announce_after_focus(str(error))
            return
        dialog = LinesDialog(self, f"Events in {entity.name}", "Next 14 days", calendar_event_lines(events),
                             "No events in the next 14 days.")
        dialog.ShowModal()
        dialog.Destroy()
        self.item_list.SetFocus()

    def execute_entity_action(
        self, entity: Entity, action: str, value: float | str | None = None
    ) -> None:
        if action == "View details":
            self.show_details(entity)
            return
        if action == "View history":
            self.show_history(entity)
            return
        result: str | None = None
        if action in {"Add to favourites", "Remove from favourites"}:
            self.set_favourite(entity, action == "Add to favourites")
            result = (
                f"Added {entity.name} to favourites."
                if action == "Add to favourites"
                else f"Removed {entity.name} from favourites."
            )
            self.refresh_views()
            self.status_bar.SetStatusText(result)
        elif action == "View upcoming events":
            self.show_calendar_events(entity)
            return
        elif action == "Install update" and not self.confirm_update(entity):
            self.item_list.SetFocus()
            return
        elif entity.needs_confirmation(action) and not self.confirm_action(entity, action):
            self.item_list.SetFocus()
            return
        else:
            if isinstance(self.controller, LiveEntityController):
                if self.action_in_progress:
                    message = "An action is still in progress."
                    self.status_bar.SetStatusText(message)
                    self.announce_after_focus(message)
                    return
                self.action_in_progress = True
                self.status_bar.SetStatusText(f"Sending {action.lower()} to {entity.name}...")
                threading.Thread(target=self._perform_live_action,
                                 args=(self.controller, entity, action, value), daemon=True).start()
                return
            try:
                result = self.controller.perform_action(entity, action, value)
                self.refresh_views()
                self.status_bar.SetStatusText(result)
            except (HomeAssistantRequestError, ValueError) as error:
                result = str(error)
                self.status_bar.SetStatusText(result)
        self.item_list.SetFocus()
        if result:
            self.announce_after_focus(result)

    def _perform_live_action(self, controller, entity, action, value) -> None:
        try:
            message = controller.perform_action(entity, action, value)
        except Exception as error:
            message = f"Action failed: {error}"
        wx.CallAfter(self._complete_live_action, controller, message)

    def _complete_live_action(self, controller, message: str) -> None:
        if self.closing or controller is not self.controller:
            return
        self.action_in_progress = False
        self.status_bar.SetStatusText(message)
        self.announce_after_focus(message)
        self._request_auto_refresh(queue_if_busy=True)

    def confirm_action(self, entity: Entity, action: str) -> bool:
        dialog = wx.MessageDialog(
            self,
            f"{action} {entity.name}?",
            f"Confirm {action.lower()}",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        accepted = dialog.ShowModal() == wx.ID_YES
        dialog.Destroy()
        return accepted

    def confirm_update(self, entity: Entity) -> bool:
        dialog = wx.MessageDialog(
            self,
            f"Install the available update for {entity.name} now?",
            "Confirm update installation",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        accepted = dialog.ShowModal() == wx.ID_YES
        dialog.Destroy()
        return accepted

    def set_favourite(self, entity: Entity, favorite: bool) -> None:
        if favorite:
            self.favourite_entity_ids.add(entity.entity_id)
        else:
            self.favourite_entity_ids.discard(entity.entity_id)
        # The entity may be from before a refresh, so mark the current ones.
        self._apply_favourites()
        self._save_favourite_entities()

    def announce_after_focus(self, message: str) -> None:
        if self.closing:
            return
        if self.pending_announcement is not None:
            self.pending_announcement.Stop()
        self.pending_announcement = wx.CallLater(650, self._announce, message)

    def _announce(self, message: str) -> None:
        self.pending_announcement = None
        if not self.closing:
            self.speech.speak(message, interrupt=True)

    def on_refresh(self, _event: wx.CommandEvent) -> None:
        view = self.current_view()
        if isinstance(self.controller, LiveEntityController):
            self._request_auto_refresh(manual=True)
            return
        try:
            self.entity_collection = self.controller.refresh()
        except HomeAssistantRequestError as error:
            self.status_bar.SetStatusText(str(error))
            return
        self._apply_favourites()
        self.rebuild_view_list(view)
        self.refresh_views()
        self.status_bar.SetStatusText(f"{view} refreshed.")

    def _update_auto_refresh(self) -> None:
        if (
            not self.closing
            and isinstance(self.controller, LiveEntityController)
            and not self.IsIconized()
        ):
            self.auto_refresh_timer.Start(self._refresh_interval_ms())
        else:
            self.auto_refresh_timer.Stop()

    def _refresh_interval_ms(self) -> int:
        # Logbook entries are not pushed, so that view keeps its fast poll.
        if self.live_connected and self.current_view() != "Logbook":
            return LIVE_SAFETY_REFRESH_INTERVAL_MS
        return AUTO_REFRESH_INTERVAL_MS

    def _start_live_updates(self) -> None:
        self._stop_live_updates()
        controller = self.controller
        if not isinstance(controller, LiveEntityController) or self.closing or self.IsIconized():
            return
        client = controller.client
        connection = getattr(client, "connection", None)
        if not isinstance(connection, ConnectionSettings):
            return
        subscription = LiveStateSubscription(
            connection,
            lambda: getattr(client, "_access_token", ""),
            lambda entity_id, state: wx.CallAfter(self._on_live_event, controller, entity_id, state),
            lambda connected, message: wx.CallAfter(self._on_live_status, controller, connected, message),
            renew_token=getattr(client, "token_renewer", None),
        )
        self.live_subscription = subscription
        subscription.start()

    def _stop_live_updates(self) -> None:
        subscription, self.live_subscription = self.live_subscription, None
        if subscription is not None:
            subscription.stop()
        self.live_connected = False

    def _on_live_status(self, controller, connected: bool, message: str) -> None:
        if self.closing or controller is not self.controller:
            return
        changed = connected != self.live_connected
        self.live_connected = connected
        if not changed:
            return
        self._update_auto_refresh()
        if connected:
            # Anything that changed while the socket was down was missed.
            self._request_auto_refresh(queue_if_busy=True)
        else:
            self.status_bar.SetStatusText(message)

    def _on_live_event(self, controller, entity_id: str, new_state) -> None:
        if self.closing or controller is not self.controller:
            return
        if controller.apply_state_change(entity_id, new_state):
            self._live_structure_changed = True
        collection = controller.cached_entities()
        if collection is not self.entity_collection:
            # A background refresh replaced the entities, so none carry favourites yet.
            self.entity_collection = collection
            self._apply_favourites()
        entity = collection.get(entity_id)
        if entity is not None:
            entity.favorite = entity_id in self.favourite_entity_ids
        if not self._live_flush_pending:
            self._live_flush_pending = True
            wx.CallLater(LIVE_UPDATE_DEBOUNCE_MS, self._flush_live_changes)

    def _flush_live_changes(self) -> None:
        self._live_flush_pending = False
        if self.closing:
            return
        if self._live_structure_changed:
            self._live_structure_changed = False
            if set(self._available_views()) != set(self.view_order):
                self.rebuild_view_list(self.current_view())
        if self.current_view() != "Logbook":
            self._refresh_views_in_background()

    def on_iconize(self, event: wx.IconizeEvent) -> None:
        if event.IsIconized():
            self.auto_refresh_timer.Stop()
            self._stop_live_updates()
        else:
            self._start_live_updates()
            self._update_auto_refresh()
            self._request_auto_refresh(queue_if_busy=True)
        event.Skip()

    def on_auto_refresh_timer(self, _event: wx.TimerEvent) -> None:
        self._request_auto_refresh()

    def _request_auto_refresh(
        self, queue_if_busy: bool = False, manual: bool = False
    ) -> None:
        if self.closing:
            return
        if not isinstance(self.controller, LiveEntityController):
            self.auto_refresh_timer.Stop()
            return
        view = self.current_view()
        if self.auto_refresh_in_progress:
            if queue_if_busy or manual:
                self.pending_auto_refresh_view = view
                self.pending_auto_refresh_manual = self.pending_auto_refresh_manual or manual
            if manual:
                self.status_bar.SetStatusText(f"Refresh queued for {view}.")
            return
        self.auto_refresh_in_progress = True
        controller = self.controller
        if manual:
            self.status_bar.SetStatusText(f"Refreshing {view}...")
        threading.Thread(
            target=self._refresh_current_view_in_background,
            args=(controller, view, manual),
            daemon=True,
        ).start()

    def _refresh_current_view_in_background(
        self, controller: LiveEntityController, view: str, manual: bool = False
    ) -> None:
        try:
            if view == "Logbook":
                controller.refresh_activity(full=manual)
            else:
                controller.refresh()
        except HomeAssistantRequestError as error:
            wx.CallAfter(self._complete_auto_refresh, controller, str(error), view, manual)
            return
        except Exception as error:
            wx.CallAfter(
                self._complete_auto_refresh,
                controller,
                f"Refresh failed: {error}",
                view,
                manual,
            )
            return
        wx.CallAfter(self._complete_auto_refresh, controller, None, view, manual)

    def _complete_auto_refresh(
        self,
        controller: LiveEntityController,
        error_message: str | None,
        refreshed_view: str = "Logbook",
        manual: bool = False,
    ) -> None:
        if self.closing or controller is not self.controller:
            return
        self.auto_refresh_in_progress = False
        pending_view = self.pending_auto_refresh_view
        pending_manual = self.pending_auto_refresh_manual
        self.pending_auto_refresh_view = None
        self.pending_auto_refresh_manual = False
        if error_message:
            self.status_bar.SetStatusText(error_message)
            # Announce once when the link drops, and always for a manual refresh,
            # so a screen reader user is not left with silently stale data.
            if manual or not self.connection_lost:
                self.announce_after_focus(
                    error_message if manual else f"Connection to Home Assistant lost. {error_message}"
                )
            self.connection_lost = True
        elif self.connection_lost:
            self.connection_lost = False
            message = "Connection to Home Assistant restored."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
        if not error_message and self.current_view() == refreshed_view:
            if refreshed_view == "Logbook":
                self._refresh_views_in_background()
            else:
                self.entity_collection = controller.cached_entities()
                self._apply_favourites()
                if set(self._available_views()) != set(self.view_order):
                    self.rebuild_view_list(refreshed_view)
                self._refresh_views_in_background()
            if manual:
                self.status_bar.SetStatusText(f"{refreshed_view} refreshed.")
        if pending_view == self.current_view():
            self._request_auto_refresh(manual=pending_manual)

    def on_find(self, _event: wx.CommandEvent) -> None:
        dialog = wx.TextEntryDialog(self, "Search entity name, area, domain, or state:", "Find entities")
        if dialog.ShowModal() == wx.ID_OK:
            self.search_query = dialog.GetValue().strip()
            self.go_to_view(self.view_order.index("All entities"))
            count = len(self.items)
            message = f"{count} matching {'entity' if count == 1 else 'entities'}."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
        dialog.Destroy()

    def on_view_settings(self, _event: wx.CommandEvent) -> None:
        from accessible_ha.gui.settings import SettingsDialog

        domains = self.entity_collection.domains()
        dialog = SettingsDialog(
            self,
            domains,
            self.hidden_domains,
            self.global_hotkey_text,
            self.config.Read(UPDATE_CHECK_FREQUENCY_KEY, "Startup"),
            self._startup_summary_options(),
            self._battery_level(),
        )
        if dialog.ShowModal() == wx.ID_OK:
            self.hidden_domains = dialog.hidden_domains()
            self._save_hidden_domains()
            self.global_hotkey_text = dialog.hotkey()
            self.config.Write(GLOBAL_HOTKEY_KEY, self.global_hotkey_text)
            frequency = dialog.update_frequency()
            frequency_changed = frequency != self.config.Read(UPDATE_CHECK_FREQUENCY_KEY, "Startup")
            self.config.Write(UPDATE_CHECK_FREQUENCY_KEY, frequency)
            self.config.Write(STARTUP_SUMMARY_KEY, "|".join(sorted(dialog.startup_summary())))
            self.config.Write(BATTERY_LEVEL_KEY, str(dialog.battery_level()))
            self.config.Flush()
            if frequency_changed:
                self.start_automatic_update_checks()
            self.rebuild_view_list(self.current_view())
            self.refresh_views()
            self.status_bar.SetStatusText(f"Settings saved. {self._apply_global_hotkey(self.global_hotkey_text)}")
        dialog.Destroy()
        self.views.SetFocus()

    def _connect_live(
        self, settings: ConnectionSettings, entered_token: str = "", announce: bool = True
    ) -> bool:
        try:
            token = entered_token or self.credentials.load_api_token(settings.base_url)
            refresher = None
            if not token:
                login = decode_stored_login(self.credentials.load_refresh_token(settings.base_url))
                if login is None:
                    message = "No sign-in or API token is stored for this Home Assistant address."
                    wx.CallAfter(self._connection_failed, message, announce)
                    return False
                client_id, refresh_token = login

                def refresher() -> str:
                    return refresh_access_token(settings, client_id, refresh_token)

                token = refresher()
            live_controller = LiveEntityController(HomeAssistantRestClient(settings, token, refresher))
            collection = live_controller.refresh()
            try:
                live_controller.activity()
            except HomeAssistantRequestError:
                # Logbook is optional; the next timer refresh reports its status.
                pass
            if entered_token:
                self.credentials.save_api_token(settings.base_url, entered_token)
                self.credentials.delete_refresh_token(settings.base_url)
            wx.CallAfter(self._finish_live_connection, settings, live_controller, collection, announce)
            return True
        except Exception as error:
            wx.CallAfter(self._connection_failed, str(error), announce)
        return False

    def _connection_failed(self, message: str, announce: bool) -> None:
        self.connection_in_progress = False
        self._set_connection_status(message, announce)

    def _finish_live_connection(
        self,
        settings: ConnectionSettings,
        live_controller: LiveEntityController,
        collection: EntityCollection,
        announce: bool,
    ) -> None:
        if self.closing:
            return
        self._save_connection_location(settings)
        self.connection_in_progress = False
        self.connection_lost = False
        self.action_in_progress = False
        self.auto_refresh_in_progress = False
        self.pending_auto_refresh_view = None
        self.pending_auto_refresh_manual = False
        self.controller = live_controller
        self.entity_collection = collection
        self._apply_favourites()
        self._set_instance_status(settings.base_url)
        self.rebuild_view_list(self.current_view())
        self.refresh_views()
        self._update_auto_refresh()
        self._start_live_updates()
        message = f"Connected to Home Assistant. Loaded {len(collection.all())} entities."
        self._set_connection_status(message, announce)
        self._begin_startup_summary()

    def _startup_summary_options(self) -> set[str]:
        return {option for option in self.config.Read(STARTUP_SUMMARY_KEY, "repairs|updates").split("|") if option}

    def _battery_level(self) -> int:
        level = self.config.Read(BATTERY_LEVEL_KEY, "")
        return int(level) if level.isdecimal() else DEFAULT_BATTERY_LEVEL

    def _begin_startup_summary(self) -> None:
        """Look for what needs attention, the first time the app connects."""
        wanted, controller = self._startup_summary_options(), self.controller
        if self.startup_summary_done:
            return
        self.startup_summary_done = True
        if not wanted:
            return

        def loaded(result: tuple[list[SummaryRow], str] | None, _error: Exception | None) -> None:
            rows, problem = result or ([], "")
            if problem and not self.closing:
                self.status_bar.SetStatusText(problem)
            self._show_startup_summary(controller, rows)

        load_in_background(self, lambda: startup_summary(controller, wanted), loaded)

    def _show_startup_summary(self, controller, rows: list[SummaryRow]) -> None:
        from accessible_ha.gui.summary import StartupSummaryDialog

        self.pending_startup_summary = None
        if self.closing or not rows or controller is not self.controller:
            return
        if not self.IsActive() or self._dialog_is_open():
            # Don't take focus from another app or a dialog in use. Wait to be back in this window.
            self.pending_startup_summary = wx.CallLater(
                UPDATE_OFFER_RETRY_MS, self._show_startup_summary, controller, rows
            )
            return
        dialog = StartupSummaryDialog(self, rows, controller.client)
        chosen = dialog.selected_row() if dialog.ShowModal() == wx.ID_OPEN else None
        dialog.Destroy()
        if chosen is None:
            return
        if chosen.section == "Updates":
            self._go_to_update(chosen.item_id)
        else:
            self.on_administration(None, chosen.section, chosen.item_id)

    def _go_to_update(self, entity_id: str) -> None:
        view = domain_view_label("update")
        if view not in self.view_order:
            message = "The Updates view is hidden. You can show it in Settings."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
            return
        self.go_to_view(self.view_order.index(view))
        index = next((index for index, item in enumerate(self.items)
                      if isinstance(item, Entity) and item.entity_id == entity_id), None)
        if index is not None:
            self.item_list.SetSelection(index)
            self.on_selection(None)

    def _set_connection_status(self, message: str, announce: bool) -> None:
        if self.closing:
            return
        self.status_bar.SetStatusText(message)
        if announce:
            self.announce_after_focus(message)

    def restore_saved_connection(self) -> None:
        settings = self._saved_connection_settings()
        if settings is None:
            return
        self.connection_in_progress = True
        threading.Thread(
            target=self._restore_saved_connection_worker,
            args=(settings,),
            daemon=True,
        ).start()

    def _restore_saved_connection_worker(self, settings: ConnectionSettings) -> None:
        self._connect_live(settings, announce=False)

    def on_connect(self, _event: wx.CommandEvent) -> None:
        from accessible_ha.gui.dialogs import ConnectionDialog

        # A sign-in left unfinished in the browser can be replaced by a new attempt.
        if self.connection_in_progress and self.pending_sign_in is None:
            self._set_connection_status("A connection attempt is still in progress.", True)
            return
        saved = self.config.Read(SAVED_INSTANCE_URL_KEY, "https://homeassistant.local:8123")
        dialog = ConnectionDialog(self, saved, self.config.Read(SAVED_CA_FILE_KEY, ""))
        if dialog.ShowModal() == wx.ID_OK:
            settings, token = dialog.settings(), dialog.access_token()
            if self.pending_sign_in is not None:
                self.pending_sign_in.set()
                self.pending_sign_in = None
            elif self.connection_in_progress:  # the browser finished while this dialog was open
                dialog.Destroy()
                self._set_connection_status("A connection attempt is still in progress.", True)
                return
            self.connection_in_progress = True
            if dialog.use_browser:
                self._set_connection_status("Opening your browser to sign in to Home Assistant...", True)
                self.pending_sign_in = threading.Event()
                threading.Thread(target=self._browser_login_worker,
                                 args=(settings, self.pending_sign_in), daemon=True).start()
            else:
                self._set_connection_status("Connecting to Home Assistant...", False)
                threading.Thread(target=self._connect_live, args=(settings, token), daemon=True).start()
        dialog.Destroy()

    def _finish_waiting_for_browser(self, cancelled: threading.Event) -> None:
        if self.pending_sign_in is cancelled:
            self.pending_sign_in = None

    def _browser_login_worker(self, settings: ConnectionSettings, cancelled: threading.Event) -> None:
        try:
            login = LoopbackLogin()
            configuration = login.configuration
            oauth = HomeAssistantOAuth(settings, configuration)
            if not webbrowser.open(oauth.authorization_url()):
                raise OAuthCallbackError(
                    "Your web browser could not be opened. Use an API token instead, or set a default browser."
                )
            callback = login.wait(300, lambda: self.closing or cancelled.is_set())
            if cancelled.is_set():
                return
            wx.CallAfter(self._finish_waiting_for_browser, cancelled)
            if callback is None:
                raise OAuthCallbackError("Browser sign-in was not finished in time. Please try again.")
            tokens = oauth.exchange_authorization_code(oauth.authorization_code_from_callback(callback))
            refresh_token = tokens.get("refresh_token")
            if not isinstance(refresh_token, str) or not refresh_token:
                raise OAuthCallbackError("Home Assistant did not return a refresh token.")
            self.credentials.save_refresh_token(
                settings.base_url, encode_stored_login(configuration.client_id, refresh_token)
            )
            self.credentials.delete_api_token(settings.base_url)
        except Exception as error:
            wx.CallAfter(self._finish_waiting_for_browser, cancelled)
            wx.CallAfter(self._connection_failed, str(error), True)
            return
        self._connect_live(settings)

    def on_administration(
        self, _event: wx.CommandEvent | None, section: str = "Dashboards", item_id: str | None = None
    ) -> None:
        from accessible_ha.administration import LiveAdministrationController
        from accessible_ha.gui.administration import AdministrationDialog, LiveAdministrationDialog

        if isinstance(self.controller, LiveEntityController):
            dialog = LiveAdministrationDialog(
                self,
                LiveAdministrationController(self.controller, self._battery_level()),
                self.announce_after_focus,
                section,
                item_id,
            )
        elif isinstance(self.controller, BlankEntityController):
            message = "Connect to Home Assistant before using Administration."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
            self.item_list.SetFocus()
            return
        else:
            dialog = AdministrationDialog(self, self.administration, self.announce_after_focus)
        dialog.ShowModal()
        dialog.Destroy()
        if isinstance(self.controller, LiveEntityController):
            self.entity_collection = self.controller.cached_entities()
            self._apply_favourites()
            self.rebuild_view_list(self.current_view())
            self.refresh_views()
        self.item_list.SetFocus()

    def on_assist(self, _event: wx.CommandEvent | None) -> None:
        from accessible_ha.gui.assist import AssistDialog

        if not isinstance(self.controller, LiveEntityController):
            message = "Connect to Home Assistant before using Assist."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
            return
        dialog = AssistDialog(self, self.controller.client, self.announce_after_focus)
        dialog.ShowModal()
        dialog.Destroy()
        self._request_auto_refresh(queue_if_busy=True)
        self.item_list.SetFocus()

    def on_developer_tools(self, _event: wx.CommandEvent) -> None:
        from accessible_ha.gui.developer import DeveloperToolsDialog

        if not isinstance(self.controller, LiveEntityController):
            message = "Connect to Home Assistant before using Developer Tools."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
            return
        dialog = DeveloperToolsDialog(self, self.controller.client)
        dialog.ShowModal()
        dialog.Destroy()
        self._request_auto_refresh(queue_if_busy=True)
        self.item_list.SetFocus()

    def report_last_update(self) -> None:
        """Say how an update installed while the app was closed went."""
        outcome = take_macos_update_result()
        if outcome is None:
            return
        installed, detail = outcome
        if installed:
            message = f"accessible-ha was updated to version {detail}."
            self.status_bar.SetStatusText(message)
            self.announce_after_focus(message)
        else:
            wx.MessageBox(detail, "The update wasn't installed", wx.OK | wx.ICON_ERROR, self)

    def start_automatic_update_checks(self) -> None:
        """Schedule the same silent-unless-available checks used by the reference apps."""
        self.update_check_timer.Stop()
        frequency = self.config.Read(UPDATE_CHECK_FREQUENCY_KEY, "Startup")
        if frequency == "Never":
            return
        interval = UPDATE_CHECK_INTERVALS.get(frequency)
        if interval is not None:
            self.update_check_timer.Start(max(60_000, int(interval.total_seconds() * 1000)))
            if not self._automatic_update_check_is_due(interval):
                return
        self._begin_update_check(manual=False)

    def _automatic_update_check_is_due(self, interval: timedelta) -> bool:
        saved = self.config.Read(LAST_UPDATE_CHECK_KEY, "")
        try:
            last = datetime.fromisoformat(saved).astimezone(timezone.utc)
        except (TypeError, ValueError):
            return True
        return datetime.now(timezone.utc) - last >= interval

    def on_update_check_timer(self, _event: wx.TimerEvent | None) -> None:
        self._begin_update_check(manual=False)

    def on_check_for_updates(self, _event: wx.CommandEvent | None) -> None:
        self._begin_update_check(manual=True)

    def _begin_update_check(self, manual: bool) -> None:
        if self.update_check_in_progress or self.closing:
            if manual:
                self._report_running_update_check()
            return
        self.update_check_in_progress = True
        if manual:
            self.status_bar.SetStatusText("Checking GitHub for updates...")
        threading.Thread(target=self._update_check_worker, args=(manual,), daemon=True).start()

    def _report_running_update_check(self) -> None:
        message = "An update check is already running."
        self.status_bar.SetStatusText(message)
        self.announce_after_focus(message)

    def _update_check_worker(self, manual: bool) -> None:
        releases = None
        error = None
        try:
            releases = fetch_releases()
        except Exception as caught:
            error = caught
        wx.CallAfter(self._complete_update_check, releases, error, manual)

    def _complete_update_check(self, releases, error: Exception | None, manual: bool) -> None:
        self.update_check_in_progress = False
        if self.closing:
            return
        if error is None:
            self.config.Write(LAST_UPDATE_CHECK_KEY, datetime.now(timezone.utc).isoformat())
            self.config.Flush()
        else:
            if manual:
                wx.MessageBox(
                    f"Could not check for updates. GitHub releases may be unavailable, or the network request failed.\n\n{error}",
                    "Check for updates",
                    wx.OK | wx.ICON_INFORMATION,
                    self,
                )
                self.status_bar.SetStatusText("Could not check for updates.")
            return
        release = latest_release(releases or [])
        current = parse_version(__version__)
        remote = parse_version(release.version_text) if release else None
        if release is None or current is None or remote is None:
            if manual:
                wx.MessageBox(
                    "Could not read the latest accessible-ha release version.",
                    "Check for updates",
                    wx.OK | wx.ICON_INFORMATION,
                    self,
                )
            return
        if remote <= current:
            message = f"accessible-ha is up to date. Current version: {__version__}."
            self.status_bar.SetStatusText(message)
            if manual:
                wx.MessageBox(message, "Check for updates", wx.OK | wx.ICON_INFORMATION, self)
            return
        self._offer_update(release, releases or [], manual)

    def _offer_update(self, release, releases, manual: bool) -> None:
        self.pending_update_offer = None
        if self.closing:
            return
        # A scheduled check must not open a second window over this one.
        self.update_check_in_progress = True
        if not manual and self._dialog_is_open():
            # Opening it now would take focus from a dialog that is in use. Wait for it to close.
            self.pending_update_offer = wx.CallLater(
                UPDATE_OFFER_RETRY_MS, self._offer_update, release, releases, manual
            )
            return
        try:
            self._show_update_available(release, releases)
        finally:
            self.update_check_in_progress = False

    @staticmethod
    def _open_dialog() -> wx.Dialog | None:
        """The modal dialog in use, which is the last one opened."""
        dialogs = [
            window for window in wx.GetTopLevelWindows()
            if isinstance(window, wx.Dialog) and window.IsShown() and window.IsModal()
        ]
        return dialogs[-1] if dialogs else None

    def _dialog_is_open(self) -> bool:
        return self._open_dialog() is not None

    def _show_update_available(self, release, releases) -> None:
        from accessible_ha.gui.updates import UpdateAvailableDialog

        dialog = UpdateAvailableDialog(self, release, update_release_notes(releases))
        result = dialog.ShowModal()
        install_id = int(dialog.install_id)
        dialog.Destroy()
        if result != install_id:
            return
        if release_asset(release) is None:
            wx.MessageBox(
                "This release does not include an update package for this operating system. Open the release page to download it manually.",
                "Update package unavailable",
                wx.OK | wx.ICON_INFORMATION,
                self,
            )
            return
        if platform.system() == "Darwin":
            plan = ("accessible-ha will download and verify the update, then close, install it and open "
                    "again. Your settings and saved credentials will be kept.")
            progress = "Downloading and verifying the update..."
        else:
            plan = ("accessible-ha will verify the release signature, close, download and verify the package, "
                    "replace its application files, and restart. Your settings and saved credentials will be kept.")
            progress = "Verifying the signed update and preparing the updater..."
        confirmation = wx.MessageDialog(
            self,
            plan + "\n\nDo you want to continue?",
            "Download and install",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
        )
        confirmed = confirmation.ShowModal() == wx.ID_YES
        confirmation.Destroy()
        if not confirmed:
            return
        from accessible_ha.gui.network_task import NetworkTaskCancelled, run_network_task

        cancelled = threading.Event()
        try:
            if not run_network_task(self, lambda: start_self_update(release, cancelled), progress,
                                    "Updating accessible-ha", cancelled=cancelled,
                                    cancel_message="Update cancelled. Nothing was installed."):
                raise RuntimeError("Automatic installation is available only in the packaged Windows or macOS app.")
        except NetworkTaskCancelled as error:
            self.status_bar.SetStatusText(str(error))
            self.announce_after_focus(str(error))
            return
        except Exception as error:
            wx.MessageBox(str(error), "Could not start updater", wx.OK | wx.ICON_ERROR, self)
            return
        self.Close()

    def on_version_history(self, _event: wx.CommandEvent | None) -> None:
        if self.update_check_in_progress:
            self._report_running_update_check()
            return
        self.update_check_in_progress = True
        self.status_bar.SetStatusText("Loading version history from GitHub...")
        threading.Thread(target=self._version_history_worker, daemon=True).start()

    def _version_history_worker(self) -> None:
        try:
            releases = fetch_releases()
            error = None
        except Exception as caught:
            releases = None
            error = caught
        wx.CallAfter(self._complete_version_history, releases, error)

    def _complete_version_history(self, releases, error: Exception | None) -> None:
        self.update_check_in_progress = False
        if self.closing:
            return
        release = latest_release(releases or []) if error is None else None
        if error is not None or release is None:
            wx.MessageBox(
                f"Could not load version history.\n\n{error or 'No versioned release was found.'}",
                "Version history",
                wx.OK | wx.ICON_INFORMATION,
                self,
            )
            return
        from accessible_ha.gui.updates import VersionHistoryDialog

        dialog = VersionHistoryDialog(self, release, format_release_notes(release.notes))
        dialog.ShowModal()
        dialog.Destroy()
        self.status_bar.SetStatusText(f"Latest release: {release.version_text}.")

    def on_about(self, _event: wx.CommandEvent | None) -> None:
        wx.MessageBox(
            f"accessible-ha {__version__}\n\nA screen-reader-first native desktop client for Home Assistant.",
            "About accessible-ha",
            wx.OK | wx.ICON_INFORMATION,
            self,
        )

    def _shutdown(self) -> None:
        """Release event sources before native window destruction is queued."""
        if self.closing:
            return
        self.closing = True
        self.auto_refresh_timer.Stop()
        self.update_check_timer.Stop()
        self.view_load_timer.Stop()
        if self.pending_update_offer is not None:
            self.pending_update_offer.Stop()
            self.pending_update_offer = None
        if self.pending_startup_summary is not None:
            self.pending_startup_summary.Stop()
            self.pending_startup_summary = None
        self._stop_live_updates()
        if self.global_hotkey_registered:
            self.UnregisterHotKey(self.global_hotkey_id)
            self.global_hotkey_registered = False
        if self.pending_announcement is not None:
            self.pending_announcement.Stop()
            self.pending_announcement = None
        self.speech.shutdown()

    def Destroy(self) -> bool:
        self._shutdown()
        return super().Destroy()

    def on_close(self, event: wx.CloseEvent) -> None:
        self._shutdown()
        event.Skip()
