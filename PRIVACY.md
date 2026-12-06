# Privacy

accessible-ha is a local desktop client. It does not have an advertising,
analytics, telemetry, or developer-operated cloud service.

The app communicates with:

- the Home Assistant server address you configure, to sign in and use your
  Home Assistant data;
- GitHub's public release API and release-download service, when checking for
  or downloading app updates.

Manually entered Home Assistant API tokens and browser OAuth refresh tokens are stored in the operating system credential vault through Windows Credential Manager or macOS Keychain. Browser sign-in uses Home Assistant's login page and a short-lived local callback; the app does not store your Home Assistant password. App preferences
are stored using the operating system's standard application-settings
mechanism. Diagnostic and updater logs can be stored locally in the app's
`Logs` folder. macOS updater logs use
`~/Library/Logs/accessible-ha/Update.log`. Users should review logs before sharing them because entity
names and server details may be present.

Demo mode does not restore saved Home Assistant connections or automatically
check GitHub for updates. Explicit connection and update commands still work.

No Home Assistant credentials or household data are intentionally sent to the
project author. Data processed by Home Assistant and GitHub is subject to
their respective privacy policies and to the configuration of your own Home
Assistant installation.

Privacy or security questions may be reported using the private process in
[SECURITY.md](SECURITY.md).

Protected updates retain the previous application directory beside the installed
app for recovery. On Windows it may include portable settings, backups and logs.
Failed temporary helpers are also retained. Delete those copies only after
verifying the new installation; see the recovery procedure in
[RELEASING.md](docs/RELEASING.md). No HA token is needed or sent to GitHub for
release signature verification.
