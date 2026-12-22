import datetime
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.homeassistant.rest_client import HomeAssistantRestClient
from accessible_ha.homeassistant.websocket_client import HomeAssistantWebSocketClient


def _write_ca(directory: str) -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test home CA")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    path = os.path.join(directory, "ca.pem")
    with open(path, "wb") as target:
        target.write(certificate.public_bytes(serialization.Encoding.PEM))
    return path


class CustomCaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.ca = _write_ca(self.directory.name)

    def test_valid_ca_is_accepted_and_builds_a_verifying_context(self) -> None:
        settings = ConnectionSettings.create("https://192.168.1.5:8123", ca_file=self.ca)
        context = settings.ssl_context()
        self.assertEqual(context.verify_mode.name, "CERT_REQUIRED")
        self.assertTrue(context.check_hostname)
        self.assertIsNone(ConnectionSettings.create("https://ha.example").ssl_context())

    def test_bad_ca_files_are_rejected(self) -> None:
        junk = os.path.join(self.directory.name, "junk.pem")
        with open(junk, "w") as target:
            target.write("not a certificate")
        for path in (junk, os.path.join(self.directory.name, "missing.pem")):
            with self.subTest(path=path), self.assertRaises(ConnectionValidationError):
                ConnectionSettings.create("https://ha.example", ca_file=path)

    def test_ca_file_is_meaningless_for_plain_http(self) -> None:
        with self.assertRaises(ConnectionValidationError):
            ConnectionSettings.create("http://192.168.1.5:8123", allow_insecure_local=True, ca_file=self.ca)

    def test_websocket_passes_the_ca_to_the_tls_layer(self) -> None:
        settings = ConnectionSettings.create("https://ha.example", ca_file=self.ca)
        socket = Mock()
        socket.recv.side_effect = ['{"type": "auth_required"}', '{"type": "auth_ok"}', '{"id": 1, "type": "result", "success": true, "result": 1}']
        with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket) as connect:
            HomeAssistantWebSocketClient(settings, "t").command({"id": 1, "type": "ping"})
        context = connect.call_args.kwargs["sslopt"]["context"]
        self.assertEqual(context.verify_mode.name, "CERT_REQUIRED")
        self.assertTrue(context.check_hostname)
        subjects = [certificate["subject"] for certificate in context.get_ca_certs()]
        self.assertIn(((("commonName", "Test home CA"),),), subjects)

    def test_rest_uses_a_dedicated_opener_only_when_a_ca_is_set(self) -> None:
        plain = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch("accessible_ha.homeassistant.rest_client.urlopen") as default_open:
            plain._open(Mock())
        default_open.assert_called_once()
        private = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example", ca_file=self.ca), "t")
        with patch("accessible_ha.homeassistant.rest_client.urlopen") as default_open, \
                patch("accessible_ha.homeassistant.rest_client.build_opener") as build:
            private._open(Mock())
        default_open.assert_not_called()
        build.return_value.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
