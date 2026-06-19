# Accessible Home Assistant

Accessible Home Assistant is a native desktop app for controlling and managing
Home Assistant with a screen reader. It is built with Python and wxPython for
Windows and macOS, with native keyboard-friendly controls instead of a browser
dashboard.

This project is being co-authored with AI, guided by hands-on screen-reader
testing and feedback from its user.

## What It Does

- Starts on a newest-first activity feed, with ordinary list navigation.
- Shows favourites, areas, all entities, and an alphabetical view for every
  entity type in your Home Assistant instance.
- Lets you operate entities from the keyboard: `Enter` or `Space` uses the
  main action, `Shift+Enter` opens an adjustable control such as volume or
  brightness, and the item context menu opens all available actions. On macOS,
  use right-click, Control-click, VoiceOver `VO+Shift+M`, or `Option+M`; on
  Windows, `Shift+F10` and the Applications key are also supported.
- Supports useful controls including lights, locks, climate controls, media
  players, fans, covers, buttons, selects, number inputs, updates, scripts,
  automations and scenes.
- Provides an Administration Centre for dashboards, automations and scripts,
  plus system information and logs.
- Provides Developer Tools with an action picker, target picker, action
  fields, a filterable states view, and event firing.
- Announces completed actions without interrupting you with a message dialog.
- Remembers the Home Assistant address and stores the token in Windows
  Credential Manager or macOS Keychain, not in this repository.

## Not Yet Complete

- Integrations and add-ons are not manageable from the Administration Centre
  yet. Their setup and update flows need dedicated screens and differ between
  Home Assistant installations.
- Dashboard, automation and script editing currently exposes their
  configuration text rather than a guided form editor.
- Login currently uses a Home Assistant long-lived access token; browser-based
  login is planned for a distributed release.
- Windows with NVDA is the main testing path so far; VoiceOver testing on macOS
  is still to be completed.

## Run From Source

Install Python 3.12 or later. From the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m accessible_ha
```

On macOS, activate the environment with:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m accessible_ha
```

If `python3.12` is not installed, install it with Homebrew first:

```bash
brew install python@3.12
```

Run the tests with:

```bash
python -m pytest -q
```

When running from source on macOS, the app switcher may show `Python` because
the foreground application is the Python interpreter. Build the local `.app`
bundle to test the real macOS app identity:

```bash
python scripts/build-macos-app.py
open "dist/macos/Accessible Home Assistant.app"
```

The packaged app should appear in the Dock, app switcher, menu bar, and system
dialogs as `Accessible Home Assistant`.

The packaged macOS app declares Local Network access because it connects to a
Home Assistant instance on your LAN. If ping works but the app reports a
connection error such as `No route to host`, check System Settings > Privacy &
Security > Local Network and make sure `Accessible Home Assistant` is enabled.

On Windows, build the local PyInstaller folder from an activated environment:

```powershell
python scripts/build-windows-app.py
```

The Windows build includes the Tolk and NVDA Controller Client DLLs from
`resources/`.

The macOS build signs with `Accessible HA Local Code Signing` by default, so
macOS continues to recognise local rebuilds as the same app. To use a different
identity, set `MACOS_CODESIGN_IDENTITY` before running
`scripts/build-macos-app.py`; notarization and DMG packaging are a separate
release step. Set it explicitly to `-` only when an ad-hoc-signed build is
intentional.

For a free local signing identity, create a self-signed certificate in Keychain
Access:

1. Open Keychain Access and choose Certificate Assistant > Create a Certificate.
2. Set the name to `Accessible HA Local Code Signing`.
3. Set Identity Type to Self Signed Root and Certificate Type to Code Signing.
4. Create it in the login keychain, then set the certificate to Always Trust for
   Code Signing.

Then build with (this is also the default):

```bash
MACOS_CODESIGN_IDENTITY="Accessible HA Local Code Signing" python scripts/build-macos-app.py
```

This does not require an Apple Developer account. It is intended for stable
local testing on your Mac, not notarized public distribution.

### Signing macOS release builds in GitHub Actions

The macOS release workflow signs builds with the same identity when these
repository Actions secrets are configured:

- `MACOS_SIGNING_CERTIFICATE_P12_BASE64`: the Base64-encoded `.p12` export of
  the `Accessible HA Local Code Signing` identity, including its private key.
- `MACOS_SIGNING_CERTIFICATE_PASSWORD`: the password chosen when exporting that
  `.p12` file.

Export the identity from Keychain Access as a `.p12`, encode it without line
wraps, then add the result as the first secret:

```bash
base64 < "Accessible HA Local Code Signing.p12" | tr -d '\n'
```

The workflow imports the identity into an ephemeral runner keychain, signs the
app as `Accessible HA Local Code Signing`, and discards the keychain with the
runner. Keep the `.p12` and its password private; anyone with both can sign a
bundle as this app.

GitHub Actions runs the test suite on macOS and Windows for pull requests.
Tagged releases and manual runs build both platform artifacts.

## Connecting Securely

Create a long-lived access token from your Home Assistant profile and enter it
in the connection dialog. After the connection succeeds, the token is stored
by the operating system credential store. It is not written to a settings JSON
file or the repository.

HTTPS connections are preferred. The app only permits unencrypted HTTP for a
local address after displaying a warning.

## Keyboard Shortcuts

- `Ctrl+Shift+C`: connect to Home Assistant.
- `Ctrl+Shift+A`: open the Administration Centre.
- `Ctrl+Shift+D`: open Developer Tools.
- `Ctrl+,`: open Settings.
- `Cmd+R` on macOS or `F5` on Windows: refresh.
- `Ctrl+1` to `Ctrl+9`: move to a saved view position.

## Influences And Components

The native interaction approach is inspired by
[FastSM](https://github.com/masonasons/FastSM),
[FastGH](https://github.com/masonasons/FastGH), and
[Sensor Readout](https://github.com/OnjLouis/accessible-sensor-readout).

Windows speech output includes Tolk and the NVDA Controller Client. macOS
speech output uses Prism and prefers VoiceOver when it is available. Tolk and
NVDA Controller Client notices are recorded in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
