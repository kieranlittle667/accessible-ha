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
