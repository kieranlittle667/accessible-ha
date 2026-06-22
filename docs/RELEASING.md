# Building and releasing

This note is for maintainers creating testable or distributable builds. It
does not replace the quick build instructions in the [README](../README.md).

## Local builds

Install the development dependencies, run the tests, then build on the target
platform:

```bash
python -m pytest -q
```

```powershell
# Windows
python scripts/build-windows-app.py
```

```bash
# macOS
python scripts/build-macos-app.py
```

The Windows app folder is
`dist/windows/Accessible Home Assistant`; its executable is `Accessible Home
Assistant.exe`. The macOS bundle is `dist/macos/Accessible Home Assistant.app`.
Always launch the local artifact at least once before sharing it, and verify
that the intended screen reader can reach the app and speak an action result.

## macOS local signing

The macOS build uses `Accessible HA Local Code Signing` by default. This lets
macOS recognise repeated local builds as the same application. To use another
identity, set `MACOS_CODESIGN_IDENTITY` before running the build script. Set
it to `-` only when an ad-hoc-signed build is intentional.

To create a free identity for local testing:

1. Open **Keychain Access** and choose **Certificate Assistant > Create a
   Certificate**.
2. Name it `Accessible HA Local Code Signing`.
3. Choose **Self Signed Root** as the identity type and **Code Signing** as
   the certificate type.
4. Create it in the login keychain and set it to **Always Trust** for Code
   Signing.

Then build with:

```bash
MACOS_CODESIGN_IDENTITY="Accessible HA Local Code Signing" python scripts/build-macos-app.py
```

This is suitable for stable local testing. It is not notarization and does not
require an Apple Developer account.

## GitHub Actions release artifacts

The `Release Builds` workflow runs for tags beginning with `v` and on manual
dispatch. It tests and packages both platforms, producing:

- `Accessible Home Assistant-Windows.zip`
- `Accessible Home Assistant-macOS.zip`

The macOS job requires these repository Actions secrets:

- `MACOS_SIGNING_CERTIFICATE_P12_BASE64`: Base64-encoded `.p12` export of the
  signing identity, including its private key.
- `MACOS_SIGNING_CERTIFICATE_PASSWORD`: password selected when exporting the
  `.p12`.

Export the identity from Keychain Access and encode it without line wrapping:

```bash
base64 < "Accessible HA Local Code Signing.p12" | tr -d '\n'
```

Keep the `.p12` and password private: together they can sign a build as this
application. The workflow imports the identity into a temporary runner
keychain and discards that keychain when the runner finishes.

## Release checklist

1. Confirm the version in `pyproject.toml` and the release notes are ready.
2. Run the test suite on the intended commit.
3. Create and push the version tag.
4. Check both workflow jobs and download their artifacts.
5. On Windows and macOS, open the artifacts, connect to a safe test instance,
   and verify basic navigation, an entity action, status announcements and
   screen-reader access.
6. Only then publish or share the artifacts.
