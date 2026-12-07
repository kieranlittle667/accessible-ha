# macOS updater verification

The macOS updater keeps mandatory Ed25519 release verification and adds native
bundle handling for reliable replacement and restart. No paid Apple account or
Windows certificate is needed. The existing free local Mac signing identity is
retained; this does not provide Apple notarization or suppress Gatekeeper.

## Changes

- Check the current bundle, writable destination volume and atomic-exchange
  support before closing. Detect App Translocation, read-only disk images and
  Finder-locked apps, and explain where to move/unlock the app.
- Copy the helper and replacement using native `ditto`, preserving framework
  links, executable modes, extended attributes, ACLs and quarantine metadata.
- Verify the copied bundles with strict `codesign` checks, then validate bundle
  identifier, executable name, signed release version, minimum macOS and Mach-O
  CPU architecture. Keep the original app when these checks fail.
- Wait for the copied helper to validate its request and signal readiness before
  the main app closes. A helper startup failure is reported in the still-open
  app. Fresh PyInstaller state prevents reuse of the old bundle's loader state.
- Exchange complete installed/staged bundles with `renamex_np(RENAME_SWAP)` on a
  compatible local volume. This removes the intermediate missing-app path from
  the previous two-rename Mac algorithm. The old bundle remains beside the app
  at `.accessible-ha-update-*/previous.app` until the app next starts;
  unsupported volumes are refused.
- Restart the explicit updated bundle through `open -n -a`, so LaunchServices
  starts a new instance instead of activating the helper with the same bundle
  identifier. Report launch failure with the installed app's Finder path.
- Write updater diagnostics to `~/Library/Logs/accessible-ha/Update.log`, rather
  than relying on write access beside a bundle in `/Applications`.
- Build and test separate Apple Silicon (`arm64`) and Intel (`x86_64`) packages.
  A Rosetta-running Intel app continues to select the Intel package. The updater
  never guesses compatibility from a generic macOS ZIP filename.

## Verification performed here

On Windows/Python 3.12, **321 tests and 3 subtests passed**. Two native Mac tests
were skipped because this machine cannot execute Apple's tools. The tests that
run here cover bundle identity/version/OS/CPU checks, native command construction,
copy/verify/wait/swap ordering, loader environment isolation, helper readiness,
startup/launch failures, log location and refusal of invalid helper locations.
The existing cryptographic, archive, Windows replacement, HA and GUI tests also
pass. The high-severity Bandit gate reports no high-severity findings.

The native integration test in `tests/test_macos_updater.py` compiles tiny Mac
executables, builds and ad-hoc-signs test bundles, creates a real `ditto` ZIP,
uses an ephemeral manifest signing key, then exercises actual extraction,
metadata-preserving copies, signature verification and atomic exchange. It
checks that executable permissions, relative symlinks, custom extended attributes,
new/old bundle contents and signatures survive. Another native test verifies that
an unsuccessful exchange keeps the installed app. These tests run in both Mac
CI variants; inspect the checks on the release pull request for their native
results. They do not use or export the production release key.

The native fixture does not launch the production wxPython app through a complete
previous-release update. Real LaunchServices/VoiceOver behavior, local certificate
trust, quarantine prompts, Keychain access and live HA connectivity still need the
packaged smoke test below. A passing Windows test suite is not Mac validation.

The first PR CI run on both Apple Silicon and Intel passed **322 tests and 3 subtests**, with
one Windows-specific test skipped, including both native Mac integration tests.
Dependency advisories reported no known vulnerabilities and the high-severity
Bandit gate passed. See [PR #16](https://github.com/kieranlittle667/accessible-ha/pull/16)
for final results on all platforms. Release jobs also launch the packaged app
in demo mode for a bounded startup smoke test before uploading its ZIP; this
does not connect to HA or read saved credentials.

## Packaged smoke test on each Mac architecture

1. Use a trusted protected previous release in a writable local Applications
   folder. Confirm normal launch, VoiceOver navigation, settings and token access.
2. Prepare a newer signed release built from the reviewed commit, with the exact
   architecture ZIP and `accessible-ha-update.json`. The local native test needs
   no server; the in-app test still needs a public reachable distribution feed.
3. Use **Help > Check for updates**, approve installation, and confirm the main
   app remains open until the helper is ready. Follow any move/unlock instructions.
4. Verify that the updated app opens once, reports the new version, retains
   preferences and reads the saved token. Check the previous bundle's location
   in the updater log. Check VoiceOver focus/announcements after restart.
5. Repeat on Apple Silicon and Intel (and Rosetta if supporting that path).
   Test an altered ZIP/manifest, a read-only installation and insufficient folder
   permissions. Signature errors must never offer an unsigned-install fallback.
6. Confirm that the `.accessible-ha-update-*` folder beside the app has gone once
   the updated app is running.

## Troubleshooting and recovery

Move the app out of a disk image or App Translocation using Finder and reopen it
from `/Applications` or `~/Applications`. If the system Applications folder is
not writable, the home Applications folder avoids an administrator helper.
Use a local APFS/HFS+ volume with atomic exchange support, not a network share or
an incompatible removable filesystem. Do not disable Gatekeeper or recursively
remove quarantine attributes to bypass an update failure.

Before a successful swap, `previous.app` contains the staged new bundle; after
the swap it contains the old bundle, until the app next starts. Confirm versions and the success message in
`~/Library/Logs/accessible-ha/Update.log` before using it for recovery. An update
that installed successfully but failed to relaunch can usually be opened directly
in Finder. If recovering an older bundle, quit both app/helper processes first
and keep the newer bundle until the recovery is verified. The updater still
refuses automatic version downgrades.

These improvements do not make private GitHub release URLs publicly accessible.
The repository is private, so in-app checks cannot access its anonymous feed.
The first signature-protected installation still requires a trusted manual bootstrap;
see [RELEASING.md](RELEASING.md) for distribution, signing and key custody.

## Implementation references

- [Apple's rename system-call documentation](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/rename.2)
  specifies atomic exchange and unsupported-filesystem behavior.
- [Apple's rename flags and declarations](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/stdio.h)
  define `RENAME_SWAP` and the native function signature.
- [PyInstaller's subprocess guidance](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html)
  explains independent application restarts and loader environment isolation.
- [Apple's code-signing guide](https://developer.apple.com/library/archive/documentation/Security/Conceptual/CodeSigningGuide/Procedures/Procedures.html)
  covers bundle signature verification.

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
