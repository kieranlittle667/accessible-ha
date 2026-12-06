"""Certificate authority bundle for the packaged macOS app."""

from __future__ import annotations

import os
from pathlib import Path
import ssl
import sys

_patched = False


def bundled_ca_file() -> str | None:
    """Path of the CA bundle shipped inside the packaged app, if it can be found."""
    candidates: list[Path] = []
    try:
        import certifi

        candidates.append(Path(certifi.where()))
    except Exception:  # missing module or resource: fall back to the files themselves
        pass
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / "certifi" / "cacert.pem")
    candidates.append(Path(sys.executable).resolve().parents[1] / "Resources" / "certifi" / "cacert.pem")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def use_bundled_certificates() -> None:
    """Make every TLS context in the packaged macOS app trust certifi's CA bundle.

    The bundled Python has no system certificate directory, so HTTPS requests
    fail verification until it is given one. Default contexts, which urllib and
    websocket-client both use, load the bundle as well as whatever OpenSSL finds
    itself. Verification stays on, and nothing is trusted beyond the bundle.
    """
    global _patched
    if _patched or sys.platform != "darwin" or not getattr(sys, "frozen", False):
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
