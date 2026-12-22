# Public-release audit — 30 September 2026

> Update, 22 December 2026: the repository is now public. The Windows downloads
> for 0.1.0 to 0.1.8, which included `Tolk.dll` and `nvdaControllerClient64.dll`,
> have been removed. Both files are still in the Git history.

## Is it ready?

Not quite. The current source has no new confirmed high-severity security
finding from this review, but I wouldn't make the whole repo and its downloads
public yet. There are still old binary notices to sort out, GitHub settings to
enable, and hands-on Mac checks to complete. A clean scanner result doesn't
cover those things.

The review started from `cd0791804f64c906217f889f8fb12424361fd803` on `main`
(version 0.2.3). Work was done in a fresh checkout so the older audit snapshots
and household diagnostics in the surrounding workspace couldn't accidentally
be included. Nothing changed repository visibility, rewrote history, replaced
release assets, or accessed the production signing key.

## What was checked

The review covered the tracked application, tests, package builders, release
signer, workflows, dependencies and docs. Manual review concentrated on tokens
and vault access, HTTP/WebSocket/OAuth boundaries, update authentication,
archive extraction, replacement and recovery, subprocess arguments, GUI network
entry points, permissions and release provenance. All 35 commits reachable from
the fetched branches and tags were scanned for recognised secrets.

This wasn't an audit of Home Assistant, every dependency's source, native
binaries, unreachable Git objects, or private GitHub attachments and service
logs. It wasn't independent penetration testing. No live household actions were
run. Published ZIPs were inspected and authenticated, not executed on a Mac.

## Findings and changes

| Finding | Result |
| --- | --- |
| Plain R refreshes on the Mac. | Fixed. `Cmd+R` isn't recognised by wx's accelerator parser and becomes an unmodified R. The menu now uses wx's portable `Ctrl+R` spelling, which maps to Command on macOS. The regression test checks the actual parsed modifier/key, and another checks R type-ahead in both lists. |
| The previous test checked the shortcut label but not its behaviour. | Replaced the label assertion with a parsed accelerator assertion. The old label could pass while the shortcut was broken. |
| Release jobs didn't repeat the dependency/security gates. | Both platform release jobs now run `pip check`, `pip-audit` and the high-severity Bandit gate, before importing Mac signing credentials. This also checks dependency resolutions made after the PR's CI run. |
| Published v0.2.3 Windows ZIP has no CPython licence file. Some transitive dependency notices weren't collected. | Both builders now copy CPython's licence and third-party notices from the pinned 3.14.7 source. Keyring metadata is collected recursively; Windows includes pywin32-ctypes and Mac includes PyObjC core via Cocoa's dependencies. The new local Windows package contains the added notices. Existing published archives are unchanged. |
| README and release instructions still say to build with Python 3.12. SECURITY.md dates published signed updates to 0.2.1. | Corrected: releases use 3.14.7; source development supports 3.12+. The first published signature-enforcing release is 0.2.3. The README was shortened and rewritten in plain language. |
| The wxWidgets version wasn't explicit in build provenance. | `wx_runtime` now records `wx.version()`. The dependency is already wxPython 4.3.1 / wxWidgets 3.3.3, the latest wxPython and wxWidgets development releases checked today. No version bump was needed. |
| Repeated Mac Local Network prompts. | Documented accurately in [Mac permissions](MACOS_PERMISSIONS.md). The app already has a fixed bundle ID, purpose string, consistent local signer and recent PyInstaller UUID handling. Apple's documented reliable identity tracking needs an Apple-issued signature. This Windows review cannot establish the cause on the affected Mac or claim the repeated prompt is fixed. |
| No verified private vulnerability reporting route. | SECURITY.md now names the maintainer's chosen route: GitHub private vulnerability reporting, to be enabled and checked when the repo becomes public. Removed the claim that a contact method exists on the GitHub profile. |

## Security boundaries retained

- Tokens use native Windows Credential Manager or Mac Keychain. Tests use
  mocked vaults and temporary update keys. No production key was read or rotated.
- Authenticated REST, WebSocket and OAuth requests reject redirects. TLS
  verification remains enabled. Local HTTP requires consent and is still
  vulnerable to network interception or malicious local name resolution.
- Update verification binds the pinned Ed25519 key, repository, version,
  platform, architecture, asset name, size, hash and expiry. Signature checks
  happen before installation and are repeated by the helper. There is no
  unsigned fallback or remotely supplied verification key.
- Archive checks reject traversal, path aliases, unsafe links, special files,
  oversized archives and writes through archive-created links. Mac bundles are
  checked with native tools after extraction; Windows data preservation rejects
  links and junctions.
- The updater runs as the user, not as an administrator. It retains a recovery
  copy. Same-user malware, compromised dependencies or signing machines remain
  outside its protection. Windows still has a power-loss window between its two
  directory renames; the Mac uses an atomic bundle exchange.
- The signed feed limits replay but doesn't prove that the server has shown the
  newest release. Metadata expires after at most 90 days and needs renewal.

## Evidence from this pass

- Local environment: Windows, Python 3.12.14, wxPython 4.3.1, wxWidgets 3.3.3.
  This is a source-development validation, not the pinned 3.14.7 release build.
- `pytest`: **324 passed, 2 skipped, 5 subtests passed**. The skips require
  native macOS. The added checks passed with the changed shortcut.
- `pip check`: no broken requirements.
- `pip-audit` 2.10.1: no known vulnerabilities in the final Windows environment
  (54 inventory entries, including the skipped editable project) or the separate
  advisory check of PyObjC core/Cocoa 12.2.2. The initial virtual environment
  inherited pip 25.0.1 and was flagged; upgrading to the CI pin, pip 26.2.1,
  cleared it. This was local tooling, not a newly found shipped app dependency.
- Bandit 1.9.4: zero high, one medium and 27 low findings. The medium is B608
  on a delete-confirmation label, with no SQL execution. Low findings are fixed
  subprocess calls, intentional speech/error fallbacks and non-secret defaults.
  They were reviewed without global suppression.
- Gitleaks 8.30.1, checksum-verified official Windows binary: no recognised
  secrets in all 35 reachable commits, or a separate export of tracked HEAD
  files. A broad directory run also scanned the virtual environment and flagged
  third-party licence data; that was not used as the repository result. Secret
  scanners can't prove the absence of household details or unknown token formats.
- Published v0.2.3: all three ZIPs matched the production-key-signed manifest's
  size and SHA-256 and passed archive validation. The manifest was valid at
  review time. All three carry wxPython 4.3.1 metadata; the Windows ZIP contains
  wxWidgets 3.3.3 DLLs. The trust anchor came from the reviewed checkout.
- The changed Windows package built successfully and its demo process stayed
  running for the eight-second smoke check. CPython and the added transitive
  dependency notices were present. This does not test real screen-reader speech.
- GitHub inspection: repository still private; private vulnerability endpoint
  returned 404; branch-protection endpoint returned a plan/visibility restriction;
  no release environments. No settings were changed. These responses don't
  establish which security features will be available after publication.

## Before making it public

1. **Resolve historical binary distribution.** Git history still contains
   `resources/Tolk.dll` and `resources/nvdaControllerClient64.dll`. Older releases
   predate the notice work and secure updater. Check their notices, provenance
   and any corresponding-source requirements. Choose whether to supplement old
   distributions or prepare a separately reviewed publication/history cleanup.
   Don't silently rewrite history or delete releases. The new packaging changes
   don't fix files already published on GitHub.
2. **Review the final native dependency inventory.** CPython and wheel metadata
   collection have been improved, but a scanner isn't a licence-compliance
   review of every bundled native component. Check the exact release archives,
   including OpenSSL, wxWidgets and speech libraries, before signing them.
3. **Complete Mac checks.** Run CI on Apple Silicon and Intel, then test actual
   VoiceOver list navigation, plain R, Cmd+R, Keychain access, repeated launches,
   Local Network permission and an update from a protected previous release.
   Capture whether permission repeats on the same build or only after updating.
4. **Set up the public repo.** Enable GitHub private vulnerability reporting and
   confirm the reporting link works. Configure available branch protection/rules
   to require review and Windows/both Mac checks. Review secret scanning, push
   protection and dependency alerts after the visibility change. If adopting a
   protected release environment, attach it to the release jobs as well as
   creating it in GitHub.
5. **Build a new reviewed release.** Bump the version, run the release workflow,
   inspect the exact artifacts and provenance, sign locally, and publish the
   ZIPs and manifest together. Keep older unsigned-updater builds clearly marked
   as unsupported. Verify anonymous update access once the feed is public.

The code and documentation changes are ready for review. Public release is
still conditional on the items above; this report isn't a clean bill of health
for every historical download.
