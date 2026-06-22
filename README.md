# Accessible Home Assistant

**Accessible Home Assistant** is a native desktop client for
[Home Assistant](https://www.home-assistant.io/) built around screen-reader
and keyboard use from the start. It is for people who would rather work with
ordinary native lists, menus, buttons and dialogs than navigate a web
dashboard.

It is an independent project and is not affiliated with or endorsed by Home
Assistant. It is currently an early, actively developed app: useful for daily
experimentation, but not yet a replacement for every part of the Home
Assistant web interface.

## What it does today

- Connects to a Home Assistant instance and starts with a newest-first
  Logbook/activity view.
- Organises entities into favourites, areas, all entities, and alphabetical
  domain views.
- Lets you run the primary action with `Enter` or `Space`; use `Shift+Enter`
  for an adjustable control (for example brightness or volume), or open the
  context menu for every available action.
- Supports common entity types including lights, locks, climate controls,
  media players, fans, covers, buttons, selects, number inputs, updates,
  scripts, automations and scenes.
- Refreshes the active live view in the background, so data can stay current
  without locking up the interface.
- Includes an Administration Centre for dashboards, automations and scripts;
  a Developer Tools window for actions, targets, fields, states and events;
  and accessible notifications for completed actions.
- Keeps the Home Assistant address in its settings and saves the access token
  in Windows Credential Manager or macOS Keychain -- not in this repository or a
  plain-text settings file.

## What is still rough or missing

This is the important bit, not small print:

- Sign-in currently requires a Home Assistant **long-lived access token**.
  Browser-based OAuth sign-in is planned, but is not ready yet.
- The Administration Centre does not yet manage integrations or add-ons.
- Dashboard, automation and script editing is configuration-text based; it is
  not yet a friendly form editor.
- Windows with NVDA is the best-tested combination. macOS support is present,
  but VoiceOver testing needs more real-world coverage.
- Home Assistant setups vary enormously. Some entities or custom integration
  features may not expose a useful action in the app yet.
- The background refresh work is deliberately conservative: it updates the
  view you are looking at and avoids doing network work on the UI thread. It
  still needs broader testing against real, busy Home Assistant instances.

If you find a problem, please include the OS, screen reader, Home Assistant
version, entity/integration involved, and the exact steps that led to it. That
kind of report is gold.

## Direction of travel

The aim is a calm, capable desktop companion for Home Assistant -- one that
makes everyday control, inspection and administration genuinely pleasant with
a screen reader. Planned areas include:

- browser-based sign-in and a smoother first-run connection flow;
- more complete Administration Centre coverage, particularly integrations and
  add-ons;
- guided editors for common dashboards, automations and scripts;
- wider testing with NVDA, JAWS, Narrator and VoiceOver; and
- polished, repeatable signed release builds for Windows and macOS.

These are intentions, not delivery promises. The project will follow the
needs uncovered through actual accessible use.

## Getting started

You need a Home Assistant instance and a long-lived access token from your
Home Assistant user profile. Use an HTTPS address where possible. The app only
allows unencrypted HTTP for a local address after a clear warning, because an
HTTP connection exposes both commands and the token on the local network.

On first connection, enter the instance address and token in the connection
dialog. Later connections can reuse the token stored in your operating
system's credential store.

### Keyboard basics

| Action | Shortcut |
| --- | --- |
| Connect to Home Assistant | `Ctrl+Shift+C` |
| Administration Centre | `Ctrl+Shift+A` |
| Developer Tools | `Ctrl+Shift+D` |
| Settings | `Ctrl+,` |
| Refresh | `F5` on Windows; `Cmd+R` on macOS |
| Go to a saved view position | `Ctrl+1` through `Ctrl+9` |
| Entity actions | `Enter`/`Space`; `Shift+Enter` for an adjustable control |
| Context menu | `Shift+F10` or Applications key on Windows; right-click, Control-click, `VO+Shift+M`, or `Option+M` on macOS |

## Run from source

Python 3.12 or newer is required.

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m accessible_ha
```

### macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m accessible_ha
```

If `python3.12` is unavailable, install it first with `brew install
python@3.12`.

## Test and build

Run the automated tests from an activated development environment:

```bash
python -m pytest -q
```

Build a local Windows app folder:

```powershell
python scripts/build-windows-app.py
```

The executable is created at
`dist/windows/Accessible Home Assistant/Accessible Home Assistant.exe`.

Build a local macOS app bundle:

```bash
python scripts/build-macos-app.py
open "dist/macos/Accessible Home Assistant.app"
```

The built bundle appears in the Dock, app switcher, menu bar and system
dialogs as **Accessible Home Assistant**. It requests Local Network access
because it connects to a Home Assistant instance on your LAN. If a local
connection fails despite ping working, check **System Settings > Privacy &
Security > Local Network**.

For signing, release artifacts and CI details, see
[docs/RELEASING.md](docs/RELEASING.md). For development and contribution
guidance, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Inspiration and authorship

The native interaction approach is inspired by
[FastSM](https://github.com/masonasons/FastSM),
[FastGH](https://github.com/masonasons/FastGH), and
[Accessible Sensor Readout](https://github.com/OnjLouis/accessible-sensor-readout).

Accessible Home Assistant is created by Kieran Little in close collaboration
with **Codex**, OpenAI's coding agent. Codex helps explore designs, write and
review code, tests and documentation; the project's direction, testing and
release decisions remain human-led. Screen-reader testing and feedback are a
core part of the work, not an afterthought.

Windows speech support includes Tolk and the NVDA Controller Client. macOS
speech support uses Prism and prefers VoiceOver when available. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled-component notices.
