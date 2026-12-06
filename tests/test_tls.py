import os
import sys
import unittest
from unittest import mock

from accessible_ha.tls import use_bundled_certificates


class BundledCertificateTests(unittest.TestCase):
    def run_with(self, platform, frozen, env=None):
        with mock.patch.object(sys, "platform", platform), \
                mock.patch.object(sys, "frozen", frozen, create=True), \
                mock.patch.dict(os.environ, env or {}, clear=False):
            os.environ.pop("SSL_CERT_FILE", None) if env is None else None
            os.environ.pop("SSL_CERT_DIR", None) if env is None else None
            use_bundled_certificates()
            return os.environ.get("SSL_CERT_FILE")

    def test_sets_certifi_bundle_in_packaged_mac_app(self):
        import certifi
        self.assertEqual(self.run_with("darwin", True), certifi.where())

    def test_leaves_source_runs_and_other_platforms_alone(self):
        self.assertIsNone(self.run_with("darwin", False))
        self.assertIsNone(self.run_with("win32", True))

    def test_keeps_a_bundle_the_user_set(self):
        self.assertEqual(self.run_with("darwin", True, {"SSL_CERT_FILE": "/my/ca.pem"}), "/my/ca.pem")


if __name__ == "__main__":
    unittest.main()
