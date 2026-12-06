"""Certificate authority bundle for the packaged macOS app."""

from __future__ import annotations

import os
import sys


def use_bundled_certificates() -> None:
    """Point OpenSSL at certifi's CA bundle in the packaged macOS app.

    The bundled Python has no system certificate directory, so every HTTPS
    request fails verification until it is given one. Verification stays on.
    A bundle the user has set themselves is left alone.
    """
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return
    try:
        import certifi
    except ImportError:
        return
    path = certifi.where()
    if os.path.isfile(path):
        os.environ["SSL_CERT_FILE"] = path
