# Contributing to Accessible Home Assistant

Thanks for helping make Home Assistant easier to use with a screen reader.
This project values practical accessibility over cleverness: a predictable
native control that announces well is usually better than a flashy custom
interaction.

## Before you start

- Read the current [README](README.md), especially the known limitations.
- Check existing issues or discussion before beginning a large feature.
- Keep a change focused. A small improvement with a regression test is much
  easier to review and validate than a wide rewrite.
- Do not include Home Assistant URLs, access tokens, logs containing secrets,
  or other private household data in commits, issues or screenshots.

## Development setup

Use Python 3.12 or newer. From the repository root, create and activate a
virtual environment, then install the development dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On macOS, use `source .venv/bin/activate` after creating the environment.
Run the app with `python -m accessible_ha` and the test suite with:

```bash
python -m pytest -q
```

## Accessibility expectations

When changing the interface, check the basics with a real screen reader where
you can:

- keyboard focus reaches every meaningful control in a sensible order;
- labels, names, state changes and errors are announced clearly;
- an operation does not unexpectedly steal focus or interrupt reading;
- menus and context menus have a keyboard route; and
- refreshing a view preserves the person's place whenever possible.

Please say which OS and screen reader you tested in a pull request. Windows
with NVDA is especially valuable; VoiceOver feedback is equally welcome.

## Tests and pull requests

Add or update tests for changed behaviour, then run `python -m pytest -q`
before opening a pull request. Explain the user problem, the accessibility
impact, and how you tested it. Screenshots are welcome, but a short text
description of the spoken and keyboard experience matters more.

GitHub Actions runs the test suite on Windows and macOS for pushes and pull
requests. Release packaging is documented in [docs/RELEASING.md](docs/RELEASING.md).

## Working with Codex

This repository is co-authored with Codex. Treat generated changes like any
other contribution: read them, test them, and make sure they reflect the
experience you want people to have. The most useful Codex prompts include the
user need, expected keyboard and screen-reader behaviour, and a concrete way
to verify the result.
