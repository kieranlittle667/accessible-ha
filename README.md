# accessible-ha

accessible-ha is an accessible desktop client for [Home Assistant](https://www.home-assistant.io/). It uses native lists, menus and dialogs rather than a web dashboard, and is written in Python using wxPython.

I've tested accessible-ha with NVDA on Windows and VoiceOver on macOS. The Linux version hasn't been tried with Orca yet.

## Features

- Browse and search entities by area, type or state.
- Control lights, switches, climate, media players, covers, locks and other devices.
- View history, Logbook and upcoming calendar events.
- Save favourites, reorder views and configure a global shortcut.
- Use Home Assistant Assist, administration and developer tools.
- Live entity updates and secure application updates.

## Download

- [Windows (64-bit)](https://github.com/kieranlittle667/accessible-ha/releases/latest/download/accessible-ha-Windows-x86_64.zip)
- [macOS (Apple Silicon)](https://github.com/kieranlittle667/accessible-ha/releases/latest/download/accessible-ha-macOS-arm64.zip)
- [macOS (Intel)](https://github.com/kieranlittle667/accessible-ha/releases/latest/download/accessible-ha-macOS-x86_64.zip)
- [Linux (64-bit)](https://github.com/kieranlittle667/accessible-ha/releases/latest/download/accessible-ha-Linux-x86_64.tar.gz)
- [Latest release and release notes](https://github.com/kieranlittle667/accessible-ha/releases/latest)

Extract the archive and open the app. See the [user guide](docs/guide.md) for installation, connecting to your server and keyboard shortcuts.

## Documentation

- [User guide](docs/guide.md)
- [Building and testing](docs/building.md)
- [Home Assistant API support](docs/HOME_ASSISTANT_API.md)
- [Contributing](CONTRIBUTING.md)
- [Releasing](docs/RELEASING.md)
- [Privacy](PRIVACY.md) and [security](SECURITY.md)

[Report a bug or request a feature](https://github.com/kieranlittle667/accessible-ha/issues).

## Credits and licence

Built with help from Codex. Documentation revised with GPT-6.2.

Thanks to the developers of [FastSM](https://github.com/masonasons/FastSM), [FastGH](https://github.com/masonasons/FastGH), [Sensor Readout](https://github.com/OnjLouis/accessible-sensor-readout) and [Clipman](https://github.com/OnjLouis/Clipman) for the inspiration. Prism provides screen-reader speech and braille support.

Licensed under the [MIT licence](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).

This is an independent project, not affiliated with Home Assistant.
