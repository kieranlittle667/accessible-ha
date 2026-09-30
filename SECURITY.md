# Security policy

## Supported versions

Security fixes are provided for the latest published version of accessible-ha.
Users should update to the newest release before reporting a problem that may
already have been fixed.

## Reporting a vulnerability

Please do not open a public issue for a suspected vulnerability or include
Home Assistant tokens, server addresses, logs, or household data in a report.

Once the repo is public, use GitHub's **Report a vulnerability** link on its
**Security** tab. GitHub private vulnerability reporting is the chosen reporting
route and must be enabled and checked as part of making the repo public. The
repo is still private as of 30 September 2026, so this route isn't available
to the public yet. Please don't put a vulnerability in a public issue.

Include the affected version and platform, reproduction steps, impact, and any
suggested remediation. Remove secrets and personal data from screenshots and
logs. The maintainer will acknowledge a report as soon as practical and will
coordinate disclosure after a fix is available.

## Security boundaries

Published version 0.2.3 and later require signed update metadata and exact package hashes
on Windows and macOS. The private Ed25519 key stays in the maintainer's native
credential vault, outside GitHub. There is no unsigned-install override. This
protects update authenticity against a changed feed, URL or package, assuming
the installed app/key and maintainer signing computer are trusted. It does not
make old installations safe, guarantee build integrity or prove that the feed
contains the latest release. Expiry requires a reasonably accurate local clock.
See [RELEASING.md](docs/RELEASING.md) for bootstrap, signing, rotation and recovery.

The free Mac code-signing identity is self-signed and unnotarized. Windows has
no Authenticode identity. OS reputation/Gatekeeper prompts can therefore remain;
they are separate from mandatory update signature verification.

Home Assistant credentials use the native Windows/macOS vault. REST, OAuth token
exchange and WebSocket authentication do not follow redirects. HTTPS is the
default; explicitly permitted local HTTP still exposes credentials and household
data to a hostile local network or malicious DNS. Use a direct trusted HTTPS
endpoint when protection from network interception is needed. The client grants
no additional HA privileges: the server must enforce the token's permissions.

This is a desktop application running with its user's filesystem permissions,
not a sandbox against malware or another process running as the same user.
Native library vulnerabilities, a compromised dependency/build system, signing
key theft and malicious authorized HA actions remain relevant threats.

The [30 September release audit](docs/SECURITY_AUDIT_2026-09-30.md) records the
latest checks and remaining release work. The
[earlier audit](docs/SECURITY_AUDIT_2026-09-14.md) covers the signed-updater changes.
These are code review and test reports, not independent certification or a
promise of zero bugs.
