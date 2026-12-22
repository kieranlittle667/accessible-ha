"""Validated Home Assistant endpoint configuration."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import os
import ssl
from urllib.parse import urlparse


class ConnectionValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ConnectionSettings:
    base_url: str
    allow_insecure_local: bool = False
    # Optional PEM file of the certificate authority that signed a private
    # server certificate. Verification stays on; this only adds a trusted root.
    ca_file: str = ""

    @classmethod
    def create(
        cls, base_url: str, allow_insecure_local: bool = False, ca_file: str = ""
    ) -> "ConnectionSettings":
        normalized = base_url.strip().rstrip("/")
        if any(character.isspace() or ord(character) < 32 for character in normalized):
            raise ConnectionValidationError("The Home Assistant address cannot contain whitespace.")
        try:
            parsed = urlparse(normalized)
            parsed_port = parsed.port
        except ValueError as error:
            raise ConnectionValidationError(
                "Enter a valid Home Assistant HTTP or HTTPS address."
            ) from error
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ConnectionValidationError("Enter a valid Home Assistant HTTP or HTTPS address.")
        if parsed.username is not None or parsed.password is not None:
            raise ConnectionValidationError("Credentials must not be included in the address.")
        # urlparse drops an empty query or fragment, so look for the separators themselves.
        if parsed.path or parsed.params or "?" in normalized or "#" in normalized:
            raise ConnectionValidationError(
                "Enter only the Home Assistant address, without a path, query, or fragment."
            )
        if parsed.netloc.endswith(":") or parsed_port is not None and not 1 <= parsed_port <= 65535:
            raise ConnectionValidationError(
                "Enter a valid Home Assistant port between 1 and 65535."
            )
        if parsed.scheme == "http":
            if not allow_insecure_local:
                raise ConnectionValidationError(
                    "Unencrypted HTTP is blocked by default. Use HTTPS, or explicitly allow a local address."
                )
            if not _is_local_address(parsed.hostname):
                raise ConnectionValidationError(
                    "Unencrypted HTTP is allowed only for localhost or private-network addresses."
                )
        ca_file = ca_file.strip()
        if ca_file:
            if parsed.scheme != "https":
                raise ConnectionValidationError("A certificate file only applies to HTTPS addresses.")
            _check_ca_file(ca_file)
        return cls(normalized, allow_insecure_local=allow_insecure_local, ca_file=ca_file)

    def ssl_context(self) -> ssl.SSLContext | None:
        """A verifying context that also trusts ca_file; None means platform defaults."""
        if not self.ca_file:
            return None
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=self.ca_file)
        return context

    @property
    def websocket_url(self) -> str:
        # Parse the case-insensitive scheme without changing existing vault keys.
        parsed = urlparse(self.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        return parsed._replace(scheme=scheme, path="/api/websocket").geturl()


def _check_ca_file(path: str) -> None:
    if not os.path.isfile(path):
        raise ConnectionValidationError("The certificate file could not be found.")
    try:
        ssl.create_default_context().load_verify_locations(cafile=path)
    except (ssl.SSLError, OSError, ValueError) as error:
        raise ConnectionValidationError(
            "The certificate file could not be read. Choose a PEM certificate (.pem or .crt)."
        ) from error


def _is_local_address(hostname: str) -> bool:
    if hostname.lower() in {"localhost", "homeassistant.local"} or hostname.lower().endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(hostname)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
                    "169.254.0.0/16", "fc00::/7", "fe80::/10", "::1/128")
        return any(address in ipaddress.ip_network(network) for network in networks)
    except ValueError:
        return False
