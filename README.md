# accessible-ha

accessible-ha is a Windows and macOS app for using
[Home Assistant](https://www.home-assistant.io/) with a keyboard and screen
reader. You get normal lists, menus and dialogs for browsing your home and
controlling things, without having to work through a visual dashboard.

I'm building this with help from Codex. It's an independent project and isn't
affiliated with Home Assistant.

## Where things are at

This is still an early preview. Windows with NVDA has had the most testing.
macOS needs more hands-on testing with VoiceOver, particularly around updates
and permission prompts. It doesn't replace everything in the Home Assistant
web interface yet.

The repo is currently private. That also means the app can't check for updates
anonymously. Making a GitHub release doesn't change that. The
[release audit](docs/SECURITY_AUDIT_2026-09-30.md) lists what's left before a
public release.

## What you can do

- Browse recent activity in Logbook, favourites, areas, all entities, or a list
  for each entity type.
- Search by name, area, type or state. Type in the Views and Items lists to
  jump to a matching name. Repeating a letter cycles through matches.
- Control lights, switches, locks, climate devices, media players, fans,
  covers, buttons, selects, number inputs, updates, scripts, automations and scenes.
- Press Enter or Space for the main action, or Shift+Enter for an adjustable
  control such as brightness or volume. The actions menu has the other options.
- Hide and reorder views, save favourites, and set a global shortcut where the
  operating system supports it.
- Use the Administration Centre for dashboards, automations, scripts, system
  information and logs. Developer Tools can inspect states, fire events and
  call actions, including actions that return a response.

Also available once connected:

- **Ask Assist** (Ctrl+Shift+S on Windows, Cmd+Shift+S on macOS) sends a typed
  request to Home Assistant's Assist conversation agent and shows its reply.
- **View history** for an entity lists its recent state changes, and calendars
  have a **View upcoming events** action (next 14 days). History covers the last 24 hours.
- Climate, alarm panel, lock, fan and media player entities offer the extra
  controls they advertise (target temperature, HVAC and preset modes, arming
  with a code, open latch, oscillation, shuffle, repeat, sound mode and so on).
  Unlocking, opening a lock latch, and opening garage, gate or door covers ask
  for confirmation first.
- Entities Home Assistant marks as hidden or as diagnostic or configuration
  entities are left out of lists; a menu item shows them again.
- Administration also covers automation traces, running, enabling and deleting
  automations and scripts, creating new ones from JSON, persistent notifications,
  repair issues, and the warnings and full Home Assistant log.
- Developer Tools has a template tester, and area and device targets for actions.

Entity changes arrive live over a WebSocket while it stays connected, with a
slower 60-second background refresh as a safety net. If the live connection
drops, the app returns to refreshing every 10 seconds and says so in the status
bar. Polling pauses when the app is minimised. Logbook keeps up to 2,000
entries, and lists aren't rebuilt when nothing has changed.

There are a few gaps. Integration and add-on management aren't implemented. Dashboard, automation
and script editing uses JSON text rather than a guided editor; YAML dashboards
are read-only. Some custom entities will only show their state. See the
[API notes](docs/HOME_ASSISTANT_API.md) for more detail.

## Getting started

The packaged Windows app requires **64-bit Windows 10 or newer**. It bundles
Python 3.14.7, which doesn't support Windows 7 or 8.1. Installing an older
Python separately won't change that. See
[Python's Windows requirements](https://docs.python.org/3.14/using/windows.html#supported-windows-versions).

Builds are on the [releases page](https://github.com/kieranlittle667/accessible-ha/releases).
You'll need access to the repo while it's private. Choose the Windows x86_64,
Mac Apple Silicon (arm64), or Mac Intel (x86_64) ZIP for your computer.

Extract the whole ZIP. On Windows, run `accessible-ha.exe` from its folder.
On macOS, move `accessible-ha.app` to Applications, or `~/Applications` if you
don't have write access to `/Applications`, then open it there.

Choose **Application > Connect to Home Assistant**, enter your server's base
address, and choose **Sign in with browser**. Your browser opens Home Assistant's
own login page and returns to the app through a short-lived local address
(127.0.0.1) on this computer. The app keeps a refresh token, not your password,
and renews its access automatically.

Alternatively, paste a long-lived access token from your Home Assistant profile.
Either credential is saved in Windows Credential Manager or macOS Keychain.
Ordinary settings remember your address and preferences.

If your server uses a certificate from a private authority, choose its
certificate file in the same dialog; the app then trusts that file for this
address only.

Use HTTPS if you can. Local HTTP is available after a warning, but sends your
token and commands unencrypted across the network. A normal Home Assistant
user account is enough for everyday controls; administrative tools need the
corresponding permissions on the server.

Windows builds aren't Authenticode-signed. Mac builds use a local signing
certificate and aren't Apple-notarised. You may see operating-system trust
warnings. App update signatures are separate from those checks.

## Keyboard shortcuts

| Action | Windows | macOS |
| --- | --- | --- |
| Connect | Ctrl+Shift+C | Cmd+Shift+C |
| Refresh | F5 | Cmd+R |
| Find entities | Ctrl+F | Cmd+F |
| Settings | Ctrl+, | Cmd+, |
| Administration Centre | Ctrl+Shift+A | Cmd+Shift+A |
| Developer Tools | Ctrl+Shift+D | Cmd+Shift+D |
| Go to view 1–9 | Ctrl+1 through Ctrl+9 | Cmd+1 through Cmd+9 |
| Move a view | Alt+Up / Alt+Down | Navigation menu |
| First / last item | Home / End | Option+Up / Option+Down |
| Main action | Enter or Space | Enter or Space |
| First adjustable control | Shift+Enter | Shift+Enter |
| All actions | Shift+F10 or Applications key | VO+Shift+M, Option+M, Control-click or right-click |
| Jump to a name | Type in Views or Items | Type in Views or Items |

On the Mac, pressing R on its own should jump through matching names.
Only Cmd+R refreshes. If macOS reserves a shortcut, use the corresponding menu.

## Mac permission prompts

Local Network permission is needed to connect to Home Assistant on your LAN.
Allow it in **System Settings > Privacy & Security > Local Network**. A Keychain
password prompt is a separate permission for reading the saved token.

Repeated Local Network prompts aren't specific to Python. macOS uses the app's
code signature to remember it. The current local certificate doesn't provide
Apple's guarantee of a recognised identity across builds. Keeping one copy in
Applications helps avoid confusion between builds, but isn't a guaranteed fix.
See [Mac permissions](docs/MACOS_PERMISSIONS.md) for the free options and their
limits.

## Updates

Use **Help > Check for updates** or **Help > Version history**. Automatic check
frequency is in **Navigation > Settings**. Checks run in the background and
stay quiet if there's nothing new or the network is unavailable.

From **0.2.3**, installing an update requires a signed manifest and matching
package size and hash. The app refuses unsigned, altered, expired, older, or
incompatible packages. The public verification key is built into the app; the
private signing key stays with the maintainer.

If you're using an older version, install 0.2.3 or a newer reviewed build
manually from a trusted source. The old updater can't securely add this
protection to itself. Automatic installs only work in packaged builds, and the
private repo still prevents anonymous update checks.

Updates retain the previous app for recovery. On the Mac, don't update from a
disk image or an App Translocation location. The
[release guide](docs/RELEASING.md) and [Mac updater notes](docs/MACOS_UPDATER.md)
cover signing, installation and recovery.

## Running from source

Use a standard CPython installation. Python 3.12 or newer is supported for
source development; release builds and CI use **3.14.7**, pinned in
`.python-version`.

On Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

On macOS:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

For sample data without restoring a saved connection or automatically checking
for updates, run `python -m accessible_ha --demo`. Explicit connection and
update commands still work in demo mode.

The release constraints use **wxPython 4.3.2 with wxWidgets 3.3.4**.
wxPython 4.3 uses the newer wxWidgets 3.3 series, so we get its fixes without
building a separate copy of wxWidgets. [wxPython release notes](https://wxpython.org/news/)
explain the change. The toolkit upgrade still needs real VoiceOver testing.

## Tests and builds

```bash
python -m pytest -q
python -m pip check
```

Build on the target operating system:

```powershell
python scripts/build-windows-app.py
```

```bash
python scripts/build-macos-app.py
```

The output is `dist/windows/accessible-ha/accessible-ha.exe` or
`dist/macos/accessible-ha.app`. Local Mac builds need the configured signing
identity; see [Building and releasing](docs/RELEASING.md).

## Reporting problems

Include your operating system, screen reader and Home Assistant versions, what
you were trying to do, and what happened. For an entity problem, include its
type or integration and whether it also happens in Home Assistant's web UI.

Please remove tokens, private addresses and household details before sharing
logs or screenshots. Update logs are in `Logs/Update.log` on Windows or
`~/Library/Logs/accessible-ha/Update.log` on macOS.

For a security problem, follow [SECURITY.md](SECURITY.md) instead of opening a
public issue. [PRIVACY.md](PRIVACY.md) explains what the app stores and where it
connects. There are no analytics or telemetry.

## Credits

The native interface takes inspiration from
[FastSM](https://github.com/masonasons/FastSM),
[FastGH](https://github.com/masonasons/FastGH),
[Accessible Sensor Readout](https://github.com/OnjLouis/accessible-sensor-readout)
and [Clipman](https://github.com/OnjLouis/Clipman). The last two also inspired
the update flow. Prism provides screen-reader speech and braille support.

Created by Kieran Little, with help from Codex on code, tests and documentation.
See [Contributing](CONTRIBUTING.md) if you'd like to help, and
[third-party notices](THIRD_PARTY_NOTICES.md) for the components we use.
