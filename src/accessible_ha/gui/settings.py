"""Accessible application settings dialogs."""

from __future__ import annotations

from collections.abc import Collection

import wx

from accessible_ha.gui.dialogs import show_status
from accessible_ha.gui.lists import type_to_find
from accessible_ha.maintenance import DEFAULT_BATTERY_LEVEL
from accessible_ha.models import domain_view_label


HOTKEY_DISABLED_LABEL = "Disabled, no global shortcut"
HOTKEY_PRESETS = ("Ctrl+Alt+H", "Ctrl+Shift+H", "Ctrl+Alt+A", "Ctrl+Shift+F12")
UPDATE_CHECK_FREQUENCIES = ("Startup", "Hourly", "Every 6 hours", "Every 12 hours", "Daily", "Weekly", "Never")
# What the summary shown after connecting can include, with the label of its check box.
STARTUP_SUMMARY_OPTIONS = (
    ("repairs", "After connecting, show &repairs"),
    ("updates", "After connecting, show &available Home Assistant updates"),
    ("unavailable", "After connecting, show u&navailable entities"),
)
BATTERY_LEVELS = tuple(range(5, 55, 5))
CUSTOM_MODIFIERS = ("Ctrl", "Alt", "Shift")
CUSTOM_KEYS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + tuple("0123456789") + tuple(
    f"F{number}" for number in range(1, 13)
)


class HotkeyValidationError(ValueError):
    pass


def parse_global_hotkey(value: str) -> tuple[str, tuple[int, int] | None]:
    text = value.strip()
    if not text:
        return "", None
    parts = [part.strip() for part in text.split("+") if part.strip()]
    if len(parts) < 2:
        raise HotkeyValidationError("Use a modified shortcut, for example Ctrl+Alt+H.")
    modifier_values = {
        "ctrl": ("Ctrl", wx.MOD_CONTROL),
        "control": ("Ctrl", wx.MOD_CONTROL),
        "alt": ("Alt", wx.MOD_ALT),
        "shift": ("Shift", wx.MOD_SHIFT),
        "cmd": ("Cmd", wx.MOD_CMD),
        "command": ("Cmd", wx.MOD_CMD),
    }
    labels: list[str] = []
    modifiers = 0
    for part in parts[:-1]:
        modifier = modifier_values.get(part.casefold())
        if modifier is None:
            raise HotkeyValidationError(f"Unknown hotkey modifier: {part}.")
        if modifier[1] & modifiers:
            raise HotkeyValidationError(f"Hotkey modifier entered more than once: {part}.")
        labels.append(modifier[0])
        modifiers |= modifier[1]
    key_name = parts[-1].upper()
    if len(key_name) == 1 and key_name.isalnum():
        keycode = ord(key_name)
    elif key_name.startswith("F") and key_name[1:].isdigit() and 1 <= int(key_name[1:]) <= 12:
        keycode = getattr(wx, f"WXK_{key_name}")
    else:
        raise HotkeyValidationError("Use a letter, digit, or F1 through F12 as the hotkey key.")
    return "+".join([*labels, key_name]), (modifiers, keycode)


class CustomHotkeyDialog(wx.Dialog):
    """Build a shortcut using ordinary lists rather than capture or text entry."""

    def __init__(self, parent: wx.Window, initial_hotkey: str = "") -> None:
        super().__init__(parent, title="Set custom global shortcut", size=(560, 540))
        self.included_modifiers = self._initial_modifiers(initial_hotkey)
        initial_key = self._initial_key(initial_hotkey)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Choose at least one modifier and one key. In the modifiers list, "
                    "press Enter or Space to include or remove the selected modifier."
                ),
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Modifiers:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.modifier_list = wx.ListBox(self)
        self.modifier_list.SetName("Shortcut modifiers, included or not included")
        sizer.Add(self.modifier_list, 1, wx.ALL | wx.EXPAND, 10)
        self.toggle_modifier_button = wx.Button(self, label="&Toggle selected modifier")
        sizer.Add(self.toggle_modifier_button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        sizer.Add(wx.StaticText(self, label="Shortcut &key:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.key_list = wx.ListBox(self, choices=list(CUSTOM_KEYS), style=wx.LB_SINGLE)
        self.key_list.SetName("Shortcut key")
        self.key_list.SetSelection(self.key_list.FindString(initial_key))
        sizer.Add(self.key_list, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label="Resulting &shortcut:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.preview = wx.TextCtrl(self, style=wx.TE_READONLY)
        self.preview.SetName("Resulting global shortcut")
        sizer.Add(self.preview, 0, wx.ALL | wx.EXPAND, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        buttons = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        self.CentreOnParent()
        self.toggle_modifier_button.Bind(wx.EVT_BUTTON, self._toggle_modifier)
        self.modifier_list.Bind(wx.EVT_CHAR_HOOK, self._on_modifier_key)
        self.key_list.Bind(wx.EVT_LISTBOX, self._on_key_change)
        type_to_find(self.key_list)
        self.Bind(wx.EVT_BUTTON, self._validate, id=wx.ID_OK)
        self._refresh_modifiers()
        self._update_preview()
        self.modifier_list.SetFocus()

    def _initial_modifiers(self, hotkey: str) -> set[str]:
        parts = hotkey.split("+")[:-1] if hotkey else ["Ctrl", "Alt"]
        return {modifier for modifier in CUSTOM_MODIFIERS if modifier in parts}

    def _initial_key(self, hotkey: str) -> str:
        key = hotkey.rsplit("+", 1)[-1] if hotkey else "H"
        return key if key in CUSTOM_KEYS else "H"

    def _refresh_modifiers(self, selected: int = 0) -> None:
        self.modifier_list.Set(
            [
                f"{modifier}: {'included' if modifier in self.included_modifiers else 'not included'}"
                for modifier in CUSTOM_MODIFIERS
            ]
        )
        self.modifier_list.SetSelection(selected)

    def _toggle_modifier(self, _event: wx.CommandEvent | None) -> None:
        index = self.modifier_list.GetSelection()
        if index == wx.NOT_FOUND:
            return
        modifier = CUSTOM_MODIFIERS[index]
        if modifier in self.included_modifiers:
            self.included_modifiers.remove(modifier)
        else:
            self.included_modifiers.add(modifier)
        self._refresh_modifiers(index)
        self._update_preview()
        self.modifier_list.SetFocus()

    def _on_modifier_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._toggle_modifier(None)
            return
        event.Skip()

    def _on_key_change(self, event: wx.CommandEvent) -> None:
        self._update_preview()
        event.Skip()

    def _update_preview(self) -> None:
        self.preview.SetValue(self.hotkey() or "Select at least one modifier")

    def _validate(self, _event: wx.CommandEvent) -> None:
        if not self.hotkey():
            show_status(self.status, "Include at least one modifier before saving the shortcut.")
            self.modifier_list.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def hotkey(self) -> str:
        modifiers = [
            modifier for modifier in CUSTOM_MODIFIERS if modifier in self.included_modifiers
        ]
        key = self.key_list.GetStringSelection()
        return "+".join([*modifiers, key]) if modifiers and key else ""


class SettingsDialog(wx.Dialog):
    def __init__(
        self,
        parent: wx.Window,
        domains: list[str],
        hidden_domains: set[str],
        global_hotkey: str = "",
        update_frequency: str = "Startup",
        startup_summary: Collection[str] = (),
        battery_level: int = DEFAULT_BATTERY_LEVEL,
    ) -> None:
        super().__init__(parent, title="Settings", size=(620, 780))
        self.domains = domains
        self._hidden_domains = set(hidden_domains)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Entity-type views. Each row says whether it is shown or hidden. "
                    "Select a row and press Enter, Space, or the Toggle button to change it."
                ),
            ),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Entity type views:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.domain_list = wx.ListBox(self)
        self.domain_list.SetName("Entity type views, shown or hidden")
        sizer.Add(self.domain_list, 1, wx.ALL | wx.EXPAND, 10)
        self.toggle_button = wx.Button(self, label="&Toggle shown or hidden")
        sizer.Add(self.toggle_button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Global shortcut to show and focus accessible-ha. "
                    "Choose a preset, select Disabled, or use Set custom shortcut."
                ),
            ),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP | wx.EXPAND,
            10,
        )
        sizer.Add(wx.StaticText(self, label="&Global shortcut:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        choices = [HOTKEY_DISABLED_LABEL, *HOTKEY_PRESETS]
        if global_hotkey and global_hotkey not in HOTKEY_PRESETS:
            choices.append(global_hotkey)
        self.hotkey_list = wx.ListBox(self, choices=choices, style=wx.LB_SINGLE)
        self.hotkey_list.SetName("Global shortcut")
        selected = global_hotkey if global_hotkey else HOTKEY_DISABLED_LABEL
        self.hotkey_list.SetSelection(self.hotkey_list.FindString(selected))
        sizer.Add(self.hotkey_list, 0, wx.ALL | wx.EXPAND, 10)
        self.custom_hotkey_button = wx.Button(self, label="Set &custom shortcut...")
        sizer.Add(self.custom_hotkey_button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        sizer.Add(
            wx.StaticText(self, label="Automatically check GitHub for app &updates:"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )
        self.update_frequency_choice = wx.Choice(self, choices=list(UPDATE_CHECK_FREQUENCIES))
        self.update_frequency_choice.SetName("Automatic update check frequency")
        selection = self.update_frequency_choice.FindString(update_frequency)
        self.update_frequency_choice.SetSelection(selection if selection != wx.NOT_FOUND else 0)
        sizer.Add(self.update_frequency_choice, 0, wx.ALL | wx.EXPAND, 10)
        self.summary_boxes: dict[str, wx.CheckBox] = {}
        for option, label in STARTUP_SUMMARY_OPTIONS:
            box = wx.CheckBox(self, label=label)
            box.SetValue(option in startup_summary)
            sizer.Add(box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
            self.summary_boxes[option] = box
        batteries = wx.BoxSizer(wx.HORIZONTAL)
        batteries.Add(wx.StaticText(self, label="List &batteries at or below:"), 0, wx.ALIGN_CENTRE_VERTICAL | wx.RIGHT, 8)
        self.battery_choice = wx.Choice(self, choices=[f"{level}%" for level in BATTERY_LEVELS])
        self.battery_choice.SetName("List batteries at or below")
        self.battery_choice.SetSelection(BATTERY_LEVELS.index(
            battery_level if battery_level in BATTERY_LEVELS else DEFAULT_BATTERY_LEVEL))
        batteries.Add(self.battery_choice, 0)
        sizer.Add(batteries, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        buttons = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        self.CentreOnParent()
        self.toggle_button.Bind(wx.EVT_BUTTON, self._toggle_selected)
        self.domain_list.Bind(wx.EVT_CHAR_HOOK, self._on_domain_key)
        self.domain_typeahead = type_to_find(self.domain_list)
        self.custom_hotkey_button.Bind(wx.EVT_BUTTON, self._set_custom_hotkey)
        self._refresh_domain_list()
        self.domain_list.SetFocus()

    def _refresh_domain_list(self, selected: int | None = None) -> None:
        labels = [
            f"{domain_view_label(domain)}: {'hidden' if domain in self._hidden_domains else 'shown'}"
            for domain in self.domains
        ]
        self.domain_list.Set(labels)
        if labels:
            index = selected if selected is not None else 0
            self.domain_list.SetSelection(min(index, len(labels) - 1))

    def _toggle_selected(self, _event: wx.CommandEvent | None) -> None:
        index = self.domain_list.GetSelection()
        if index == wx.NOT_FOUND:
            return
        domain = self.domains[index]
        label = domain_view_label(domain)
        if domain in self._hidden_domains:
            self._hidden_domains.discard(domain)
            state = "shown"
        else:
            self._hidden_domains.add(domain)
            state = "hidden"
        self._refresh_domain_list(index)
        self.status.SetLabel(f"{label} is now {state}.")
        self.domain_list.SetFocus()

    def _on_domain_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() == wx.WXK_SPACE and self.domain_typeahead.in_progress():
            event.Skip()  # part of a name such as "binary sensors"
            return
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._toggle_selected(None)
            return
        event.Skip()

    def hidden_domains(self) -> set[str]:
        return set(self._hidden_domains)

    def _set_custom_hotkey(self, _event: wx.CommandEvent) -> None:
        current = self.hotkey()
        dialog = CustomHotkeyDialog(self, current)
        if dialog.ShowModal() == wx.ID_OK:
            self._select_hotkey(dialog.hotkey())
        dialog.Destroy()
        self.hotkey_list.SetFocus()

    def _select_hotkey(self, hotkey: str) -> None:
        index = self.hotkey_list.FindString(hotkey)
        if index == wx.NOT_FOUND:
            self.hotkey_list.Append(hotkey)
            index = self.hotkey_list.GetCount() - 1
        self.hotkey_list.SetSelection(index)

    def hotkey(self) -> str:
        selected = self.hotkey_list.GetStringSelection()
        return "" if selected == HOTKEY_DISABLED_LABEL else selected

    def update_frequency(self) -> str:
        return self.update_frequency_choice.GetStringSelection() or "Startup"

    def startup_summary(self) -> set[str]:
        return {option for option, box in self.summary_boxes.items() if box.GetValue()}

    def battery_level(self) -> int:
        return BATTERY_LEVELS[self.battery_choice.GetSelection()]
