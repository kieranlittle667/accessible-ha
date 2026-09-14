# Security audit — 14 September 2026

> A subsequent [macOS updater pass](MACOS_UPDATER.md) adds native metadata-preserving
> copies, atomic bundle exchange, helper readiness and restart handling. Its test
> results supplement the original security evidence below.

> Release follow-up: the Intel packaged startup check blocked publication of
> v0.2.1 due to an OpenSSL conflict. Version 0.2.2 includes the static-link fix;
> see [macOS packaging evidence](MACOS_UPDATER.md#intel-packaging-regression-found-during-release).

## Result and scope

This review hardened the application and release process for version **0.2.1**.
The most serious issue was the updater's reliance on a URL and checksum from the
same unsigned GitHub response. That allowed an attacker controlling update
metadata and delivery to replace both. Updates now require an Ed25519 signature
whose public key is pinned in the installed application, plus a signed package
size and SHA-256 hash. Both Windows and macOS use the same verifier. No paid
certificate or developer account is required for that protection.

This was a source review and adversarial test pass over the Python application,
credentials, REST/WebSocket/OAuth boundaries, native GUI entry points, updater,
ZIP handling, build scripts, workflows, dependencies and documentation. It also
included a pattern scan of reachable local Git history. It was not independent
penetration testing, native-binary reverse engineering, an audit of Home
Assistant itself, or certification that all vulnerabilities have been found.
The existing dirty worktree was preserved; this report describes changes added
after the [general application audit](AUDIT_2026-09-14.md).

## Findings and remediation

| Severity | Finding | Change and evidence |
| --- | --- | --- |
| High | The old updater trusted mutable download URL and digest metadata; HTTPS alone did not establish release authorization. | `security/update_manifest.py` verifies exact payload bytes using PyCA cryptography Ed25519 and a pinned public key. Signed metadata binds repository, schema, canonical tag, platform/CPU, exact filename, size, hash and validity period. Tampered payloads/signatures, unknown keys and unsigned legacy envelopes fail before download/install. |
| High | The update helper accepted arbitrary URL, checksum, restart program and destination CLI flags. | Those flags were removed. The frozen helper derives its request files from its private temporary location, re-verifies signed metadata, validates the existing application target and derives the executable to restart. Source-mode or legacy CLI invocation cannot enter this installation path. This is not a defense against malware already running as the same OS user. |
| High | Mac archives were checked for escaping symlinks only after native extraction. Windows path aliases and stream names were not comprehensively rejected. | Pre-extraction validation rejects traversal, absolute/drive paths, Windows streams/reserved names, duplicate/case/Unicode aliases, special/encrypted entries, writes through links, escaping link chains and cycles. Valid Mac framework links remain supported. Tests construct malicious ZIPs and prove rejection before destination creation. |
| High | WebSocket connection redirects could change the endpoint receiving the HA token. The unused OAuth exchange also allowed redirects. | WebSocket `redirect_limit=0` and a no-redirect OAuth opener prevent forwarding credentials to a redirected endpoint. REST already had a no-redirect boundary from the general audit. |
| Medium | Unbounded downloaded/archive data could exhaust memory/disk; repeated WebSocket fragments/control traffic could bypass the intended request timeout. | Signed size enforcement, metadata/package/member/expanded-size limits, and streaming download deadlines were added. WebSocket reads enforce a byte/deadline budget while the library assembles frames, with tests for whole and fragmented messages. REST/OAuth parsing has size limits. |
| Medium | Update replacement used a potentially cross-volume move; failure could leave a partial backup. Preserved data could traverse links/junctions. | The replacement is assembled on the target volume. Windows uses two renames; the subsequent Mac pass uses a single atomic exchange. Preserved user data rejects symlinks/junctions. Swap-failure tests restore the previous executable and settings. Recovery backups remain intact. A Windows power loss between renames still requires manual recovery. |
| Medium | Updates lacked explicit rollback, platform/CPU and metadata validity checks. | Only strictly newer canonical stable versions for the installed platform/CPU are accepted. Metadata expires within 90 days and cannot be issued more than five minutes in the future. These are bounded replay controls, not a complete freshness protocol. |
| Medium | Release-supplied browser URLs could invoke an unexpected OS protocol handler. | Release page links are generated from the fixed repository and validated numeric tag, ignoring supplied `html_url`. All download redirect hops require HTTPS and an explicit GitHub/CDN host allowlist. |
| Medium | OAuth callbacks did not verify their destination or duplicate query parameters; authenticated errors could be replayed. | Exact callback destination, unique fields, constant-time state comparison and one-use state are enforced. Error messages do not echo server-supplied content. OAuth remains outside the active login UI. |
| Low | Backend/server exception text could echo tokens into user-facing errors. The general keyring selector could choose a third-party plaintext backend. | Windows/macOS now explicitly instantiate their native credential backends. Vault errors use fixed text and WebSocket errors redact the current token. |
| Low | Python's broad `is_private` classification admitted reserved/documentation addresses to local HTTP opt-in. | The opt-in now uses explicit private, loopback and link-local IP ranges; empty URL user-info is also rejected. HTTPS remains the default. Local HTTP is still intentionally unencrypted. |
| Medium (operational) | Release CI persisted checkout credentials, retained Mac signing material for the runner lifetime, and lacked tag/architecture checks. | Credentials are not persisted; read-only permissions remain. A tag/version/main-ancestry guard runs before importing signing secrets; architecture is checked. Mac strict signature verification and always-run keychain/P12 cleanup were added. Ed25519 signing remains local, outside Actions. |

## Signing status

The Ed25519 release key was created in the maintainer's Windows Credential
Manager; no private key was written to this repository, printed, or uploaded to
GitHub. Public fingerprint:

```text
ba4d1299f2ad8655f0cc9fa18919a222fcfcbc2977ef0cd037057228142845e9
```

`scripts/sign-release.py` signs inspected Windows/Mac ZIPs together into
`accessible-ha-update.json`, checks the vault key against the pinned key, and
verifies its own output through the client verifier. It supports password-
encrypted backup/import without exposing the password on the command line.
Tests use newly generated ephemeral keys; none are production trust roots.

The existing GitHub secret names were confirmed:
`MACOS_SIGNING_CERTIFICATE_P12_BASE64` and
`MACOS_SIGNING_CERTIFICATE_PASSWORD`. Their values were not inspected. Per the
maintainer, this is a free local Keychain signing identity, not paid Developer
ID. The build preserves this mechanism and verifies the resulting bundle.
Windows has no Authenticode certificate. Signature-enforced updates work without
either paid credential; Gatekeeper/SmartScreen reputation prompts can remain.

## Verification evidence

- **302 tests plus 3 subtests passed** on Windows/Python 3.12, including existing
  functional/accessibility tests and 81 additional security tests since the
  general audit. The cryptographic tests perform real signing and verification,
  including a signer/client round trip for both Windows and Mac metadata.
- The Windows frozen app was built with PyInstaller and cryptography included.
  The final package is accompanied by a production-key-signed update manifest.
  Its pinned public-key fingerprint was checked inside the frozen executable,
  and its hidden demo process stayed running during a five-second startup smoke
  check. This did not verify screen-reader interaction or a live HA connection.
  A test signature is never substituted into a distributed build.
- `pip check`: no broken requirements. `pip-audit` 2.10.1 reported **no known
  vulnerabilities** in the inspected Windows environment (54 dependency
  entries, including audit tools) and a separate advisory-only check of
  `pyobjc-core`/`pyobjc-framework-Cocoa` 12.2.2. Advisory coverage is not proof of
  absence; the Mac wheels were not executed on this Windows machine.
- Bandit 1.9.4 found **no high-severity findings**. The one medium finding is a
  false positive interpreting the native confirmation text `Delete ... from
  ...?` in `gui/administration.py` as SQL; there is no database query. Low
  findings were reviewed: subprocess calls use argument lists and checked or
  fixed programs; Git lookup is a developer-side tool; strings flagged as
  passwords are an account prefix/empty default; speech/updater fallbacks are
  intentional. Static findings were not globally suppressed to create a clean
  report. CI now runs a high-severity gate and dependency advisories.
- A targeted secret-pattern scan inspected **149 historical text blobs** across
  reachable local refs plus current source. It found no private-key headers,
  GitHub token patterns, AWS IDs, JWTs or long assigned-secret patterns.
  **Two binary/large blobs were skipped**. This is a bounded pattern scan,
  not exhaustive secret detection or scanning of unreachable/remote-only
  objects, GitHub secret values, external service logs or native binaries.
- GitHub read-only checks found a private repository, unprotected `main`, no
  configured release environments, and unavailable/null security-feature status.
  Repository visibility, access controls and published assets were not changed.

## Remaining operational limits

1. **Bootstrap:** previous builds have no signature enforcement. The first
   protected app must be installed through a trusted, independently verified
   channel. The old updater cannot securely bootstrap itself solely from the
   same potentially compromised release feed.
2. **Publishing:** the repository is private, so anonymous in-app GitHub
   checks return 404. Release publication does not change that limitation.
   No credential is embedded, paid service required, or old release
   retroactively signed. Inspect the release PR and Actions runs for publishing
   and platform validation performed after this local audit.
3. **Key custody:** export an encrypted recovery backup from the native vault.
   Protect the maintainer machine and inspect build provenance before signing.
   An attacker controlling the signing machine/key, trusted checkout or build
   dependencies may still produce authorized malicious software. This audit did
   not move the private key into CI or implement remote revocation/recovery.
4. **Freshness:** this is a small single-maintainer signed-manifest protocol,
   not TUF. There are no threshold signatures, signed online timestamp/snapshot
   roles or persisted highest-seen release state. The server can hide updates
   or replay a still-valid signed version newer than an old client. Expiration
   limits acceptance but requires an accurate local clock. Renew the manifest
   before 90 days or publish a newer release.
5. **Recovery:** on Windows, a power loss between directory renames can leave the app in its
   adjacent `previous` backup. Failed helpers/backups can contain private local
   files and are retained for manual recovery. Automatic rollback is tested for
   ordinary rename failure, not every disk/antivirus/power-loss scenario.
6. **Platform testing:** live Mac signing/notarization/Gatekeeper behavior,
   native ditto extraction, a real previous-version update on both platforms,
   and live-HA adversarial integration were not exercised here. Cross-platform
   metadata and archive validation were tested; they do not replace Mac tests.
7. **Supply chain:** dependency constraints are not a fully hashed transitive
   lock. Review future dependency/action changes and use the new CI checks.
   Repository branch review/protection remains a hosting configuration task,
   subject to what is available on the account's plan. No purchase is assumed.
8. **Local HTTP:** users can explicitly choose local HTTP, which exposes their
   token and data to hostile local networks/DNS. It cannot be made interception-
   resistant without TLS. The app provides no bypass for invalid TLS certificates.

## Reference material

- [PyCA Ed25519 documentation](https://cryptography.io/en/stable/hazmat/primitives/asymmetric/ed25519/)
  describes the signing/verification primitive used here.
- [The Update Framework specification](https://theupdateframework.github.io/specification/latest/)
  describes stronger multi-role trust/freshness/rollback designs; this project
  does not claim TUF conformance.
- [Apple Developer ID](https://developer.apple.com/developer-id/) and
  [Microsoft SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool)
  describe OS distribution signing, which is separate from this update protocol.
- [GitHub-hosted runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
  documents the chosen CPU/runner labels and GitHub release CDN hostname.

For exact release commands, trust-root rotation, manifest renewal and recovery,
use [RELEASING.md](RELEASING.md). Report potential vulnerabilities privately via
[SECURITY.md](../SECURITY.md).
