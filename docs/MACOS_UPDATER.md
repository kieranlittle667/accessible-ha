# Mac updater

## Moving to Developer ID

From 0.4.7, Mac releases use Developer ID and notarisation. The filenames
and signed update manifest stay the same for existing installations.

Use **Help > Check for updates** to install a newer release. If your copy can't
update, quit accessible-ha and [install the latest Mac ZIP](guide.md#macos).
macOS may ask again for [Local Network or Keychain access](MACOS_PERMISSIONS.md)
when the signing identity changes.

## How an update works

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
5. A short script waits for accessible-ha to quit. It moves the old app aside
   and renames the new one into place. If the second rename fails, the script
   tries to put the old copy back.
6. After a successful swap the script removes the old copy and opens the new
   one. On startup accessible-ha reports the result.

## Troubleshooting

- Move the app to `/Applications` or `~/Applications` in Finder before opening
  it. A copy on a disk image or running under App Translocation can't update
  itself. Use your own Applications folder if you can't write to the system one.
- An ad hoc build or a copy signed by another publisher can't install an
  update. Install the official Developer ID download manually.
- The log is `~/Library/Logs/accessible-ha/Update.log`. Remove private details
  before sharing it.
- If the old app can't be put back, the error gives the path to its recovery
  folder. Keep that folder until you've recovered the app.

## Testing a release

Test both processors. Check an update from the previously published,
locally signed version to the Developer ID build. For subsequent releases,
also check an update between Developer ID builds. Verify the
reported version, saved connection, Local Network prompt, Keychain access and
VoiceOver announcements. Use a separate test account or Mac for recovery
tests. Record which checks were actually run.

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
