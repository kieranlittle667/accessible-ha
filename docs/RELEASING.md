# Building and releasing

Release packages use two independent signing mechanisms:

- Every update requires an Ed25519-signed manifest verified using a public key
  compiled into the installed app. This is free on Windows and macOS.
- macOS bundles also use the existing `Accessible HA Local Code Signing`
  identity. Windows has no Authenticode certificate. The local Mac identity is
  not Apple Developer ID or notarization, and neither platform is promised an
  operating-system trust badge. No paid signing service is required for update
  authenticity.

## Distribution and first secure installation

The repository is public and the updater uses anonymous GitHub release requests. Never embed a GitHub token in the app.
The updater's repository and allowed download hosts are fixed in source;
changing distribution requires a reviewed build and compatible signing tools.

Version **0.2.3** introduces mandatory update signatures. Existing older apps
cannot gain that protection retroactively. Distribute the first protected build
through a trusted, independently verified channel and install it manually;
do not rely on an older updater to establish the new trust root. A signature
and a public key downloaded together from the same untrusted source are not
independent verification.

The following notes record the pre-publication audit findings. When reviewing historical releases, consider Git history and existing release assets. Historical commits contain former Tolk/NVDA binaries and old
assets lack their complete license texts. Either coordinate a backed-up history
and asset cleanup or publish a fresh reviewed repository. Do not force-push or
change visibility as an ordinary release step. Also review branch protection,
private vulnerability reporting and security scanning availability. At the
2026-09-30 audit, the private repository's branch-protection API required a
plan upgrade or public visibility, and no release environments were configured.
The private-reporting endpoint returned 404. GitHub private vulnerability
reporting is the chosen reporting route: it was enabled when the repository became public; check that **Security > Report a vulnerability** works for a non-maintainer.
See [the current release checklist](SECURITY_AUDIT_2026-09-30.md).

## Signing key custody

The production Ed25519 private key is stored in the maintainer's **Windows
Credential Manager**, service `accessible-ha-release-signing`, account
`ed25519-v1`. The equivalent native macOS Keychain backend is supported by the
signing tool. The app ships only `src/accessible_ha/security/update_keys.py`.

Public SHA-256 fingerprint:

```text
ba4d1299f2ad8655f0cc9fa18919a222fcfcbc2977ef0cd037057228142845e9
```

The private key is deliberately **not a GitHub Actions secret**. GitHub builds
packages; the maintainer reviews and signs those packages locally. A stolen
GitHub account or changed release feed alone cannot create an accepted update.
Protect the maintainer computer and review the signing script before running
new versions: software running as the same OS user can access that user's vault.

Create an encrypted recovery backup promptly, outside the repository and on
separate secure storage. This command prompts for a new password twice; it does
not print a private key or place the password on the command line:

```powershell
python scripts/sign-release.py --export-key "E:\Secure Backups\accessible-ha-release-key.pem"
```

Keep the backup password separately. To restore on another trusted Windows or
Mac computer with this checkout, use `--import-key PATH`. It prompts for the
password and verifies the key against the pinned public key. It refuses to
replace an existing vault key. `--init-key` is a one-time initial setup command;
it is **not** a recovery or routine release step. Loss of the vault and backup
requires a new trusted manual installation. Changing the public key alone will
break updates for existing installations.

For a planned rotation, ship a release signed by the old key that adds the new
public key to the trust mapping, allow users to adopt it, then switch signing.
A subsequent release can retire the old key. This protocol does not have remote
root-key recovery or threshold signatures. If a signing key is compromised,
stop distribution and establish a trusted recovery channel; simply adding a key
beside the compromised key does not revoke it in already installed apps.

## Versions, tests and builds

Tags are exactly `vMAJOR.MINOR.PATCH`. Keep `pyproject.toml` and
`src/accessible_ha/__init__.py` in sync and update version-specific build tests.
Use Python **3.14.7**, as pinned in `.python-version`, for release builds.
Python 3.12 or newer remains supported for source development. Install the
constrained release dependencies:

```powershell
python -m pip install --upgrade -c requirements-release.txt "pip==26.2.1" setuptools certifi
python -m pip install -c requirements-release.txt -e ".[dev,audit]"
python -m pytest -q
python -m pip check
python -m pip_audit --skip-editable
python -m bandit -r src scripts -lll
```

Constraints pin the direct build/runtime/audit versions, not every transitive
package or wheel hash. Review dependency changes and save the resolved inventory
with each release. Vulnerability scans are advisory coverage, not a guarantee
against malicious or undisclosed dependency defects.

On Windows, run `python scripts/build-windows-app.py`; the output is
`dist/windows/accessible-ha/accessible-ha.exe`. On macOS, run
`python scripts/build-macos-app.py`; output is `dist/macos/accessible-ha.app`.
Mac builds fail if code signing or strict signature verification fails.
Build scripts include application notices and dependency license metadata,
including cryptography's Apache/BSD license texts.
They also copy the pinned CPython licence and third-party notices. Update those
files when changing `.python-version`, and inspect the final archives for native
dependency notices and any corresponding-source requirements.

Intel Mac builds compile `cryptography` with OpenSSL built in and save the wheel.
A tag build can only reuse one saved from `main`, and GitHub drops it after seven
days unused. To save one before releasing, run **CI** by hand on `main`.

GitHub **Release Builds** requires a version-matching tag whose commit is an
ancestor of `origin/main`. Manual dispatch must select that tag. It tests and
builds Windows x86_64 on `windows-2025`, Mac arm64 on `macos-15`, and Mac Intel
x86_64 on `macos-15-intel`. It verifies the
actual architecture, and uploads ZIPs plus an informational
`build-provenance.json` containing commit, platform, Python and dependency
versions, including the loaded wxPython/wxWidgets runtime. That JSON is not a cryptographic attestation. Workflow actions use
pinned commits, read-only repository permissions and no persisted checkout
credentials. CI and release builds run dependency advisories and a high-severity
Bandit gate. Release checks run before importing the Mac signing credentials.

Mac builds use these existing repository secrets:

- `MACOS_SIGNING_CERTIFICATE_P12_BASE64`
- `MACOS_SIGNING_CERTIFICATE_PASSWORD`

They contain the exported local signing identity and its export password. The
workflow imports them into a temporary keychain, masks its generated password,
and removes the keychain/P12 in an always-run cleanup step. They do not replace
the offline Ed25519 key. No Windows certificate or paid Apple account is needed.

## Review, sign and publish

1. Prepare and review a release commit on `main`, update documentation and run
   checks. Tag that exact commit after review.
2. Build both platforms through Release Builds. Download the artifacts for the
   specific successful run and verify their commit/platform records. Do not
   sign a ZIP merely because its filename looks correct. A compromised build
   process can create malicious software that a maintainer could accidentally
   authorize by signing it.
3. Inspect and launch each complete package, including screen-reader use,
   credential retrieval, HA actions and administration, shutdown and restart.
4. Keep these exact architecture-specific names; version belongs in the GitHub
   release tag and signed metadata, not in the ZIP filename:
   - `accessible-ha-Windows-x86_64.zip`
   - `accessible-ha-macOS-arm64.zip`
   - `accessible-ha-macOS-x86_64.zip`
5. On the trusted signing computer, with the checkout matching the tag, sign
   all packages together (replace `v0.2.3` with the actual release version):

```powershell
python scripts/sign-release.py --tag v0.2.3 --asset "Windows:x86_64:dist/accessible-ha-Windows-x86_64.zip" --asset "Darwin:arm64:dist/accessible-ha-macOS-arm64.zip" --asset "Darwin:x86_64:dist/accessible-ha-macOS-x86_64.zip" --output dist/accessible-ha-update.json
```

The script checks the native-vault key against the pinned public key, validates
ZIP layouts and archive safety, hashes each entire ZIP, signs the manifest, and
verifies its output using the client verifier. It never uploads files. It can
also sign a single-platform test build; production releases should include both
supported platforms. Do not sign before code signing/packaging or modify ZIPs
afterward.

   `scripts/sign-and-publish.ps1 -Tag vX.Y.Z -ExpectedCommit <hash>` does steps 5 and
   6 for a draft release: it checks the tag commit, downloads the three ZIPs, shows
   their hashes, then signs, uploads the manifest and publishes. It prompts for the
   key password itself.

6. Publish the reviewed ZIPs **and `accessible-ha-update.json`** on the same
   stable GitHub release. An unsigned release is not installable by the new
   updater, even if GitHub provides a matching digest. Keep a copy of the signed
   metadata and exact ZIPs with the release records.
7. Test from the previous protected packaged version, verifying restart,
   settings and token retrieval. Keep the previous working package for recovery.

Metadata expires after 90 days by default (`--valid-days` permits 1–90). Before
expiry, sign the same reviewed ZIPs again from the matching checkout and replace
only the manifest, or publish a newer release. Never disable expiry to work
around a stale manifest. The client also requires a version strictly newer than
its own and rejects wrong-platform or wrong-CPU assets. With no signed online
freshness service, a server can still suppress updates or replay a still-valid
newer signed release for an older client. This protocol does not prove that a
release is the latest available one.

## Linux

Release Builds also builds `accessible-ha-Linux-x86_64.tar.gz` on `ubuntu-22.04`, so the bundle runs on glibc 2.35 and later. PyPI has no wheel of wxPython for Linux, so the workflow builds one from source and caches it. The build removes the GTK, ATK, AT-SPI, GLib, audio and X libraries so the desktop's own are used, and a packaged-app HTTPS check and an `xvfb` smoke test run before the archive is kept.

Linux updates are manual in this release. The signed update manifest covers only the Windows and Mac packages, so `sign-and-publish.ps1` doesn't need to change: it leaves the Linux tarball on the draft release as it is. Download the artifact from the build run, check its commit record, and attach it to the release before publishing.

## Archive and installation contract

The Windows ZIP contains the complete `accessible-ha` folder and executable.
Create it with `Compress-Archive -Path dist/windows/accessible-ha -DestinationPath
dist/accessible-ha-Windows-x86_64.zip`. Mac ZIPs contain `accessible-ha.app` and
are made with `ditto -c -k --keepParent dist/macos/accessible-ha.app
dist/accessible-ha-macOS-arm64.zip` to retain bundle metadata and links.

The app authenticates metadata before closing and waits for its copied helper
to signal readiness. On macOS it checks the installed bundle and writable volume
first, with instructions for disk images, App Translocation or locked apps.
The helper authenticates metadata again before download and after the process wait. URLs are derived from the
fixed repository and signed tag/name. HTTPS and the explicit GitHub/CDN host
allowlist apply to every redirect. The signed size and SHA-256 must match before
extraction. Limits are 64 KiB metadata, 1 GiB compressed package, 4 GiB expanded
contents and 30,000 members. ZIP validation rejects traversal, Windows alternate
data streams/reserved names, case/Unicode aliases, special files, link cycles,
and writes through links. Mac link targets are resolved virtually before ditto;
strict native code-signature verification follows extraction.

Replacement is assembled beside the installation on the same volume. Windows
moves the installed files one at a time into `.accessible-ha-update-*/previous`
and the new ones into place, so the app folder can stay open in File Explorer.
`Backups`, `Config`, `Logs` and `Settings` are never moved, and links or junctions
are moved without being followed. A failure puts the old files back. A Windows
power loss part way through, or a failed rollback, needs manual recovery.

On macOS, native `ditto` copies preserve symlinks, extended attributes, ACLs and
quarantine metadata. The copied helper and staged replacement are signature-
verified, with bundle identity, version, minimum OS and executable architecture
checks. The helper then uses `renamex_np(RENAME_SWAP)` to exchange the installed
and staged bundles atomically, leaving the old bundle at
`.accessible-ha-update-*/previous.app`. A volume without atomic exchange support
is refused; there is no fallback that temporarily removes the installed Mac app.
The location contains the new staged bundle before a successful swap, so only
use `previous.app` as a recovery backup after checking the update log/version.

Mac preferences remain outside the signed app bundle. Restart uses LaunchServices
with an explicit new instance and fresh PyInstaller environment so the helper
cannot be mistaken for the updated app. Restart failures report the installation
path for reopening in Finder; they do not discard the installed update or backup.

The previous version is only kept until the app next starts, which deletes it.
Folders left by an update that failed before the swap go after one day. A
Windows swap that never finished (both `new` and `previous` present) is left
alone for manual recovery. Successful
temporary helpers are eligible for cleanup after one day; failed helpers are
retained for diagnosis. Logs are `Logs/Update.log` on Windows and
`~/Library/Logs/accessible-ha/Update.log` on macOS, where the user can write even
when the app is in `/Applications`. No administrator helper is installed, and
Gatekeeper/quarantine checks are not disabled. Review logs before sharing.

See [macOS updater verification](MACOS_UPDATER.md) for tests, troubleshooting and
remaining native validation work.

Release and CI workflows use Python **3.14.7**, pinned in `.python-version`.
The release guard rejects any other interpreter before signing credentials are
imported. Update that pin when adopting a tested newer patch. The GitHub Actions
Python 3.12 security-patch artifacts are Linux-only; requesting the latest 3.12
on Windows/Mac selected 3.12.10. Version 0.2.3 uses a maintained binary runtime
on all supported release platforms. Provenance records the actual interpreter.
