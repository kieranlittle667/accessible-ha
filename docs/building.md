# Building and testing

## Requirements

Python 3.12 or later for source development. CI and release builds use Python 3.14.7 as pinned in `.python-version`. The release constraints use wxPython 4.3.2 and wxWidgets 3.3.4.

## Windows

From PowerShell in the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

## macOS

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -c requirements-release.txt -e ".[dev]"
python -m accessible_ha
```

## Demo mode

Run `python -m accessible_ha --demo` to use sample data without restoring saved connections or automatically checking for updates. Explicit connection and update commands still work.

## Tests

```bash
python -m pytest -q
python -m pip check
```

See [contributing](../CONTRIBUTING.md) for security checks and interface testing.

## Packages

Build on the target operating system:

- Windows: `python scripts/build-windows-app.py`, output in `dist/windows/accessible-ha/`.
- macOS: `python scripts/build-macos-app.py`, output in `dist/macos/accessible-ha.app`.

For a local Mac build without a signing certificate, run `MACOS_CODESIGN_IDENTITY=- python scripts/build-macos-app.py`. Ad hoc builds can't install updates. See [releasing](RELEASING.md) for Developer ID signing and release checks.
