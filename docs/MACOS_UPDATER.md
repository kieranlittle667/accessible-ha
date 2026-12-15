# Mac updater

## Moving to Developer ID

From 0.4.7, Mac releases use Developer ID and notarisation. The filenames
and signed update manifest stay the same for existing installations.

Use **Help > Check for updates**. Older Intel copies running under Rosetta
request `accessible-ha-macOS-x86_64.zip` even on Apple silicon. From 0.4.7,
that ZIP contains a universal app. It sets `LSRequiresNativeExecution` so
macOS runs it natively on either processor. The `arm64` ZIP is for Apple
silicon only.

Older updaters use `lipo`, which may prompt for Apple developer tools. If
that happens, quit accessible-ha and [install the latest Mac ZIP](guide.md#macos).
The updater in 0.4.7 reads the executable directly without those tools.
macOS may ask again for [Local Network or Keychain access](MACOS_PERMISSIONS.md)
when the signing identity changes.

## How an update works

These steps apply when the installed app is 0.4.7 or later.

1. The app checks its current signature, version and installation folder. It
   verifies `accessible-ha-update.json` with the built-in Ed25519
   public key and checks the release tag, expiry and processor.
2. It downloads the ZIP, checks its size and SHA-256 digest, validates the
   archive and unpacks it with `ditto`.
3. It checks the bundle identifier, executable, version, minimum macOS version
   and processor. `codesign` verifies the bundle and its nested code. The new
   app must have a Developer ID Application signature for team `2C88QC6Q3G`
   and identifier `com.kieranlittle.accessible-ha`.
4. The app copies the replacement into a hidden `.accessible-ha-update-*`
   folder beside the installed app and checks that copy again.
5. A script waits for accessible-ha to quit, moves the old app to `previous.app`
   in that folder and renames the new app into place. If the rename fails or
   macOS refuses to open the update, it tries to restore and reopen the old app.
6. The script removes the old copy once macOS accepts the request to open the
   new one. A crash after that point won't trigger automatic recovery.

## Troubleshooting

- Move the app to `/Applications` or `~/Applications` in Finder before opening
  it. A copy on a disk image or running under App Translocation can't update
  itself. Use your own Applications folder if you can't write to the system one.
- An ad hoc build or a copy signed by another publisher can't install an
  update. Install the official Developer ID download manually.
- The log is `~/Library/Logs/accessible-ha/Update.log`. Remove private details
  before sharing it.

If neither version opens, check the last entry in the log. If it says the old
copy was restored, try opening it from Applications. If it gives a path to
`previous.app`, the updater couldn't put it back. Automatic clean-up leaves
that recovery folder alone.

1. In Finder, press Command+Shift+G and paste the folder path from the log,
   leaving off `/previous.app`. Press Return.
2. Copy `previous.app` to a separate folder and rename the copy `accessible-ha.app`.
3. Quit any running copy. Put the recovered app back in Applications and open
   it. Keep the recovery folder until you've checked the app works.

## Testing a release

- Check an update from 0.4.6 to the Developer ID build on both processors.
  On Apple silicon, also update an old Intel copy running under Rosetta
  and check the new app runs natively.
- For subsequent releases, also check updates between Developer ID builds.
- Check the reported version, saved connection, Local Network prompt,
  Keychain access and VoiceOver announcements after each update.
- Run `python -m pytest -q tests/test_macos_updater.py` on a Mac. Check the
  simulated launch failure restores the old app and a blocked restore leaves
  `previous.app` intact after clean-up. Record which checks actually ran.

## Intel packaging regression found during release

The v0.2.1 Intel smoke test caught an OpenSSL symbol conflict before publication.
The `cryptography` package had been built against Homebrew OpenSSL, but the app
loaded Python's older `libssl.3.dylib`. Since 0.2.2 Intel builds have linked
OpenSSL statically to avoid that conflict.

For local Intel builds, prepare the dependency before building.

```sh
OPENSSL_STATIC=1 OPENSSL_DIR="$(brew --prefix openssl@3)" python -m pip install --force-reinstall --no-cache-dir --no-binary cryptography -c requirements-release.txt cryptography
```

This follows [PyCA's static macOS build guidance](https://cryptography.io/en/latest/installation/).
