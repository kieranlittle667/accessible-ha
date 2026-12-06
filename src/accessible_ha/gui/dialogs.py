"""Dialogs built from ordinary native controls for screen-reader use."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import platform

import wx

from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.models import ActivityEntry, AdjustableControl, Entity


def digits_for_step(step: float, maximum: int = 6) -> int:
    """Decimal places needed to show every value reachable with this step.

    A fixed one-digit display silently rounds a 0.01 step number entity (for
    example a calibration offset) to 0.1 before it is sent to Home Assistant.
    """
    try:
        exponent = Decimal(str(step)).normalize().as_tuple().exponent
    except (InvalidOperation, ValueError):
        return 1
    if not isinstance(exponent, int):
        return 1
    return max(0, min(maximum, -exponent))


class AccessibleDialog(wx.Dialog):
    """A modal dialog with reliable native OK, Cancel, and Escape behaviour."""

    def finish_layout(self, sizer: wx.Sizer, initial_focus: wx.Window) -> None:
        buttons = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetAffirmativeId(wx.ID_OK)
        self.SetEscapeId(wx.ID_CANCEL)
        self.CentreOnParent()
        self.Bind(wx.EVT_CLOSE, self._cancel)
        cancel_button = self.FindWindow(wx.ID_CANCEL)
        if cancel_button:
            cancel_button.Bind(wx.EVT_BUTTON, self._cancel)
        initial_focus.SetFocus()

    def _cancel(self, _event: wx.Event) -> None:
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)
        else:
            self.Destroy()


class EntityActionDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, entity: Entity) -> None:
        super().__init__(parent, title=f"Actions for {entity.name}", size=(540, 440))
        self.entity = entity
        self.control_spec: AdjustableControl | None = None
        self.value_control: wx.SpinCtrlDouble | wx.Choice | None = None
        sizer = wx.BoxSizer(wx.VERTICAL)

        details = wx.StaticText(
            self,
            label=f"{entity.spoken_label()}. Area: {entity.area}. Entity ID: {entity.entity_id}.",
        )
        sizer.Add(details, 0, wx.ALL | wx.EXPAND, 10)

        actions_label = wx.StaticText(self, label="Available actions:")
        sizer.Add(actions_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.actions = wx.ListBox(self, choices=entity.available_actions(), style=wx.LB_SINGLE)
        self.actions.SetSelection(0)
        sizer.Add(self.actions, 1, wx.ALL | wx.EXPAND, 10)

        self.value_sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.value_sizer, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        self.actions.Bind(wx.EVT_LISTBOX, self._on_action_change)
        self.actions.Bind(wx.EVT_LISTBOX_DCLICK, self._activate_selected)
        self.actions.Bind(wx.EVT_CHAR_HOOK, self._on_action_key)
        self.finish_layout(sizer, self.actions)
        self._render_value_control()

    def _on_action_change(self, event: wx.CommandEvent) -> None:
        self._render_value_control()
        event.Skip()

    def _render_value_control(self) -> None:
        self.value_sizer.Clear(delete_windows=True)
        self.value_control = None
        self.control_spec = self.entity.control_for_action(self.selected_action())
        if self.control_spec is not None:
            label = self.control_spec.label
            if self.control_spec.unit:
                label = f"{label} ({self.control_spec.unit})"
            self.value_sizer.Add(
                wx.StaticText(self, label=f"&{label}:"),
                0,
                wx.BOTTOM,
                4,
            )
            if self.control_spec.kind == "choice":
                control = wx.Choice(self, choices=list(self.control_spec.choices))
                selection = control.FindString(str(self.control_spec.value))
                control.SetSelection(selection if selection != wx.NOT_FOUND else 0)
                self.value_control = control
            else:
                minimum = self.control_spec.minimum if self.control_spec.minimum is not None else 0
                maximum = self.control_spec.maximum if self.control_spec.maximum is not None else 100
                control = wx.SpinCtrlDouble(
                    self,
                    min=minimum,
                    max=maximum,
                    initial=float(self.control_spec.value),
                    inc=self.control_spec.step,
                )
                control.SetDigits(digits_for_step(self.control_spec.step))
                self.value_control = control
            self.value_control.SetName(label)
            self.value_control.MoveAfterInTabOrder(self.actions)
            self.value_sizer.Add(self.value_control, 0, wx.EXPAND)
        self.Layout()

    def _activate_selected(self, _event: wx.Event) -> None:
        if self.control_spec is not None and self.value_control is not None:
            self.value_control.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def _on_action_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._activate_selected(event)
            return
        event.Skip()

    def selected_action(self) -> str:
        return self.actions.GetStringSelection()

    def selected_value(self) -> float | str | None:
        if self.control_spec is None or self.value_control is None:
            return None
        if isinstance(self.value_control, wx.Choice):
            return self.value_control.GetStringSelection()
        return self.value_control.GetValue()


class SecondaryControlDialog(AccessibleDialog):
    def __init__(self, parent: wx.Window, entity: Entity, control: AdjustableControl) -> None:
        super().__init__(parent, title=f"{control.action} for {entity.name}", size=(470, 250))
        self.control = control
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(
            wx.StaticText(self, label=f"{entity.spoken_label()}. {control.action}."),
            0,
            wx.ALL | wx.EXPAND,
            10,
        )
        label = control.label
        if control.unit:
            label = f"{label} ({control.unit})"
        sizer.Add(wx.StaticText(self, label=f"&{label}:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        if control.kind in {"text", "code"}:
            style = wx.TE_PASSWORD if control.kind == "code" else 0
            self.value_control: wx.SpinCtrlDouble | wx.Choice | wx.TextCtrl = wx.TextCtrl(
                self, value=str(control.value), style=style
            )
        elif control.kind == "choice":
            self.value_control = wx.Choice(
                self, choices=list(control.choices)
            )
            selection = self.value_control.FindString(str(control.value))
            self.value_control.SetSelection(selection if selection != wx.NOT_FOUND else 0)
        else:
            minimum = control.minimum if control.minimum is not None else 0
            maximum = control.maximum if control.maximum is not None else 100
            self.value_control = wx.SpinCtrlDouble(
                self,
                min=minimum,
                max=maximum,
                initial=float(control.value),
                inc=control.step,
            )
            self.value_control.SetDigits(digits_for_step(control.step))
        self.value_control.SetName(label)
        sizer.Add(self.value_control, 0, wx.ALL | wx.EXPAND, 10)
        self.finish_layout(sizer, self.value_control)

    def selected_value(self) -> float | str:
        if isinstance(self.value_control, wx.Choice):
            return self.value_control.GetStringSelection()
        return self.value_control.GetValue()


class EntityDetailsDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, item: Entity | ActivityEntry) -> None:
        super().__init__(parent, title=f"Details for {item.name}", size=(650, 500))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Details:"), 0, wx.ALL, 10)
        self.details = wx.TextCtrl(
            self,
            value=item.details_text(),
            style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        self.details.SetName(f"Details for {item.name}")
        sizer.Add(self.details, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        sizer.Add(close_button, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.details.SetFocus()


class ConnectionDialog(AccessibleDialog):
    def __init__(
        self, parent: wx.Window, initial_address: str = "https://homeassistant.local:8123",
        initial_ca_file: str = "",
    ) -> None:
        super().__init__(parent, title="Connect to Home Assistant", size=(600, 450))
        self._accepted_settings: ConnectionSettings | None = None
        sizer = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(
            self,
            label=(
                "Enter the address of your Home Assistant instance. "
                "For this development build, paste an API token from your Home Assistant "
                f"profile. After a successful connection, it is saved securely in "
                f"{credential_store_label()}."
            ),
        )
        sizer.Add(intro, 0, wx.ALL | wx.EXPAND, 10)

        sizer.Add(wx.StaticText(self, label="Home Assistant address:"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.address = wx.TextCtrl(self, value=initial_address)
        sizer.Add(self.address, 0, wx.ALL | wx.EXPAND, 10)

        sizer.Add(
            wx.StaticText(self, label="Home Assistant API &token:"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )
        self.token = wx.TextCtrl(self, style=wx.TE_PASSWORD)
        self.token.SetName("Home Assistant API token")
        sizer.Add(self.token, 0, wx.ALL | wx.EXPAND, 10)

        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Leave token blank to use a token previously saved securely for "
                    "this address."
                ),
            ),
            0,
            wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND,
            10,
        )

        sizer.Add(
            wx.StaticText(self, label="Private &certificate file (optional, .pem or .crt):"),
            0, wx.LEFT | wx.RIGHT | wx.TOP, 10,
        )
        self.ca_file = wx.TextCtrl(self, value=initial_ca_file)
        self.ca_file.SetName("Private certificate file")
        sizer.Add(self.ca_file, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(
            wx.StaticText(
                self,
                label=(
                    "Only for an HTTPS server whose certificate was issued by your own "
                    "certificate authority. Certificates are still fully verified."
                ),
            ),
            0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10,
        )

        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)

        self.finish_layout(sizer, self.address)
        self.Bind(wx.EVT_BUTTON, self._validate, id=wx.ID_OK)

    def _validate(self, _event: wx.CommandEvent) -> None:
        try:
            self._accepted_settings = ConnectionSettings.create(
                self.address.GetValue().strip(), ca_file=self.ca_file.GetValue()
            )
        except ConnectionValidationError as error:
            if self.address.GetValue().strip().lower().startswith("http://"):
                try:
                    local_http = ConnectionSettings.create(
                        self.address.GetValue().strip(),
                        allow_insecure_local=True,
                        ca_file=self.ca_file.GetValue(),
                    )
                except ConnectionValidationError:
                    self.status.SetLabel(str(error))
                    return
                warning = wx.MessageDialog(
                    self,
                    (
                        "This local address does not use HTTPS. Your Home Assistant "
                        "token and commands will travel unencrypted on your local "
                        "network. Continue only if HTTPS is not available."
                    ),
                    "Allow local connection without HTTPS?",
                    wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                )
                if warning.ShowModal() == wx.ID_YES:
                    self._accepted_settings = local_http
                    warning.Destroy()
                    self.EndModal(wx.ID_OK)
                    return
                warning.Destroy()
                self.status.SetLabel("Connection cancelled. Use an HTTPS address when possible.")
                return
            self.status.SetLabel(str(error))
            return
        self.EndModal(wx.ID_OK)

    def settings(self) -> ConnectionSettings:
        return self._accepted_settings or ConnectionSettings.create(
            self.address.GetValue().strip(), ca_file=self.ca_file.GetValue()
        )

    def access_token(self) -> str:
        return self.token.GetValue().strip()


def credential_store_label() -> str:
    system = platform.system()
    if system == "Windows":
        return "Windows Credential Manager"
    if system == "Darwin":
        return "macOS Keychain"
    return "your operating system credential store"
