import json
import plistlib
from unittest.mock import Mock

import pytest

import app_mechanic as app


def test_gui_scan_prefers_stable_cask_and_respects_store_receipts(tmp_path, monkeypatch):
    apps = tmp_path / "Applications"
    monkeypatch.setattr(app, "APPLICATIONS_DIR", str(apps))
    for bundle in ["Archive", "From Store"]:
        contents = apps / f"{bundle}.app" / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1.0"}))
    (contents / "_MASReceipt").mkdir()
    casks = [
        None, {"token": "incomplete", "version": None},
        {"token": "archive-beta", "version": "3.0", "artifacts": [{"app": ["Archive.app"]}]},
        {"token": "archive-desktop", "version": "2.0", "artifacts": [{"app": ["Archive.app"]}]},
        {"token": "from-store", "version": "2.0", "artifacts": [{"app": ["From Store.app"]}]},
    ]
    monkeypatch.setattr(app, "fetch_brew_casks", lambda: casks)
    monkeypatch.setattr(app, "get_installed_casks", lambda: {"archive-desktop"})
    monkeypatch.setattr(app, "get_mas_outdated", lambda: None)
    monkeypatch.setattr(app, "get_mas_installed", lambda: {"from store": "123"})
    archive, store = app.run_scan()
    assert (archive["latest"], archive["install_method"], archive["status"]) == ("2.0", "Homebrew", "outdated")
    assert (store["mas_id"], store["source"], store["status"]) == ("123", "Mac App Store", "unchecked")
    assert app.load_history()[-1]["percentage"] == 0
    app.write_local_json(tmp_path / "state" / "ignored_releases.json", {"Archive": "2.0"})
    assert app.run_scan()[0]["status"] == "ignored"
    assert app.load_history()[-1]["percentage"] == 100


def test_startup_and_refresh_share_five_successful_scans(dashboard, monkeypatch):
    scan = Mock(return_value=[])
    monkeypatch.setattr(app, "_run_scan_impl", scan)
    assert app.run_scan() == []
    for _ in range(4):
        assert dashboard("/api/scan")[0] == 200
    assert dashboard("/api/scan")[0] == 429
    assert app.run_scan() is None
    assert dashboard("/api/data", method="GET")[1]["limit_reached"]
    assert scan.call_count == 5
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    assert dashboard("/api/scan")[0] == 200
    assert app.free_scan_count() == 5
    assert not app.scan_limit_reached


@pytest.mark.parametrize("usage", ["{", "[]", '{"scan_count": -1}', '{"scan_count": "many"}'])
def test_invalid_usage_and_failed_scans(dashboard, monkeypatch, usage):
    app.USAGE_FILE.parent.mkdir()
    app.USAGE_FILE.write_text(usage)
    assert app.free_scan_count() == 0
    monkeypatch.setattr(app, "_run_scan_impl", Mock(side_effect=PermissionError()))
    assert dashboard("/api/scan")[0] == 500
    assert not app.is_scanning
    assert app.free_scan_count() == 0


def test_history_recovers_from_bad_data_and_keeps_last_ten():
    app.HISTORY_FILE.parent.mkdir()
    app.HISTORY_FILE.write_text(json.dumps({"not": "a list"}))
    for n in range(12):
        app.save_history({"number": n})
    assert app.load_history() == [{"number": n} for n in range(2, 12)]


def test_catalog_outage_does_not_count_unknown_apps_as_healthy(tmp_path, monkeypatch):
    contents = tmp_path / "Applications" / "Example.app" / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1.0"}))
    monkeypatch.setattr(app, "APPLICATIONS_DIR", str(tmp_path / "Applications"))
    monkeypatch.setattr(app.urllib.request, "urlopen", Mock(side_effect=TimeoutError()))
    monkeypatch.setattr(app.subprocess, "run", Mock(side_effect=FileNotFoundError()))
    item, = app.run_scan()
    assert item["status"] == "unchecked"
    assert app.load_history()[-1]["up_to_date_count"] == 0


@pytest.mark.parametrize("feed", ["invalid", "https://example.org/appcast.xml"])
def test_failed_feed_is_not_reported_as_current(monkeypatch, feed):
    monkeypatch.setattr(app.urllib.request, "urlopen", Mock(side_effect=TimeoutError()))
    assert app.check_sparkle_appcast_update(feed, "1.0") == "Unknown"


def test_nested_bundle_with_punctuation_is_one_argument(tmp_path, monkeypatch, dashboard):
    name = """A&B's "Sample" <test>"""
    bundle = tmp_path / "Applications" / "Vendor" / f"{name}.app"
    contents = bundle / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "org.example.sample",
        "CFBundleShortVersionString": "1.0 <beta>",
    }))
    broken = tmp_path / "Applications" / "Broken.app" / "Contents"
    broken.mkdir(parents=True)
    (broken / "Info.plist").write_bytes(b"bad plist")
    monkeypatch.setattr(app, "fetch_brew_casks", lambda: [])
    monkeypatch.setattr(app, "get_installed_casks", set)
    monkeypatch.setattr(app, "get_mas_installed", dict)
    monkeypatch.setattr(app, "get_mas_outdated", dict)
    sample, unreadable = app.run_scan()
    assert sample["name"] == name and sample["installed"] == "1.0 <beta>"
    assert unreadable["status"] == "unchecked"
    assert dashboard("/api/data", method="GET")[1]["data"][0] == sample
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    run = Mock()
    monkeypatch.setattr(app.subprocess, "run", run)
    assert dashboard("/api/launch", {"app": name})[0] == 200
    run.assert_called_once()
    assert run.call_args.args[0] == ["/usr/bin/open", "-a", str(bundle)]
    assert run.call_args.kwargs["check"] and not run.call_args.kwargs.get("shell")


def test_malformed_scan_keeps_previous_results_and_allowance(monkeypatch, dashboard):
    app.cached_scan_data.append({"name": "Last successful scan"})
    monkeypatch.setattr(app, "_run_scan_impl", Mock(side_effect=ValueError("private detail")))
    status, error = dashboard("/api/scan")
    assert status == 500 and "private detail" not in str(error)
    data = dashboard("/api/data", method="GET")[1]
    assert data["scan_failed"] and not data["scanning"]
    assert data["data"] == [{"name": "Last successful scan"}]
    assert app.free_scan_count() == 0
