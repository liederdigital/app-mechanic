import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs
from unittest.mock import Mock, patch

import app_mechanic as app


class LicenseTests(unittest.TestCase):
    def test_activation_requires_purchase_verification(self):
        for verified, refunded, expected in [(False, False, False), (True, True, False), (True, False, True)]:
            with self.subTest(verified=verified, refunded=refunded), tempfile.TemporaryDirectory() as directory:
                handler = Mock(path="/api/activate?key=%20fixture-only%20", wfile=io.BytesIO())
                result = {"success": verified, "purchase": {"refunded": refunded}}
                with patch.object(app, "LICENSE_FILE", Path(directory) / "license.json"), patch.object(
                    app.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(result).encode())
                ) as verify, patch.object(app, "run_scan"):
                    app.DashboardHTTPRequestHandler.do_GET(handler)
                    verify.assert_called_once()
                    request = verify.call_args.args[0]
                    payload = parse_qs(request.data.decode("utf-8"))
                    self.assertEqual(payload, {"product_id": [app.GUMROAD_PRODUCT_ID], "license_key": ["fixture-only"]})
                    self.assertEqual(app.is_pro_unlocked(), expected)
                    self.assertEqual(json.loads(handler.wfile.getvalue())["status"] == "success", expected)

    def test_retired_entitlement_stays_locked_without_affecting_other_purchases(self):
        retired = hashlib.sha256(b"retired-test-fixture").hexdigest()
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "RETIRED_DEVELOPMENT_KEY_HASH", retired):
            cache = Path(folder) / "license.json"
            with patch.object(app, "LICENSE_FILE", cache):
                for key, available in [("retired-test-fixture", False), ("verified-test-fixture", True)]:
                    cache.write_text(json.dumps({"valid": True, "key": key}))
                    self.assertEqual(app.is_pro_unlocked(), available)
