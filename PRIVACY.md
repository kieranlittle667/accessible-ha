# Privacy

accessible-ha is a local desktop client. It has no advertising, analytics or
telemetry, and I don't run a cloud service for it.

The app communicates with:

- the Home Assistant server you configure, to sign in and use your data;
- GitHub, when checking for or downloading app updates.

No Home Assistant credentials or household data are sent to me or to GitHub.
Home Assistant and GitHub have their own privacy policies, and your server's
integrations may send data elsewhere.

## What is stored

API tokens and browser sign-in refresh tokens are stored in Windows Credential
Manager, macOS Keychain or your Linux desktop keyring. Browser sign-in uses Home
Assistant's login page and a short-lived local callback. The app doesn't store
your Home Assistant password.

Preferences, including your server address and favourite entities, are stored in
the operating system's usual place for application settings.

The updater writes a log to `Logs/Update.log` in the app folder on Windows, or
`~/Library/Logs/accessible-ha/Update.log` on macOS. Check a log for private
details before sharing it.

On Windows and macOS, an update deletes the previous version once the new one
has started. If an update fails part way through, a hidden
`.accessible-ha-update-*` folder may be left beside the app for recovery. On
Windows it can include files you've put in the app folder.

## Demo mode

Demo mode doesn't restore a saved connection or check GitHub automatically.
Choosing to connect or check for updates still works.

Report privacy or security problems through the private process in
[SECURITY.md](SECURITY.md).
