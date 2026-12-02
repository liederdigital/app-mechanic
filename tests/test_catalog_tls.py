import io
import ssl
import unittest
from unittest.mock import patch

import app_mechanic as app


class CatalogTLSTests(unittest.TestCase):
    def test_catalog_request_requires_valid_certificate_and_hostname(self):
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(b'[{"token":"fixture"}]')) as fetch:
            self.assertEqual(app.fetch_brew_casks(), [{"token": "fixture"}])
        context = fetch.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_certificate_error_does_not_retry_unverified(self):
        with patch.object(app.urllib.request, "urlopen", side_effect=ssl.SSLCertVerificationError()) as fetch:
            self.assertEqual(app.fetch_brew_casks(), [])
            fetch.assert_called_once()
