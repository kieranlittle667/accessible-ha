import base64
import hashlib
import json
import time
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from accessible_ha.security import update_manifest


@pytest.fixture(autouse=True)
def quiet_screen_reader(monkeypatch):
    """Keep test announcements out of a screen reader running on this computer."""
    monkeypatch.setattr("accessible_ha.gui.main_frame.ScreenReaderOutput", Mock)


@pytest.fixture
def signed_manifest(monkeypatch):
    """Ephemeral test key: no test private key is ever a production trust root."""
    monkeypatch.setattr("accessible_ha.updater.platform.system", lambda: "Windows")
    monkeypatch.setattr("accessible_ha.updater.platform.machine", lambda: "x86_64")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    keyid = hashlib.sha256(public).hexdigest()
    monkeypatch.setattr(update_manifest, "TRUSTED_UPDATE_KEYS", {keyid: base64.b64encode(public).decode()})

    def make(content=b"test package", *, tag="v99.0.0", system="Windows", machine="x86_64", **fields):
        now = int(time.time())
        record = {"system": system, "architecture": machine,
                  "name": update_manifest.asset_name(system, machine),
                  "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        data = {"schema": 1, "repository": update_manifest.REPOSITORY, "tag": tag,
                "issued": now - 1, "expires": now + 86400, "assets": [record]}
        data.update(fields)
        payload = json.dumps(data).encode()
        return json.dumps({"keyid": keyid, "payload": base64.b64encode(payload).decode(),
                           "signature": base64.b64encode(key.sign(update_manifest.SIGNING_CONTEXT + payload)).decode()}).encode()
    return make


@pytest.fixture(scope="session", autouse=True)
def blocked_vaults():
    """Block every route to the real credential store, and list any attempts to use one."""
    import importlib

    import keyring
    from accessible_ha.security.credential_store import CredentialStore

    attempts = []

    def block(patch, owner, name):
        def refuse(*_args, **_kwargs):
            attempts.append(f"{getattr(owner, '__module__', owner.__name__)}: {name}")
            raise AssertionError("A test tried to use the real credential store.")

        patch.setattr(owner, name, refuse)

    methods = ("get_password", "set_password", "delete_password", "get_credential")
    with pytest.MonkeyPatch.context() as patch:
        for name in methods:
            block(patch, keyring, name)
        for module, backend in (("Windows", "WinVaultKeyring"), ("macOS", "Keyring"), ("SecretService", "Keyring"),
                                ("libsecret", "Keyring"), ("kwallet", "DBusKeyring"), ("kwallet", "DBusKeyringKWallet4")):
            for name in methods:
                block(patch, getattr(importlib.import_module(f"keyring.backends.{module}"), backend), name)
        # On a Mac this is tried before the keyring backend.
        block(patch, CredentialStore, "_macos_update_or_set_password")
        yield attempts


@pytest.fixture(autouse=True)
def no_real_vault(blocked_vaults):
    """Fail the test even if the code under test handled the error."""
    blocked_vaults.clear()
    yield
    assert not blocked_vaults, f"Use a fake credential store in this test. It reached {blocked_vaults}."
