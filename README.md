# accessible-ha

accessible-ha is a native Windows and macOS client for
[Home Assistant](https://www.home-assistant.io/), designed around keyboard and
screen-reader use. It presents a Home Assistant instance through ordinary
lists, menus, buttons and dialogs instead of requiring navigation of a visual
dashboard.

This is an independent project. It is not affiliated with or endorsed by Home
Assistant.

## Project status

The app is an early preview under active development. It is already useful for
exploring entities, running common actions and reading recent activity, but it
does not yet replace the full Home Assistant web interface. Windows with NVDA
is the best-tested combination. macOS support is functional, but needs more
testing with VoiceOver and a wider range of Home Assistant installations.

The repository is currently private while release arrangements are being
decided. The in-app updater is implemented, but anonymous GitHub update checks
cannot work against a private repository. Do not describe automatic updates as
generally available until the repository is public or a separate public update
feed has been chosen.

## What the app can do

### Browse and control a home

- Connect to Home Assistant with a long-lived access token.
- Read newest-first Logbook activity.
- Browse favourites, areas, all entities and one view per entity domain.
- Resolve areas from the entity registry, falling back to the device's area.
  Registry metadata is refreshed at most once a minute. If registry access is
  denied, entities remain usable with cached areas or **Unassigned**.
- Hide unwanted domain views and save a preferred view order.
- Search by entity name, area, domain or state.
- Run the most likely action directly, or open a menu containing every action
  the app currently supports for the selected entity.
- Adjust values such as light brightness, climate targets, media volume and
  source, fan speed, cover position, number values and select options.
- Open, close and stop supported covers, and press buttons and input buttons.
- Respect unavailable states and advertised cover/update capabilities.

The app has specific handling for common lights, switches, locks, climate
devices, media players, fans, covers, buttons, selects, number inputs, updates,
scripts, automations and scenes. Other entities remain visible, but may offer
only state information until support is added.

### Stay current without disrupting navigation

- Refresh live data in a background thread rather than blocking the interface.
- Connect and send entity actions in background workers. Administration and
  Developer Tools show a native waiting dialog while network work runs; they
  continue processing keyboard and screen-reader events.
- Poll every 10 seconds while connected, but request only newer Logbook entries
  after the initial load.
- Keep at most 2,000 Logbook entries in memory.
- Avoid rebuilding native lists when their contents have not changed.
- Pause polling while the app is minimised and refresh after it is restored.
- Provide a manual Refresh command that forces a complete reload of the current
  view.

### Use administration and developer tools

The experimental Administration Centre exposes selected dashboards,
automations, scripts, logs and configuration operations. Developer Tools can
inspect states and events and call Home Assistant services with explicit
targets and fields. These tools are useful, but they are not yet as complete or
as forgiving as their Home Assistant web equivalents.

Administration includes the default Overview dashboard. YAML dashboards are
read-only. Script editing resolves the configuration ID from Home Assistant's
entity registry, so renaming an entity does not redirect its editor to another
script. Automation triggers, conditions and actions, and script sequences, are
validated by Home Assistant before saving. Administrative requests still require
the relevant Home Assistant permissions.

Developer Actions supports services that return data, including weather
forecasts, and displays their response in a selectable, read-only text dialog.
Generic actions can target entities across domains. See the
[API compatibility notes](docs/HOME_ASSISTANT_API.md) for supported operations
and limitations.

### Work with a screen reader

- Native wxWidgets controls provide the main accessibility tree and keyboard
  behaviour.
- Focus remains in predictable controls after refreshes and actions wherever
  possible.
- Status messages and important action results are announced without flooding
  speech output.
- Type-ahead works in the Views and Items lists.
- An optional global shortcut can bring the app to the foreground where the
  operating system permits it.
- Windows and macOS speech output uses Prism. The best available screen-reader
  backend is selected automatically, with VoiceOver preferred on macOS.

## Important limitations

- Sign-in requires a Home Assistant **long-lived access token**. Browser-based
  OAuth is not implemented.
- The Administration Centre does not manage integrations or add-ons.
- Dashboard, automation and script editing uses JSON configuration text rather than
  a guided form editor.
- Entity support is not exhaustive. Custom integrations can expose states,
  attributes or services the app does not yet understand.
- The app has not been tested against every screen reader, operating-system
  version or large/busy Home Assistant installation.
- Windows builds are not currently Authenticode-signed and may trigger a
  Microsoft Defender SmartScreen warning.
- macOS builds are signed with the project's local signing identity, but are
  not currently notarised through an Apple Developer account.
- Automatic installation works only from a packaged Windows or macOS build.
  Source checkouts must be updated with Git.
- The updater cannot retrieve releases anonymously while this repository is
  private. See [the release guide](docs/RELEASING.md) before enabling it for a
  public release.

## Security and privacy

See [PRIVACY.md](PRIVACY.md) for the data-handling summary and [SECURITY.md](SECURITY.md)
for private vulnerability-reporting guidance.

The Home Assistant address and ordinary preferences are stored through the
operating system's wxWidgets preferences mechanism. The access token is stored
in Windows Credential Manager or macOS Keychain; it is not written to the
repository or a plain-text app configuration file.

Use HTTPS wherever possible. The app permits unencrypted HTTP only for a local
address and only after a warning, because HTTP exposes the token and Home
Assistant commands to the local network.

The app sends requests to:

- the Home Assistant address supplied by the user; and
- the GitHub Releases API when an update check is enabled or requested.

It does not include analytics or telemetry. Logs, screenshots and bug reports
can still reveal entity names, household details, URLs or tokens, so inspect
them before sharing.

## Getting started

### Packaged build

During private development, packaged builds are available only to project
collaborators. A general download link will be added when the public release
arrangement is decided.

Start **accessible-ha**, choose **Application > Connect to Home
Assistant**, then enter:

1. the base address of the Home Assistant instance; and
2. a long-lived access token created from the Home Assistant user profile.

The app remembers the address and stores the token in the operating system's
credential vault. Use a non-critical Home Assistant instance or account when
testing development builds.

### Demo mode

A source installation can be opened with representative sample data and no
Home Assistant connection:

```bash
python -m accessible_ha --demo
```

Demo mode is intended for interface development and accessibility checks. It
does not simulate every server response.

## Keyboard reference

| Action | Shortcut |
| --- | --- |
| Connect to Home Assistant | `Ctrl+Shift+C` |
| Refresh current view | `F5` on Windows; `Cmd+R` on macOS |
| Find entities | `Ctrl+F` |
| Open Settings | `Ctrl+,` |
| Open Administration Centre | `Ctrl+Shift+A` |
| Open Developer Tools | `Ctrl+Shift+D` |
| Go to view positions 1–9 | `Ctrl+1` through `Ctrl+9` |
| Move a view on Windows | `Alt+Up` / `Alt+Down` |
| First or last item | `Home` / `End` on Windows; `Option+Up` / `Option+Down` on macOS |
| Run primary action | `Enter` or `Space` |
| Open first adjustable control | `Shift+Enter` |
| Open all actions on Windows | `Shift+F10` or the Applications key |
| Open all actions on macOS | right-click, Control-click, `VO+Shift+M` or `Option+M` |
| Type-ahead navigation | type while focus is in Views or Items |

Menu items remain the authoritative reference if an operating system reserves
one of these shortcuts.

## Updates

The updater follows the interaction used by Accessible Sensor Readout and
Clipman:

1. check stable GitHub releases in the background;
2. compare semantic version tags;
3. show one accessible dialog containing the notes for every newer version;
4. offer **Download and install**, **Open release page** and **Later**;
5. verify the release signature, close the packaged app, authenticate the correct
   Windows or macOS ZIP, preserve user data and restart.

Manual checking is under **Help > Check for updates**. **Help > Version
history** displays the latest notes. The automatic check frequency is in
**Navigation > Settings**. Automatic checks are silent when the app is current
or the network is unavailable.

From version 0.2.3, updates require an Ed25519 signature made with the
maintainer's private release key. A public verification key is bundled into the
app; changing a URL and checksum together cannot authorize a replacement.
Unsigned, altered, expired, older, or incompatible updates are refused. This
protection is free and separate from Windows Authenticode and Apple notarization.
Install the first protected build manually through a trusted channel: an older
updater cannot provide this protection retroactively. See the
[release and key-custody procedure](docs/RELEASING.md).

On macOS, run the app from a writable local Applications folder, rather than
inside a disk image or an App Translocation location. If `/Applications` is not
writable, use `~/Applications`. Updates preserve the signed bundle, retain the
previous app, and restart a new instance. Intel and Apple Silicon have separate
packages. See [macOS update troubleshooting](docs/MACOS_UPDATER.md).

This mechanism is present in the current development tree but is blocked by
the private repository, as explained under [Project status](#project-status).

## Run from source

Python 3.12 or newer is required; Python 3.12 is the tested build version.
Use a standard CPython build with wheels available for wxPython and Prism.

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

### macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

If Python 3.12 is not installed on macOS, it is available through Homebrew as
`python@3.12`. Installing the package also provides the `accessible-ha` console
command.

## Test and build

Run all automated tests from an activated development environment:

```bash
python -m pytest -q
python -m pip check
```

Build the complete Windows app folder:

```powershell
python scripts/build-windows-app.py
```

The executable is written to
`dist/windows/accessible-ha/accessible-ha.exe`.

Build and open the macOS bundle:

```bash
python scripts/build-macos-app.py
open "dist/macos/accessible-ha.app"
```

macOS asks for Local Network permission because the app connects to Home
Assistant on the LAN. If a local connection fails despite the address being
reachable, check **System Settings > Privacy & Security > Local Network**.

Maintainers should use [Building and releasing](docs/RELEASING.md), which
documents versioning, signing, artifacts, updater requirements, pull requests
and release verification. Development conventions and accessibility review are
in [CONTRIBUTING.md](CONTRIBUTING.md).

## Reporting a problem

A useful report includes:

- operating system and version;
- screen reader and version;
- Home Assistant version;
- affected entity domain or integration;
- exact steps and expected/actual behaviour; and
- whether the problem also occurs in the Home Assistant web interface.

Remove access tokens, private URLs, person names, locations and other household
information from logs or screenshots. For a crash or updater failure, include
the relevant error text and `Logs/Update.log` on Windows or
`~/Library/Logs/accessible-ha/Update.log` on macOS when present.

## Direction of travel

Likely future work includes:

- browser-based authentication and a smoother first-run experience;
- broader entity and service coverage;
- integration and add-on administration;
- guided editors for dashboards, automations and scripts;
- wider NVDA, JAWS, Narrator and VoiceOver testing;
- a settled public distribution and update channel; and
- optional OS-trusted Authenticode/Developer ID distribution; signed update
  verification already works without paid certificates.

These are intentions rather than delivery promises. Priorities should follow
real accessible use and reproducible reports.

## Inspiration and authorship

The interaction design is inspired by
[FastSM](https://github.com/masonasons/FastSM),
[FastGH](https://github.com/masonasons/FastGH),
[Accessible Sensor Readout](https://github.com/OnjLouis/accessible-sensor-readout)
and [Clipman](https://github.com/OnjLouis/Clipman). The update workflow is
specifically modelled on the latter two projects.

accessible-ha is created by Kieran Little in close collaboration
with **Codex**, OpenAI's coding agent. Codex contributes research, design
options, code, tests and documentation. Product direction, credential and
release decisions, hands-on screen-reader testing and final approval remain
human responsibilities.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for notices covering
bundled components and direct runtime dependencies.

Release builds use Python 3.14.7 from `.python-version`; source development
requires Python 3.12 or newer. See the release guide before changing the runtime.
