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
        if parsed.path or parsed.params or parsed.query or parsed.fragment:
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
        return cls(normalized, allow_insecure_local=allow_insecure_local)

    @property
    def websocket_url(self) -> str:
        # Parse the case-insensitive scheme without changing existing vault keys.
        parsed = urlparse(self.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        return parsed._replace(scheme=scheme, path="/api/websocket").geturl()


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
