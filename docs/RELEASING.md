# Building and releasing

- [Signing keys](#signing-keys)
- [Versions, tests and builds](#versions-tests-and-builds)
- [Mac signing and notarisation](#mac-signing-and-notarisation)
- [Review, sign and publish](#review-sign-and-publish)
- [Linux](#linux)
- [Archive and installation checks](#archive-and-installation-checks)

Windows and Mac updates require a signed Ed25519 manifest. Mac releases from
0.4.7 also use Developer ID and Apple notarisation. Windows builds
don't have an Authenticode signature.

## Signing keys

Keep the following keys separate.

- The Developer ID Application identity signs Mac apps for distribution outside
  the Mac App Store. Back up the certificate and its private key in an encrypted
  PKCS#12 file. Store its password separately.
- The Ed25519 key signs the final package hashes. Keep it out of GitHub Actions.

The Ed25519 key lives in Windows Credential Manager under the service
`accessible-ha-release-signing` and account `ed25519-v1`. The signing script
also supports macOS Keychain. The public key is in
`src/accessible_ha/security/update_keys.py`. Its SHA-256 fingerprint is
`ba4d1299f2ad8655f0cc9fa18919a222fcfcbc2977ef0cd037057228142845e9`.

Review the signing script and its dependencies before running them. Software
running under the same account can access the credential vault. Back up the
key to separate secure storage outside the repository.

```powershell
python scripts/sign-release.py --export-key "E:\Secure Backups\accessible-ha-release-key.pem"
```

The script asks for an encryption password. Store it separately. Restore with
`--import-key PATH` on a trusted computer. The script checks the key against
the public key in the checkout and refuses to overwrite an existing key.
Don't run `--init-key` during a release or recovery.

For a planned rotation, release the new public key in a build signed with the
old key. Allow time for people to update before switching. If the private key
is compromised or lost without a backup, stop distributing updates and arrange
a verified manual installation. An existing installation can't learn about a
revoked key just because the public key in the repository changed.

## Versions, tests and builds

Tags are exactly `vMAJOR.MINOR.PATCH`. Keep `pyproject.toml` and
`src/accessible_ha/__init__.py` in sync and update version-specific build tests.
Use Python **3.14.7**, as pinned in `.python-version`, for release builds.
Python 3.12 or newer remains supported for source development. Install the
constrained release dependencies and run the checks below.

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

On Windows, `python scripts/build-windows-app.py` creates
`dist/windows/accessible-ha/accessible-ha.exe`. Both Mac builds create
`dist/macos/accessible-ha.app` and require strict signature verification.

- On Apple silicon, run `python scripts/build-macos-app.py` for the `arm64` ZIP.
- On an Intel Mac, use universal2 Python. First [link OpenSSL statically into
  cryptography](MACOS_UPDATER.md#intel-packaging-regression-found-during-release).
  Then run `python scripts/build-macos-app.py --universal` for the `x86_64` ZIP.
  The script combines matching Intel and Apple silicon dependencies and checks
  both architectures in every bundled Mach-O file.

Build scripts include application notices and dependency licence metadata,
including cryptography's Apache/BSD licence texts.
They also copy the pinned CPython licence and third-party notices. Update those
files when changing `.python-version`, and inspect the final archives for native
dependency notices and any corresponding-source requirements.

## Mac signing and notarisation

Configure the following GitHub environments. Restrict deployments to `main`,
protect that branch and require a reviewer for each environment. Check who can
approve the jobs. Don't bypass a required review.

| Environment | Variables | Secrets |
| --- | --- | --- |
| `macos-signing` | `APPLE_TEAM_ID`, `DEVELOPER_ID_SHA1` | `DEVELOPER_ID_P12_BASE64`, `DEVELOPER_ID_P12_PASSWORD` |
| `macos-notarisation` | `APPLE_TEAM_ID` | `NOTARY_APPLE_ID`, `NOTARY_APP_PASSWORD` |

Use `2C88QC6Q3G` for the team and the 40-character uppercase SHA-1 fingerprint
of the runner's Developer ID Application identity. Use the encrypted PKCS#12
export and its password for the signing secrets. For notarisation use an
app-specific password. Keep a secure backup of the original local certificate
for recovery. New releases only use Developer ID.

For a local Developer ID build, set `APPLE_TEAM_ID` and
`MACOS_CODESIGN_IDENTITY` on the Mac. Use the full identity name or its
fingerprint from `security find-identity -v -p codesigning`. Use the build
command for your Mac above or sign an existing, reviewed bundle with the
following command. Signing requests secure timestamps from Apple.
It doesn't submit the app for notarisation.

```sh
/usr/bin/python3 -I -S scripts/build-macos-app.py --sign-only dist/macos/accessible-ha.app
```

1. Review the release commit on `main` and tag that exact commit. Use
   **Release Builds** for the Windows and Linux packages. Its release check
   requires a matching version tag and a commit on `main`.
2. Run `developer-id.yml` manually on `main`. Check the workflow commit
   against the tag. Stop if they differ. Review the source, dependencies,
   build results and input packages before approving `macos-signing`.
3. For each processor, check the signed ZIP and its SHA-256 digest in the run
   summary. Approval of `macos-notarisation` sends that file to Apple's notary
   service. Approve only after reviewing that exact file and destination.
4. Download the final ZIPs from `notarised-arm64` and `notarised-x86_64`
   in that same run. Both the submission and final ZIP use the same name.
   Stapling changes the app. Record the SHA-256 of each **final ZIP** from
   the run summary, separate from the submission digest and the GitHub
   artefact wrapper.
5. Extract each Developer ID ZIP with `ditto` and check the app on a Mac.
   Check the team, hardened runtime and architectures. The `arm64` ZIP must
   contain only `arm64`. The `x86_64` ZIP must contain both `x86_64` and
   `arm64` with `LSRequiresNativeExecution` set to true in `Contents/Info.plist`.
   Launch both downloads on Apple silicon and the universal one on Intel.
   Check shutdown and the [update paths](MACOS_UPDATER.md#testing-a-release).
   Keep the commit, run IDs, package digests and actual test results.

```sh
lipo -archs accessible-ha.app/Contents/MacOS/accessible-ha
codesign --verify --deep --strict --all-architectures accessible-ha.app
codesign --display --verbose=4 accessible-ha.app
xcrun stapler validate accessible-ha.app
spctl --assess --type execute --verbose=4 accessible-ha.app
```

## Review, sign and publish

1. Prepare the release notes and review the files with their exact GitHub
   destination before attaching them to the draft. Keep the Linux tarball
   and these three ZIPs on the same draft.

   - `accessible-ha-Windows-x86_64.zip`
   - `accessible-ha-macOS-arm64.zip`
   - `accessible-ha-macOS-x86_64.zip`

2. On the trusted Windows signing computer, run the helper with the reviewed
   40-character commit and both 64-character SHA-256 hashes of the final
   notarised ZIPs. It needs Git, GitHub CLI signed in to github.com and the
   Python 3.14 launcher. Replace the placeholders before running it.

```powershell
.\scripts\sign-and-publish.ps1 -Tag v0.4.7 -ExpectedCommit <commit> -Arm64SHA256 <arm64-hash> -IntelSHA256 <intel-hash>
```

3. Compare all package digests against the reviewed build outputs. The helper
   checks the remote tag, draft and hashes, then asks for approval to sign
   locally. It writes `accessible-ha-update.json` in a new folder under `C:\git`.
4. Review the manifest and the draft destination. Approve the upload separately.
   The helper refuses to overwrite an existing manifest.
5. Check the final title, release notes, tag, destination and every attachment
   before approving publication as the latest stable release. A change to the
   draft, inputs or tag requires another review. Keep the packages and manifest
   with the release records.

### Signing the manifest offline

For local signing only, place the three reviewed ZIPs in `dist`. Run this
command from the checkout matching the tag. Change the version as needed.

```powershell
python scripts/sign-release.py --tag v0.4.7 --asset Windows:x86_64:dist/accessible-ha-Windows-x86_64.zip --asset Darwin:arm64:dist/accessible-ha-macOS-arm64.zip --asset Darwin:x86_64:dist/accessible-ha-macOS-x86_64.zip --output dist/accessible-ha-update.json
```

The script checks the archive layout, hashes each ZIP, signs the manifest
and checks it with the client verifier. It doesn't check notarisation or
upload anything. Don't modify the ZIPs afterwards.

The manifest expires after 90 days by default. `--valid-days` accepts 1 to 90.
Before expiry, publish a newer release or renew the manifest for the exact
same reviewed files with fresh approval. The helper won't overwrite it.
Clients reject expired metadata and equal or older versions. An untrusted
server can still hide a release or replay a valid newer signed version.

## Linux

**Release Builds** produces `accessible-ha-Linux-x86_64.tar.gz`. Linux updates
are manual. Verify the build commit and tarball before attaching it to the
draft. The PowerShell helper includes it in the draft review and leaves it
outside the signed manifest.

## Archive and installation checks

The Windows ZIP contains the complete `accessible-ha` folder. Mac ZIPs contain
`accessible-ha.app`. Use `ditto -c -k --keepParent` to preserve Mac metadata
and framework links.

The updater uses the fixed public repository and permits only approved HTTPS
download hosts. Don't embed a GitHub token in the app. It verifies the Ed25519
signature, tag, expiry, asset name, size and SHA-256 before extraction. The
limits are 64 KiB per manifest, 1 GiB per ZIP, 4 GiB expanded and 30,000
members. Archive checks reject unsafe paths, alias collisions and unsafe links.
For versions before 0.2.3, install a current trusted release manually.

Replacement is assembled beside the installation on the same volume. Windows
moves the installed files one at a time into `.accessible-ha-update-*/previous`
and the new ones into place, so the app folder can stay open in File Explorer.
`Backups`, `Config`, `Logs` and `Settings` are never moved, and links or junctions
are moved without being followed. A failure puts the old files back. A Windows
power loss part way through, or a failed rollback, needs manual recovery.

On Windows, the copied helper verifies the manifest again before download
and after the app closes. Check `Logs/Update.log` if an update fails. Keep
unfinished transactions for manual recovery.

On macOS the running app verifies the downloaded and staged bundles before
quitting. The updater keeps the previous copy until macOS accepts the launch.
If replacement or launch fails, it tries to restore and reopen the previous
app. See [Mac recovery instructions](MACOS_UPDATER.md#troubleshooting).
