"""Validated Home Assistant endpoint configuration."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from urllib.parse import urlparse


class ConnectionValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ConnectionSettings:
    base_url: str
    allow_insecure_local: bool = False

    @classmethod
    def create(cls, base_url: str, allow_insecure_local: bool = False) -> "ConnectionSettings":
        normalized = base_url.rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ConnectionValidationError("Enter a valid Home Assistant HTTP or HTTPS address.")
        if parsed.username or parsed.password:
            raise ConnectionValidationError("Credentials must not be included in the address.")
        if parsed.scheme == "http":
            if not allow_insecure_local:
                raise ConnectionValidationError(
                    "Unencrypted HTTP is blocked by default. Use HTTPS, or explicitly allow a local address."
                )
            if not _is_local_address(parsed.hostname):
                raise ConnectionValidationError(
                    "Unencrypted HTTP is allowed only for localhost or private-network addresses."
                )
        return cls(normalized, allow_insecure_local=allow_insecure_local)

    @property
    def websocket_url(self) -> str:
        scheme = "wss" if self.base_url.startswith("https://") else "ws"
        return f"{scheme}://{self.base_url.split('://', 1)[1]}/api/websocket"


def _is_local_address(hostname: str) -> bool:
    if hostname.lower() in {"localhost", "homeassistant.local"} or hostname.lower().endswith(".local"):
        return True
    try:
        return ipaddress.ip_address(hostname).is_private or ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False

