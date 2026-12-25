import errno
import io
import json
import subprocess
from unittest.mock import Mock

import pytest

import app_mechanic as app


@pytest.mark.parametrize("args,exit_code", [(["--version"], 0), (["--help"], 0), (["--invalid"], 2)])
def test_cli_exits_without_starting_scan(monkeypatch, args, exit_code):
    monkeypatch.setattr(app.sys, "argv", ["app_mechanic.py", *args])
    start = Mock()
    monkeypatch.setattr(app, "start_server", start)
    with pytest.raises(SystemExit) as exc:
        app.main()
    assert exc.value.code == exit_code
    start.assert_not_called()


@pytest.mark.parametrize("heartbeat,ours", [(b'{"status":"ok"}', True), (b"another service", False)])
def test_occupied_port(monkeypatch, heartbeat, ours):
    monkeypatch.setattr(app, "ThreadedTCPServer", Mock(side_effect=OSError(errno.EADDRINUSE, "in use")))
    connection = Mock()
    connection.getresponse.return_value.status = 200
    connection.getresponse.return_value.read.return_value = heartbeat
    monkeypatch.setattr(app.http.client, "HTTPConnection", Mock(return_value=connection))
    launch = Mock()
    monkeypatch.setattr(app, "open_dashboard", launch)
    if ours:
        app.start_server()
        launch.assert_called_once_with(8000)
    else:
        with pytest.raises(SystemExit, match="in use"):
            app.start_server()
        launch.assert_not_called()
    assert not app.is_scanning
    connection.close.assert_called_once()


def result(data, code=0):
    return subprocess.CompletedProcess([], code, json.dumps(data))


@pytest.mark.parametrize("outdated,expected", [
    (result({}), "up_to_date"),
    (result({"sample": {"latest": "2.0"}}, 1), "outdated"),
    (result({"error": {}}, 1), "unchecked"),
    (result({"sample": None}), "unchecked"),
    (subprocess.CompletedProcess([], 1, "bad JSON"), "unchecked"),
    (subprocess.TimeoutExpired("npm", 1), "unchecked"),
])
def test_npm_outdated_result(monkeypatch, outdated, expected):
    listing = result({"dependencies": {"sample": {"version": "1.0"}}})
    monkeypatch.setattr(app, "get_node_bin_dirs", lambda: [])
    monkeypatch.setattr(app, "get_node_version_for_npm", lambda *args, **kwargs: "")
    monkeypatch.setattr(app.os.path, "exists", lambda _: False)
    monkeypatch.setattr(app.subprocess, "run", Mock(side_effect=[listing, outdated]))
    tool, = app.get_npm_tools()
    assert tool["status"] == expected
    if expected == "unchecked":
        assert tool["latest"] == "Unknown"


@pytest.mark.parametrize("outdated,expected", [
    (result({"formulae": []}), "up_to_date"),
    (result({"formulae": [{"name": "sample", "current_version": "2"}]}), "outdated"),
    (result({}, 1), "unchecked"),
    (result({"formulae": None}), "unchecked"),
])
def test_brew_outdated_result(monkeypatch, outdated, expected):
    leaves = subprocess.CompletedProcess([], 0, "sample\n")
    info = result({"formulae": [{"name": "sample", "installed": [{"version": "1"}]}]})
    monkeypatch.setattr(app.subprocess, "run", Mock(side_effect=[leaves, info, outdated]))
    tool, = app.get_brew_formulae()
    assert tool["status"] == expected


@pytest.mark.parametrize("manager", ["uv", "pipx"])
@pytest.mark.parametrize("latest,expected", [("1.0", "up_to_date"), ("2.1", "outdated"), (None, "unchecked")])
def test_python_tools(monkeypatch, manager, latest, expected):
    if manager == "uv":
        listing = subprocess.CompletedProcess([], 0, "sample v2.0\n- sample\n")
        scan = app.get_uv_tools
    else:
        listing = result({"venvs": {"sample": {"metadata": {"main_package": {"package_version": "2.0"}}}}})
        scan = app.get_pipx_tools
    monkeypatch.setenv("PYTHONHOME", "/example/bundle")
    run = Mock(return_value=listing)
    monkeypatch.setattr(app.subprocess, "run", run)
    fetch = Mock(side_effect=TimeoutError()) if latest is None else Mock(
        return_value=io.BytesIO(json.dumps({"info": {"version": latest}}).encode())
    )
    monkeypatch.setattr(app.urllib.request, "urlopen", fetch)
    tool, = scan()
    assert tool["status"] == expected
    assert "PYTHONHOME" not in run.call_args.kwargs["env"]
    assert fetch.call_args.kwargs["context"].check_hostname


def test_node_zero_minor_caret_range():
    assert app.satisfies_node_engine("0.0.9", "^0.0")
    assert not app.satisfies_node_engine("0.1.0", "^0.0")
