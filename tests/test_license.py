import hashlib
import io
import json
import ssl
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs
from unittest.mock import patch

import pytest

import app_mechanic as app


@pytest.mark.parametrize("verified,refunded,expected", [
    (False, False, False), (True, True, False), (True, False, True),
])
def test_activation_requires_purchase_verification(dashboard, verified, refunded, expected):
    result = {"success": verified, "purchase": {"refunded": refunded}}
    with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(result).encode())) as verify, \
            patch.object(app, "run_scan") as scan:
        status, response = dashboard("/api/activate", {"key": " fixture-only "})
    verify.assert_called_once()
    request = verify.call_args.args[0]
    assert parse_qs(request.data.decode()) == {"product_id": [app.GUMROAD_PRODUCT_ID], "license_key": ["fixture-only"]}
    context = verify.call_args.kwargs["context"]
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert (response["status"] == "success") is expected
    assert status == (200 if expected else 400)
    assert app.is_pro_unlocked() is expected
    assert scan.called is expected
    if expected:
        assert app.LICENSE_FILE.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("error,code", [
    (TimeoutError(), 502),
    (HTTPError("", 503, "unavailable", {}, None), 502),
    (HTTPError("", 404, "unknown", {}, None), 400),
])
def test_verification_failure_preserves_existing_license(dashboard, error, code):
    app.write_local_json(app.LICENSE_FILE, {"valid": True, "key": "existing-fixture"})
    with patch.object(app.urllib.request, "urlopen", side_effect=error):
        status, response = dashboard("/api/activate", {"key": "new-fixture"})
    assert status == code
    assert "new-fixture" not in str(response)
    assert json.loads(app.LICENSE_FILE.read_text())["key"] == "existing-fixture"


class LicenseTests(unittest.TestCase):
    def test_retired_entitlement_stays_locked_without_affecting_other_purchases(self):
        retired = hashlib.sha256(b"retired-test-fixture").hexdigest()
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "RETIRED_DEVELOPMENT_KEY_HASH", retired):
            cache = Path(folder) / "license.json"
            with patch.object(app, "LICENSE_FILE", cache):
                for key, available in [("retired-test-fixture", False), ("verified-test-fixture", True)]:
                    cache.write_text(json.dumps({"valid": True, "key": key}))
                    self.assertEqual(app.is_pro_unlocked(), available)


def test_activation_reports_followup_scan_failure(dashboard, monkeypatch):
    monkeypatch.setattr(app, "verify_purchase", lambda key: True)
    monkeypatch.setattr(app, "run_scan", lambda: None)
    status, message = dashboard("/api/activate", {"key": "fixture-only"})
    assert status == 200 and message["status"] == "success" and "scan failed" in message["message"]
    assert app.is_pro_unlocked()
