import ssl
import sys
import unittest
from unittest import mock

from accessible_ha import tls


class BundledCertificateTests(unittest.TestCase):
    def setUp(self):
        self.original = ssl.SSLContext.load_default_certs
        tls._patched = False

    def tearDown(self):
        ssl.SSLContext.load_default_certs = self.original
        tls._patched = False

    def apply(self, platform, frozen):
        with mock.patch.object(sys, "platform", platform), \
                mock.patch.object(sys, "frozen", frozen, create=True):
            tls.use_bundled_certificates()

    def test_default_contexts_load_the_bundle_in_the_packaged_mac_app(self):
        import certifi
        self.assertIsNotNone(tls.bundled_ca_file())
        self.apply("darwin", True)
        loaded = []
        with mock.patch.object(ssl.SSLContext, "load_verify_locations",
                               lambda self, cafile=None, **kw: loaded.append(cafile)):
            ssl.create_default_context()
        self.assertIn(certifi.where(), loaded)

    def test_source_runs_and_other_platforms_are_left_alone(self):
        self.apply("darwin", False)
        self.apply("win32", True)
        self.assertIs(ssl.SSLContext.load_default_certs, self.original)

    def test_context_still_verifies_certificates(self):
        self.apply("darwin", True)
        context = ssl.create_default_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)


if __name__ == "__main__":
    unittest.main()
