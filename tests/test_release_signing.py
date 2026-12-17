import base64
import hashlib
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from accessible_ha import __version__
from accessible_ha.security import update_manifest


@pytest.fixture
def signer(monkeypatch):
    path = Path(__file__).parents[1] / "scripts/sign-release.py"
    spec = importlib.util.spec_from_file_location("release_signer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    keys = {hashlib.sha256(public).hexdigest(): base64.b64encode(public).decode()}
    monkeypatch.setattr(module, "TRUSTED_UPDATE_KEYS", keys)
    monkeypatch.setattr(update_manifest, "TRUSTED_UPDATE_KEYS", keys)
    vault = Mock()
    vault.get_password.return_value = base64.b64encode(key.private_bytes_raw()).decode()
    monkeypatch.setattr(module, "native_vault", lambda: vault)
    monkeypatch.delenv(module.SECRET, raising=False)
    return module, vault


def test_signer_and_client_interoperate_for_both_platforms(tmp_path, signer):
    module, vault = signer
    specifications = []
    for system, arch, executable in (
        ("Windows", "x86_64", "accessible-ha/accessible-ha.exe"),
        ("Darwin", "arm64", "accessible-ha.app/Contents/MacOS/accessible-ha"),
        ("Darwin", "x86_64", "accessible-ha.app/Contents/MacOS/accessible-ha"),
    ):
        path = tmp_path / update_manifest.asset_name(system, arch)
        with ZipFile(path, "w") as archive:
            archive.writestr(executable, b"test-only payload")
        specifications.append(f"{system}:{arch}:{path}")
    output = tmp_path / update_manifest.MANIFEST_NAME
    module.sign_release(f"v{__version__}", specifications, output)
    assert output.name == "accessible-ha-update.json"
    data = json.loads(base64.b64decode(json.loads(output.read_bytes())["payload"]))
    assert data["schema"] == 1
    assert [asset["name"] for asset in data["assets"]] == [
        "accessible-ha-Windows-x86_64.zip", "accessible-ha-macOS-arm64.zip", "accessible-ha-macOS-x86_64.zip",
    ]
    for system, arch in (("Windows", "x86_64"), ("Darwin", "arm64"), ("Darwin", "x86_64")):
        update = update_manifest.verify_manifest(output.read_bytes(), current_version="0.0.0", system=system, machine=arch)
        assert update.name == update_manifest.asset_name(system, arch)
        with (tmp_path / update.name).open("rb") as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == update.sha256
    assert vault.get_password.return_value not in output.read_text()
    vault.set_password.assert_not_called()


def test_initialization_never_replaces_existing_vault_key(signer):
    module, vault = signer
    with pytest.raises(ValueError, match="already exists"):
        module.initialize_key()
    vault.set_password.assert_not_called()


def test_unknown_vault_key_cannot_sign_release(signer):
    module, vault = signer
    vault.get_password.return_value = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode()
    with pytest.raises(ValueError, match="does not match"):
        module.load_key()


def test_signing_rejects_wrong_checkout_version(tmp_path, signer):
    module, _vault = signer
    with pytest.raises(ValueError, match="checkout"):
        module.sign_release("v999.0.0", [], tmp_path / update_manifest.MANIFEST_NAME)


def test_release_workflow_key_comes_from_the_secret(monkeypatch, signer):
    module, vault = signer
    monkeypatch.setenv(module.SECRET, vault.get_password.return_value)
    vault.get_password.return_value = None
    assert module.load_key()


def test_wrong_secret_cannot_sign_release(monkeypatch, signer):
    module, _vault = signer
    monkeypatch.setenv(module.SECRET, base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode())
    with pytest.raises(ValueError, match="does not match"):
        module.load_key()


def test_key_reaches_github_only_through_standard_input(monkeypatch, signer):
    module, vault = signer
    run = Mock()
    monkeypatch.setattr(module.subprocess, "run", run)
    module.copy_key_to_github()
    command = run.call_args.args[0]
    assert command[:3] == ["gh", "secret", "set"] and module.ENVIRONMENT in command
    assert vault.get_password.return_value not in " ".join(command)
    assert run.call_args.kwargs["input"] == vault.get_password.return_value
