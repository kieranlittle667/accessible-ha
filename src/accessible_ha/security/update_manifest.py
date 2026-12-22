"""Authenticate release metadata independently of the download server.

The signature covers the exact decoded payload bytes, prefixed with a protocol
identifier. JSON is never re-serialized by the verifier. This is a deliberately
small single-maintainer protocol, not an implementation of TUF.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import platform
import sysconfig
import re
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from accessible_ha import __version__
from accessible_ha.security.update_keys import TRUSTED_UPDATE_KEYS

REPOSITORY = "kieranlittle667/accessible-ha"
PROJECT_URL = f"https://github.com/{REPOSITORY}"
MANIFEST_NAME = "accessible-ha-update.json"
SIGNING_CONTEXT = b"accessible-ha release manifest v1\x00"
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_VALIDITY_SECONDS = 90 * 24 * 60 * 60


def strict_version(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})", value):
        raise ValueError("The signed release has an invalid version.")
    return tuple(int(part) for part in value.split("."))


def _running_machine() -> str:
    # Windows on ARM runs the x64 app but reports the computer's own processor,
    # so ask what this Python was built for.
    built_for = sysconfig.get_platform()
    if platform.system() == "Windows" and built_for.startswith("win-"):
        return built_for.removeprefix("win-")
    return platform.machine()


def architecture(machine: str | None = None) -> str:
    machine = (machine or _running_machine()).lower()
    aliases = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}
    if machine not in aliases:
        raise ValueError("Signed updates are not available for this CPU architecture.")
    return aliases[machine]


def asset_name(system: str, machine: str) -> str:
    label = {"Windows": "Windows", "Darwin": "macOS"}.get(system)
    if label is None:
        raise ValueError("Signed updates are supported only on Windows and macOS.")
    return f"accessible-ha-{label}-{architecture(machine)}.zip"


def release_url(tag: str, name: str | None = None) -> str:
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("A signed release tag must start with v.")
    strict_version(tag[1:])
    if name is None:
        return f"{PROJECT_URL}/releases/tag/{tag}"
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise ValueError("Invalid release asset name.")
    return f"{PROJECT_URL}/releases/download/{tag}/{name}"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate fields in signed update metadata.")
        result[key] = value
    return result


def _decode(value: object) -> bytes:
    if not isinstance(value, str):
        raise ValueError("Invalid signed update metadata encoding.")
    return base64.b64decode(value, validate=True)


@dataclass(frozen=True, slots=True)
class VerifiedUpdate:
    tag: str
    name: str
    size: int
    sha256: str
    expires: int

    @property
    def download_url(self) -> str:
        # No URL supplied by the releases API or manifest is ever executed.
        return release_url(self.tag, self.name)


def verify_manifest(
    envelope: bytes, *, expected_tag: str | None = None,
    current_version: str = __version__, system: str | None = None,
    machine: str | None = None, now: float | None = None,
) -> VerifiedUpdate:
    if len(envelope) > MAX_MANIFEST_BYTES:
        raise ValueError("The signed update metadata is too large.")
    try:
        outer = json.loads(envelope, object_pairs_hook=_unique_object)
        if not isinstance(outer, dict) or set(outer) != {"keyid", "payload", "signature"}:
            raise ValueError("Invalid signed update envelope.")
        keyid = outer["keyid"]
        if not isinstance(keyid, str) or keyid not in TRUSTED_UPDATE_KEYS:
            raise ValueError("The update was not signed by a trusted release key.")
        public = _decode(TRUSTED_UPDATE_KEYS[keyid])
        if hashlib.sha256(public).hexdigest() != keyid:
            raise ValueError("The bundled release verification key is invalid.")
        payload, signature = _decode(outer["payload"]), _decode(outer["signature"])
        Ed25519PublicKey.from_public_bytes(public).verify(signature, SIGNING_CONTEXT + payload)
        data = json.loads(payload, object_pairs_hook=_unique_object)
    except InvalidSignature as error:
        raise ValueError("The update signature is invalid. Nothing was installed.") from error
    except (TypeError, KeyError, UnicodeError, RecursionError) as error:
        raise ValueError("Invalid signed update metadata.") from error
    if not isinstance(data, dict) or set(data) != {"schema", "repository", "tag", "issued", "expires", "assets"}:
        raise ValueError("Invalid signed release fields.")
    if type(data["schema"]) is not int or data["schema"] != 1 or data["repository"] != REPOSITORY:
        raise ValueError("This signed update is for another application or protocol.")
    tag = data["tag"]
    release_url(tag)
    if expected_tag is not None and tag != expected_tag:
        raise ValueError("The signed version does not match the requested release.")
    if strict_version(tag[1:]) <= strict_version(current_version):
        raise ValueError("Refusing to install an older or equal application version.")
    issued, expires = data["issued"], data["expires"]
    now = time.time() if now is None else now
    if type(issued) is not int or type(expires) is not int or not 0 < expires - issued <= MAX_VALIDITY_SECONDS:
        raise ValueError("Invalid signed release validity period.")
    if issued > now + 300 or expires <= now:
        raise ValueError("The signed update has expired or is not yet valid. Check your clock and try a newer release.")
    wanted = asset_name(system or platform.system(), architecture(machine))
    assets = data["assets"]
    if not isinstance(assets, list) or not 1 <= len(assets) <= 4:
        raise ValueError("Invalid signed update asset list.")
    result = None
    seen = set()
    for entry in assets:
        if not isinstance(entry, dict) or set(entry) != {"system", "architecture", "name", "size", "sha256"}:
            raise ValueError("Invalid signed update asset.")
        name = asset_name(entry["system"], entry["architecture"])
        if entry["name"] != name or name in seen:
            raise ValueError("Incorrect or duplicate signed update asset name.")
        seen.add(name)
        if type(entry["size"]) is not int or not 0 < entry["size"] <= MAX_ARCHIVE_BYTES:
            raise ValueError("Invalid signed update size.")
        if not isinstance(entry["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", entry["sha256"]):
            raise ValueError("Invalid signed update checksum.")
        if name == wanted:
            result = VerifiedUpdate(tag, name, entry["size"], entry["sha256"], expires)
    if result is None:
        raise ValueError("The signed release has no package for this operating system and CPU.")
    return result
