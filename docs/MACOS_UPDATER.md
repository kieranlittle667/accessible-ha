# Mac updater

The Mac updater works like those in Clipman, Phonon and FastSMRW. Everything that can go wrong happens while accessible-ha is still open, so a failed update just leaves you where you were.

1. The release's update manifest is checked against the app's Ed25519 key.
2. The Mac ZIP for your processor is downloaded, its size and SHA-256 hash are checked against the manifest, and it's unpacked with `ditto`.
3. The new app's bundle identifier, version, minimum macOS version and processor are checked, and `codesign` confirms its signature is intact and made with the same certificate as the copy you're running. There's no Apple Team ID to go by, so the installed app's own designated requirement is used.
4. The new app is copied into a hidden `.accessible-ha-update-*` folder beside the installed one and checked again.
5. A short shell script starts, and accessible-ha quits normally, saving its settings.
6. The script waits for accessible-ha to close, renames the old app out of the way, renames the new one into its place, deletes the old one and opens the new one. If the second rename fails, the old app is put back.
7. When accessible-ha next starts, it says which version it was updated to, or why the update wasn't installed.

No second copy of the app is opened to do the update, and nothing is left beside the app afterwards.

The first update to a version with this updater is still installed the old way, because it's the running version's updater that does the work.

## Troubleshooting

- Keep the app in `/Applications` or `~/Applications`. A copy macOS is running from App Translocation, or one on a disk image, can't update itself. Move it in Finder and open it from there.
- If the folder the app is in isn't writable, move the app to `~/Applications`.
- A copy that isn't signed with a certificate, such as a local ad hoc build, can't update itself. Download the release instead.
- The script's output is added to `~/Library/Logs/accessible-ha/Update.log`.
- If an update fails halfway and the old app can't be put back, the error gives the path of the hidden folder it's in. accessible-ha never deletes that folder itself.

## Intel packaging regression found during release

The v0.2.1 Intel release smoke test caught an OpenSSL symbol conflict before
publication. Cryptography 50.0.1 compiled from source against Homebrew OpenSSL,
while the frozen app loaded Python's older `libssl.3.dylib`. Version 0.2.2 builds
Intel cryptography with `OPENSSL_STATIC=1` and an explicit Homebrew OpenSSL path,
bypassing cached dynamically linked wheels. Both Mac CI jobs now build an
ad-hoc-signed app and run its packaged demo before merge; release jobs repeat
the check using the maintainer's signing identity. The failed v0.2.1 tag remains
an audit record and has no published release.

For local Intel builds, prepare the dependency before building:

```sh
OPENSSL_STATIC=1 OPENSSL_DIR="$(brew --prefix openssl@3)" python -m pip install --force-reinstall --no-cache-dir --no-binary cryptography -c requirements-release.txt cryptography
```

This follows [PyCA's static macOS build guidance](https://cryptography.io/en/latest/installation/).

Version 0.2.3 also pins Python 3.14.7 for all release platforms and verifies the
interpreter before building. The v0.2.2 artifacts used Python 3.12.10 because
newer 3.12 Windows/Mac Actions binaries were unavailable; those artifacts were
not published. All three platform CI jobs now include packaged demo startup.

## Local Network and Keychain prompts

The local signing certificate doesn't guarantee that macOS will remember Local
Network permission across builds. Keychain prompts and Gatekeeper warnings are
separate checks. See [Mac permissions](MACOS_PERMISSIONS.md) for troubleshooting,
the Terminal option for personal use, and the limits of free signing.
