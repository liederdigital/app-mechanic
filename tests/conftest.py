import io
import json
from email.message import Message
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app_mechanic as app


@pytest.fixture(autouse=True)
def isolated_dashboard(monkeypatch, tmp_path):
    """Never use a developer's license, stored scans, local apps or network."""
    state = tmp_path / "state"
    monkeypatch.setattr(app, "HISTORY_DIR", str(state))
    for attr, filename in [("HISTORY_FILE", "history"), ("LICENSE_FILE", "license"), ("USAGE_FILE", "usage")]:
        monkeypatch.setattr(app, attr, state / f"{filename}.json")
    monkeypatch.setattr(app, "cached_scan_data", [])
    monkeypatch.setattr(app, "last_scan_time", "")
    for flag in ("is_scanning", "scan_failed", "scan_limit_reached"):
        monkeypatch.setattr(app, flag, False)
    monkeypatch.setattr(app, "mark_client_activity", Mock())
    monkeypatch.setattr(app, "get_macos_update_available", lambda: "")

    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected external call. Mock this dependency in the test.")

    monkeypatch.setattr(app.subprocess, "Popen", unexpected)
    monkeypatch.setattr(app.urllib.request, "urlopen", unexpected)


@pytest.fixture
def dashboard():
    """Exercise the real handler with in-memory streams, without a TCP listener."""
    def request(path, params=None, *, method="POST", body=None, headers=None):
        handler = object.__new__(app.DashboardHTTPRequestHandler)
        handler.server = SimpleNamespace(server_address=("127.0.0.1", 8000))
        handler.path = path
        handler.headers = Message()
        if body is None:
            body = json.dumps(params or {}).encode()
        fields = {
            "Host": "localhost:8000",
            "Origin": "http://localhost:8000",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        }
        for key, value in {**fields, **(headers or {})}.items():
            handler.headers[key] = value
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        getattr(handler, f"do_{method}")()
        handler.send_response.assert_called_once()
        return handler.send_response.call_args.args[0], json.loads(handler.wfile.getvalue())

    return request
