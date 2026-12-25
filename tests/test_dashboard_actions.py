import json
from unittest.mock import Mock

import pytest

import app_mechanic as app


@pytest.mark.parametrize("path,kwargs,expected", [
    ("/api/activate", {"params": {"key": "  "}}, 400),
    ("/api/activate", {"body": b"not json"}, 400),
    ("/api/activate", {"body": b"[]"}, 400),
    ("/api/activate", {"headers": {"Content-Length": "-1"}}, 400),
    ("/api/activate", {"headers": {"Content-Length": "65537"}}, 400),
    ("/api/activate", {"headers": {"Content-Type": "text/plain"}}, 415),
    ("/api/activate", {"headers": {"Origin": "https://example.org"}}, 403),
    ("/api/data", {"method": "GET", "headers": {"Host": "example.org"}}, 403),
    ("/api/activate?key=fixture", {"method": "GET"}, 404),
    ("/api/update_cli", {"method": "GET"}, 404),
    ("/api/launch", {}, 403),
    ("/api/update_cli", {}, 403),
])
def test_rejected_requests(dashboard, path, kwargs, expected):
    status, result = dashboard(path, **kwargs)
    assert status == expected
    assert result["status"] == "error"
    assert not app.LICENSE_FILE.exists()


@pytest.mark.parametrize("method,name,command,expected", [
    ("NPM", "@example/tool", None, "npm install -g @example/tool@latest"),
    ("Pipx", "sample", None, "pipx upgrade sample"),
    ("uv", "sample", None, "uv tool upgrade sample"),
    ("Homebrew CLI", "bash", "brew install bash", "brew install bash"),
    ("AI CLI", "Example CLI", "example update", "example update"),
])
def test_update_uses_only_current_scan(dashboard, monkeypatch, method, name, command, expected):
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    monkeypatch.setattr(app, "get_node_bin_dirs", lambda: [])
    popen = Mock()
    monkeypatch.setattr(app.subprocess, "Popen", popen)
    params = {"app": name, "method": method}
    assert dashboard("/api/update_cli", params)[0] == 400
    item = {"name": name, "install_method": method, "type": "cli", "status": "outdated", "update_cmd": command}
    app.cached_scan_data.append(item)
    assert dashboard("/api/update_cli", {**params, "cmd": "unused"})[0] == 400
    assert dashboard("/api/update_cli", params)[0] == 200
    item["status"] = "up_to_date"
    assert dashboard("/api/update_cli", params)[0] == 400
    popen.assert_called_once()
    args = popen.call_args.args[0]
    assert args[:2] == ["osascript", "-e"]
    assert args[-1] == expected


def test_launch_requires_matching_store_id(dashboard, monkeypatch):
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    popen = Mock()
    monkeypatch.setattr(app.subprocess, "Popen", popen)
    app.cached_scan_data.append({"name": "Example", "type": "gui", "mas_id": "123"})
    assert dashboard("/api/launch", {"app": "Example", "mas_id": "456"})[0] == 400
    assert dashboard("/api/launch", {"app": "Example", "mas_id": "123"})[0] == 200
    popen.assert_called_once()
    assert popen.call_args.args[0] == ["open", "macappstore://apps.apple.com/app/id123"]


def test_ignore_round_trip_and_local_log(dashboard, monkeypatch, tmp_path):
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    state = tmp_path / "state"
    assert dashboard("/api/ignore", {"app": "Example", "version": "2"})[0] == 200
    assert json.loads((state / "ignored_releases.json").read_text()) == {"Example": "2"}
    assert dashboard("/api/unignore", {"app": "Example"})[0] == 200
    assert json.loads((state / "ignored_releases.json").read_text()) == {}
    assert dashboard("/api/log_error", {"app": "Example", "notes": "fixture"})[0] == 200
    assert json.loads((state / "update_errors.json").read_text())[0]["notes"] == "fixture"
