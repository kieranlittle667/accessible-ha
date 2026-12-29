"""Dialogs built from ordinary native controls for screen-reader use."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import platform

import wx

from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.models import ActivityEntry, AdjustableControl, Entity


def show_status(status: wx.StaticText, message: str) -> None:
    """Show a dialog's status line and say it.

    Screen readers don't read a label that changes away from the focus, so an
    error shown only in the status line would go unheard.
    """
    status.SetLabel(message)
    if not message:
        return
    window = status.GetParent()
    while window is not None:
        announce = getattr(window, "announce_after_focus", None)
        if callable(announce):
            announce(message)
            return
        window = window.GetParent()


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


def name_spin_field(spin: wx.SpinCtrlDouble, name: str) -> None:
    """Name a spin control, and on Windows the text field inside it that takes the focus.

    Windows names a field after the label before it, but only looks inside the
    spin control, so without a label in there screen readers find no name.
    """
    spin.SetName(name)
    if wx.Platform == "__WXMSW__":
        label = wx.StaticText(spin, label=name)
        label.Hide()
        label.Raise()  # puts it before the field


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
        if not control.reported:
            label = f"{label}, current value not reported"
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
        if isinstance(self.value_control, wx.SpinCtrlDouble):
            name_spin_field(self.value_control, label)
        else:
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


class HistoryDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, entity: Entity, lines: list[str]) -> None:
        super().__init__(parent, title=f"History for {entity.name}", size=(560, 520))
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Last 24 hours, newest first:"), 0, wx.ALL, 10)
        self.changes = wx.ListBox(
            self, choices=lines or ["No changes recorded in the last 24 hours."], style=wx.LB_SINGLE
        )
        self.changes.SetName(f"History for {entity.name}")
        self.changes.SetSelection(0)
        sizer.Add(self.changes, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        close_button = wx.Button(self, wx.ID_CLOSE, "&Close")
        sizer.Add(close_button, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()
        close_button.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.Bind(wx.EVT_CLOSE, lambda _event: self.EndModal(wx.ID_CLOSE))
        self.changes.SetFocus()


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
                "Enter the address of your Home Assistant instance, then choose Sign in "
                "with browser (recommended), or paste a long-lived access token from your "
                "Home Assistant profile (Security tab, at the bottom). Either way the "
                "credential is saved securely in "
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
        self.browser_button = wx.Button(self, label="Sign in with &browser")
        sizer.Add(self.browser_button, 0, wx.LEFT | wx.RIGHT, 10)

        self.status = wx.StaticText(self, label="")
        sizer.Add(self.status, 0, wx.ALL | wx.EXPAND, 10)

        self.use_browser = False
        self.finish_layout(sizer, self.address)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self.browser_button.Bind(wx.EVT_BUTTON, self._on_browser)

    def _on_ok(self, event: wx.CommandEvent) -> None:
        self.use_browser = False
        self._validate(event)

    def _on_browser(self, event: wx.CommandEvent) -> None:
        self.use_browser = True
        self._validate(event)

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
                except ConnectionValidationError as problem:
                    show_status(self.status, str(problem))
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
                show_status(self.status, "Connection cancelled. Use an HTTPS address when possible.")
                return
            show_status(self.status, str(error))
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
    if system == "Linux":
        return "your desktop keyring (Secret Service)"
    return "your operating system credential store"
