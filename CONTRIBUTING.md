# Contributing to accessible-ha

Thank you for helping make Home Assistant easier to use with a keyboard and
screen reader. This project values predictable interaction over novelty: an
ordinary native control with a clear label is usually preferable to a custom
control that only looks polished.

The repository is public. Bug reports, feature requests and pull requests are welcome. Report security issues privately as described in [SECURITY.md](SECURITY.md).

## Before making a change

1. Read the [README](README.md) and the [user guide](docs/guide.md).
2. Check existing issues and pull requests to avoid duplicating work.
3. For a large feature, agree the user experience before building it.
4. Keep the change focused enough to review and test independently.

Never put Home Assistant tokens, private instance URLs, real household data,
credential-vault exports or signing material in source, tests, commits, issues
or screenshots.

## Development setup

Python 3.12 or newer is required for source development. CI and release builds
use Python 3.14.7 from `.python-version`. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
```

On macOS and Linux, activate the environment with:

```bash
source .venv/bin/activate
```

PyPI has no wxPython wheel for Linux. See [building on Linux](docs/building.md#linux).

Useful commands are:

```bash
python -m accessible_ha
python -m accessible_ha --demo
python -m pytest -q
```

Demo mode is useful for interface work but is not a substitute for testing a
safe Home Assistant instance.

## Repository map

- `src/accessible_ha/app.py`: application entry point and updater-helper mode.
- `src/accessible_ha/gui/`: wxPython frames and dialogs.
- `src/accessible_ha/homeassistant/`: REST and WebSocket communication.
- `src/accessible_ha/accessibility/`: restrained screen-reader output.
- `src/accessible_ha/security/`: credential storage and update verification.
- `src/accessible_ha/updater.py`: release discovery and portable self-update.
- `tests/`: unit and wxPython interaction tests.
- `scripts/`: package builders, smoke test and release signing.
- `docs/RELEASING.md`: release procedure.
- `docs/HOME_ASSISTANT_API.md`: supported API operations and compatibility limits.

## Design principles

### Accessibility is behaviour

Accessibility review is more than checking whether controls have names. For
every interface change, consider:

- Can every operation be completed from the keyboard?
- Does focus move in a predictable order and return somewhere useful?
- Does the screen reader announce the control's purpose, current value and
  changed state?
- Are errors and confirmations understandable without visual context?
- Can a person recover after cancelling or after a network failure?
- Does background activity avoid interrupting reading?
- Does refreshing preserve the selected logical item?
- Is there a keyboard route to every context-menu operation?

Use native wxPython controls unless a custom control has a compelling benefit
and a tested accessibility implementation. Avoid using colour, position,
punctuation or sound as the only way to communicate state.

### Network work stays off the UI thread

Home Assistant and GitHub requests must not block wxPython event handlers.
Perform network work in a background thread and send only final state back with
`wx.CallAfter`. Keep automatic failures quiet unless the user requested the
operation manually; expose a useful status or dialog for manual failures.

For a dialog that must wait for a result, use `gui.network_task.run_network_task`.
Read control values before starting the task and update controls after it
returns; the supplied callable runs on a worker thread. Do not retry mutations
automatically, because a timeout does not establish whether HA executed them.
Main-frame rendering must read cached entities and Logbook entries only.

### Credentials stay outside ordinary settings

Use `CredentialStore` for secrets. wxWidgets configuration may contain
non-secret preferences and the Home Assistant address, but never an access
token. Do not weaken local-HTTP validation or TLS behaviour without a focused
security review and tests.

### Preserve user state

Refreshes, reconnects and updates must preserve user choices whenever
possible. The updater may replace shipped application files but must keep
settings, credential-vault entries and documented app-local data. Treat any
change to update extraction, path handling or preservation as security- and
data-loss-sensitive.

## Tests

Add or update tests for changed behaviour. The current suite includes ordinary
unit tests, native wxPython tests and small build-script subtests.

Run the complete suite before requesting review:

```bash
python -m pytest -q
python -m pip check
```

When relevant, also build on the target platform:

```powershell
python scripts/build-windows-app.py
```

```bash
python scripts/build-macos-app.py
python scripts/build-linux-app.py
```

Automated GUI tests cannot confirm real speech, focus quality, platform
permissions, code signing or an end-to-end self-update. Record the manual
screen-reader and package checks performed.

## Dependency updates

`pyproject.toml` declares supported minimum versions. `requirements-release.txt`
pins direct runtime packages and release tools; it is a constraints file, not a
complete lock of transitive dependencies. Update both together after checking
PyPI, install in a fresh virtual environment, run the tests and `pip check`, and
build on each supported platform before release. macOS-only dependencies require
macOS validation. GitHub Actions are pinned to verified release commit hashes and
Dependabot checks both Python packages and workflow actions weekly.

## Pull-request workflow

Use a short-lived feature branch rather than committing directly to `main`.
A pull request should explain:

- the user problem;
- the behaviour that changed;
- accessibility and security implications;
- automated tests added or updated;
- operating systems and screen readers tested manually; and
- anything deliberately left for later.

Keep unrelated formatting and refactoring out of a behavioural change. Do not
commit generated `build/`, `dist/` or local environment files. Allow the
Windows and Linux checks to finish before merge. The macOS checks don't run by themselves,
to save Actions minutes: for a change that could affect macOS, choose **Actions,
CI, Run workflow** on the branch (or `gh workflow run ci.yml --ref BRANCH`) and
let it finish too. Release work follows the additional
controls in [docs/RELEASING.md](docs/RELEASING.md).

## Bug reports

Please include the operating system, screen reader, Home Assistant version,
entity domain/integration, steps to reproduce and expected/actual result.
Indicate whether the problem appears only after background refresh, reconnect
or update. Sanitise logs before sharing them.

For updater problems, useful details include:

- installed and offered version;
- selected release asset name;
- installation folder;
- whether the app closed and restarted; and
- sanitised content from `Logs/Update.log`, if it exists.

## Working with Codex

This repository is co-authored with Codex. Generated work receives the same
review as human-written work: inspect the diff, test the result and verify the
actual keyboard and spoken experience. Good requests state the user need,
expected interaction, constraints and a concrete verification method.

Do not ask an AI tool to invent test results, release status, legal notices or
security guarantees. I approve credentials, signing and releases myself.

## Signed-update security tests

Updater changes must retain mandatory signature verification in the app and
helper. Never add trust-on-first-use keys, a remote public-key override, an
unsigned fallback, arbitrary updater URLs/restart commands, or a TLS bypass.
Tests must use ephemeral keys patched only into the test process; production
keys must never include test fixtures. The production key is kept in a native
vault and in the release workflow's protected `update-signing` environment.

Run `python -m pytest -q`, `python -m pip_audit --skip-editable`, and
`python -m bandit -r src scripts -lll` after installing `.[dev,audit]` with the
release constraints. Review lower-severity static findings too; a passing gate
is not a substitute for reviewing network, filesystem and credential boundaries.
See [the release procedure](docs/RELEASING.md) and
[the current release audit](docs/SECURITY_AUDIT_2026-09-30.md).
