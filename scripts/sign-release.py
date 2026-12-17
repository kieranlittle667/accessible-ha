#!/usr/bin/env python3
"""Release signing. The key lives in the native vault, and in a GitHub secret for the release workflow."""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption, Encoding, PrivateFormat, load_pem_private_key,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from accessible_ha import __version__
from accessible_ha.security.update_archive import validate_archive
from accessible_ha.security.update_keys import TRUSTED_UPDATE_KEYS
from accessible_ha.security.update_manifest import (
    MANIFEST_NAME, MAX_VALIDITY_SECONDS, REPOSITORY, SIGNING_CONTEXT, asset_name,
    strict_version, verify_manifest,
)

SERVICE = "accessible-ha-release-signing"
ACCOUNT = "ed25519-v1"
# Where the release workflow finds the key: this secret, in this environment.
SECRET = "ACCESSIBLE_HA_SIGNING_KEY"
ENVIRONMENT = "update-signing"


def native_vault():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
        return Keyring()
    raise ValueError("Release signing requires Windows Credential Manager or macOS Keychain.")


def fingerprint(key: Ed25519PrivateKey) -> tuple[str, str]:
    public = key.public_key().public_bytes_raw()
    return hashlib.sha256(public).hexdigest(), base64.b64encode(public).decode("ascii")


def load_key() -> Ed25519PrivateKey:
    value = os.environ.get(SECRET) or native_vault().get_password(SERVICE, ACCOUNT)
    if not value:
        raise ValueError("No signing key in the native vault. Initialize once or import your encrypted backup.")
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(value, validate=True))
    keyid, public = fingerprint(key)
    if TRUSTED_UPDATE_KEYS.get(keyid) != public:
        raise ValueError("The signing key does not match a public key pinned in this checkout.")
    return key


def initialize_key() -> None:
    vault = native_vault()
    if vault.get_password(SERVICE, ACCOUNT) or TRUSTED_UPDATE_KEYS:
        raise ValueError("A release key already exists. Do not replace the trust root to fix a signing error.")
    key = Ed25519PrivateKey.generate()
    keyid, public = fingerprint(key)
    vault.set_password(SERVICE, ACCOUNT, base64.b64encode(key.private_bytes_raw()).decode("ascii"))
    destination = ROOT / "src/accessible_ha/security/update_keys.py"
    destination.write_text(
        '"""Pinned Ed25519 release verification keys. No private key material."""\n\n'
        '# Rotate through a release signed by an existing trusted key; see docs/RELEASING.md.\n'
        f'TRUSTED_UPDATE_KEYS: dict[str, str] = {{\n    "{keyid}": "{public}",\n}}\n',
        encoding="utf-8",
    )
    print(f"Created native-vault release key. Public fingerprint: {keyid}")


def copy_key_to_github() -> None:
    """Hands the vault's key to GitHub CLI without showing it."""
    vault_key = native_vault().get_password(SERVICE, ACCOUNT)
    if not vault_key:
        raise ValueError("No signing key in the native vault.")
    load_key()  # Refuses a key that doesn't match the pinned public key.
    subprocess.run(["gh", "secret", "set", SECRET, "--env", ENVIRONMENT, "--repo", REPOSITORY],
                   input=vault_key, text=True, check=True)
    print(f"Copied the signing key to the {ENVIRONMENT} environment on GitHub.")


def sign_release(tag: str, assets: list[str], output: Path, days: int = 90) -> None:
    strict_version(tag.removeprefix("v"))
    if tag != f"v{__version__}":
        raise ValueError("The release tag must match this reviewed checkout's version.")
    if not 1 <= days <= MAX_VALIDITY_SECONDS // 86400:
        raise ValueError("Metadata must expire within 1 to 90 days.")
    key = load_key()
    records = []
    for argument in assets:
        system, machine, filename = argument.split(":", 2)
        path = Path(filename)
        expected_name = asset_name(system, machine)
        if path.name != expected_name or path.is_symlink():
            raise ValueError(f"Expected a regular ZIP named {expected_name}.")
        with ZipFile(path) as archive:
            validate_archive(archive, path.parent / ".signature-validation-unused", allow_symlinks=system == "Darwin")
            names = set(archive.namelist())
            executable = "accessible-ha.app/Contents/MacOS/accessible-ha" if system == "Darwin" else "accessible-ha/accessible-ha.exe"
            if executable not in names:
                raise ValueError(f"{path.name} has an invalid application layout.")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        records.append({"system": system, "architecture": machine, "name": path.name,
                        "size": path.stat().st_size, "sha256": digest})
    issued = int(time.time())
    payload = json.dumps({"schema": 1, "repository": REPOSITORY, "tag": tag, "issued": issued,
                          "expires": issued + days * 86400, "assets": records},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    keyid, _public = fingerprint(key)
    envelope = json.dumps({"keyid": keyid, "payload": base64.b64encode(payload).decode("ascii"),
                           "signature": base64.b64encode(key.sign(SIGNING_CONTEXT + payload)).decode("ascii")},
                          indent=2).encode("utf-8")
    for record in records:
        verify_manifest(envelope, expected_tag=tag, current_version="0.0.0",
                        system=record["system"], machine=record["architecture"])
    if not records:
        raise ValueError("At least one release ZIP is required.")
    if output.name != MANIFEST_NAME:
        raise ValueError(f"The output must be named {MANIFEST_NAME}.")
    output.write_bytes(envelope)
    print(f"Signed {len(records)} package(s): {output}. Public fingerprint: {keyid}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--init-key", action="store_true")
    group.add_argument("--tag")
    group.add_argument("--export-key", type=Path, help="Write a password-encrypted recovery backup")
    group.add_argument("--import-key", type=Path, help="Restore a password-encrypted recovery backup")
    group.add_argument("--copy-key-to-github", action="store_true",
                       help="Store the key as a secret for the release workflow")
    parser.add_argument("--asset", action="append", default=[], metavar="SYSTEM:ARCH:PATH")
    parser.add_argument("--output", type=Path, default=Path(MANIFEST_NAME))
    parser.add_argument("--valid-days", type=int, default=90)
    args = parser.parse_args()
    if args.init_key:
        initialize_key()
    elif args.copy_key_to_github:
        copy_key_to_github()
    elif args.export_key:
        password = getpass.getpass("New backup password (at least 16 characters): ")
        if len(password) < 16 or password != getpass.getpass("Confirm backup password: "):
            raise ValueError("Passwords must match and contain at least 16 characters.")
        encrypted = load_key().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(password.encode()))
        with args.export_key.open("xb") as output:
            output.write(encrypted)
        print("Encrypted key backup written. Keep it and its password separately, outside the repository.")
    elif args.import_key:
        vault = native_vault()
        if vault.get_password(SERVICE, ACCOUNT):
            raise ValueError("A signing key already exists in this vault.")
        key = load_pem_private_key(args.import_key.read_bytes(), getpass.getpass("Backup password: ").encode())
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("The backup is not an Ed25519 key.")
        keyid, public = fingerprint(key)
        if TRUSTED_UPDATE_KEYS.get(keyid) != public:
            raise ValueError("The backup does not match the pinned public key.")
        vault.set_password(SERVICE, ACCOUNT, base64.b64encode(key.private_bytes_raw()).decode("ascii"))
        print(f"Signing key restored to native vault. Public fingerprint: {keyid}")
    else:
        sign_release(args.tag, args.asset, args.output, args.valid_days)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
