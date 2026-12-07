"""Certificate authority bundles for the packaged macOS and Linux apps."""

from __future__ import annotations

import os
from pathlib import Path
import ssl
import sys

_patched = False

# Where Linux distributions keep the system CA bundle. The packaged app's own OpenSSL
# looks in the build machine's layout, which is not the same everywhere.
SYSTEM_CA_FILES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch, Alpine
    "/etc/pki/tls/certs/ca-bundle.crt",  # Fedora, RHEL
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",
    "/etc/ca-certificates/extracted/tls-ca-bundle.pem",
)


def bundled_ca_file() -> str | None:
    """Path of the CA bundle to trust in the packaged app, if one can be found.

    On Linux the system bundle comes first, so certificates the user or an
    administrator has added are honoured. Otherwise certifi's copy is used.
    """
    candidates: list[Path] = []
    if sys.platform == "linux":
        candidates.extend(Path(name) for name in SYSTEM_CA_FILES)
    try:
        import certifi

        candidates.append(Path(certifi.where()))
    except Exception:  # missing module or resource: fall back to the files themselves
        pass
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / "certifi" / "cacert.pem")
    if sys.platform == "darwin":
        candidates.append(Path(sys.executable).resolve().parents[1] / "Resources" / "certifi" / "cacert.pem")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def use_bundled_certificates() -> None:
    """Make every TLS context in the packaged macOS and Linux apps load a CA bundle.

    The bundled Python has no system certificate directory on macOS, and on Linux
    it may look where another distribution keeps its certificates, so HTTPS
    requests fail verification until it is given one. Default contexts, which urllib and
    websocket-client both use, load the bundle as well as whatever OpenSSL finds
    itself. Verification stays on, and nothing is trusted beyond the bundle.
    """
    global _patched
    if _patched or sys.platform not in {"darwin", "linux"} or not getattr(sys, "frozen", False):
        return
    path = bundled_ca_file()
    if path is None:
        return
    original = ssl.SSLContext.load_default_certs

    def load_default_certs(self, purpose=ssl.Purpose.SERVER_AUTH):
        original(self, purpose)
        if purpose == ssl.Purpose.SERVER_AUTH:
            self.load_verify_locations(cafile=path)

    ssl.SSLContext.load_default_certs = load_default_certs
    os.environ.setdefault("SSL_CERT_FILE", path)
    _patched = True
