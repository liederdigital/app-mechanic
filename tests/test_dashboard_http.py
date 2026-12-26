import http.client
import json
import re
import subprocess
from unittest.mock import Mock

import pytest

import app_mechanic as app


@pytest.mark.parametrize("host", ["", "0.0.0.0", "::", "::1", "localhost", "127.0.0.2"])
def test_listener_rejects_noncanonical_bind(host):
    with pytest.raises(ValueError, match="loopback"):
        app.ThreadedTCPServer((host, 0), app.DashboardHTTPRequestHandler)


def test_open_dashboard(monkeypatch):
    launch = Mock()
    monkeypatch.setattr(app.subprocess, "Popen", launch)
    app.open_dashboard(8765)
    assert launch.call_args.args[0] == ["/usr/bin/open", "http://127.0.0.1:8765"]


def test_http_session(dashboard_server):
    host, port = dashboard_server.server_address
    assert host == "127.0.0.1"
    assert app.dashboard_running(port)
    origin = f"http://{host}:{port}"

    def request(method, path, headers=()):
        connection = http.client.HTTPConnection(host, port, timeout=3)
        try:
            connection.putrequest(method, path)
            for key, value in headers:
                connection.putheader(key, value)
            connection.endheaders(b"{}" if method == "POST" else None)
            with connection.getresponse() as response:
                data = response.read()
                assert len(data) == int(response.headers["Content-Length"])
                return response.status, response.headers, data.decode()
        finally:
            connection.close()

    status, headers, page = request("GET", "/")
    assert status == 200
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Frame-Options"] == "DENY"
    nonce = re.search(r'<script nonce="([a-f0-9]+)">', page)[1]
    assert f"script-src 'nonce-{nonce}';" in headers["Content-Security-Policy"]
    assert nonce not in request("GET", "/")[2]
    token = re.search(r"const csrfToken = '([a-f0-9]{64})'", page)[1]
    status, headers, data = request("GET", "/api/data")
    assert status == 200 and json.loads(data)["data"] == []
    assert token not in data
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "Access-Control-Allow-Origin" not in headers
    assert request("GET", "/api/data", [("Host", f"{host}:{port}")])[0] == 403
    assert request("GET", "/api/quit")[0] == 404
    app.mark_client_activity.assert_not_called()
    app.request_shutdown.assert_not_called()

    fields = [("Origin", origin), ("X-CSRF-Token", token),
              ("Content-Type", "application/json"), ("Content-Length", "2")]
    for field, expected in zip(fields, (403, 403, 415, 400)):
        assert request("POST", "/api/tab_closed", [*fields, field])[0] == expected
    app.mark_tab_closed.assert_not_called()
    for action in ("heartbeat", "tab_closed", "quit"):
        assert request("POST", "/api/" + action, fields)[0] == 200
    app.mark_tab_closed.assert_called_once()
    app.request_shutdown.assert_called_once()


@pytest.mark.parametrize("action", [
    "activate", "scan", "heartbeat", "tab_closed", "quit", "update_cli", "launch",
    "open_software_update", "ignore", "unignore", "log_error", "false_alarm", "unflag_false_alarm",
])
def test_every_post_requires_origin_and_token(dashboard, action, monkeypatch):
    run = Mock()
    monkeypatch.setattr(app.DashboardHTTPRequestHandler, "handle_action", run)
    for headers in ({"Origin": None}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:9000"},
                    {"X-CSRF-Token": None}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": "é"}):
        status, response = dashboard("/api/" + action, headers=headers)
        assert status == 403 and response["status"] == "error"
    app.mark_client_activity.assert_not_called()
    app.mark_tab_closed.assert_not_called()
    run.assert_not_called()


@pytest.mark.parametrize("host", [None, "localhost:8000", "127.0.0.1", "127.0.0.1:80", "example.org:8000"])
def test_wrong_host_even_with_matching_origin(dashboard, host):
    headers = {"Host": host, "Origin": f"http://{host}"}
    assert dashboard("/api/data", method="GET", headers=headers)[0] == 403
    assert dashboard("/api/heartbeat", headers=headers)[0] == 403


@pytest.mark.parametrize("body,headers", [
    (b"{}", {"Content-Length": "3"}), (b"{}", {"Content-Length": "+2"}),
    (b"{}", {"Transfer-Encoding": "chunked"}), (b"{}", {"Content-Length": None}),
    (b'{"app":"\\u0000"}', {}), (b'{"app":"\\ud800"}', {}), (b'{"app":42}', {}),
    (b"[" * 2000 + b"]" * 2000, {}), (b"\xff", {}),
])
def test_bad_body_cannot_trigger_lifecycle_changes(dashboard, body, headers):
    assert dashboard("/api/tab_closed", body=body, headers=headers)[0] == 400
    app.mark_tab_closed.assert_not_called()


@pytest.mark.parametrize("error,expected", [
    (PermissionError("private path"), 500),
    (subprocess.CalledProcessError(1, "private path"), 500),
    (subprocess.TimeoutExpired("private path", 30), 504),
])
def test_local_action_failure_is_private(dashboard, monkeypatch, error, expected):
    monkeypatch.setattr(app.subprocess, "run", Mock(side_effect=error))
    status, body = dashboard("/api/open_software_update")
    assert status == expected
    assert "private path" not in body["message"]
