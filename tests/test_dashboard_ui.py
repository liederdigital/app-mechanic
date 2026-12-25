import unittest
from unittest.mock import patch

import app_mechanic as app


class DashboardUITests(unittest.TestCase):
    def test_html_includes_browser_guide_fixed_table_and_unchecked_polish(self):
        sample = [
            {"name": "Google Chrome", "status": "outdated", "installed": "140.0.1", "latest": "141.0.2"},
            {"name": "Safari", "status": "up_to_date", "installed": "18.0", "latest": "18.0"},
            {"name": "Google Drive", "status": "unchecked", "installed": "133.0.2", "latest": "134.0.1"},
        ]
        with patch.object(app, "cached_scan_data", sample):
            html = app.get_html_content()

        # Health score excludes unchecked apps from denominator (1 healthy / 2 verified = 50.0%)
        # while up_to_date count remains 1 (not 2).
        self.assertIn("50.0%", html)
        self.assertIn('id="lblUpToDateCount" style="color: var(--accent-green);">1<', html)
        self.assertIn("table-layout: fixed;", html)
        self.assertIn("overflow: visible;", html)
        self.assertIn(".tooltip-popup.tooltip-right", html)
        self.assertIn('class="tooltip-popup tooltip-right"', html)
        self.assertIn(".version-cell", html)
        self.assertIn(".status-unchecked", html)
        self.assertIn('id="btnUnchecked"', html)
        self.assertIn('id="browserUpdateModal"', html)
        self.assertIn("chrome://settings/help", html)
        self.assertIn("brave://settings/help", html)
        self.assertIn("edge://settings/help", html)


def test_open_software_update_endpoint(dashboard):
    with patch.object(app.subprocess, "Popen") as popen:
        assert dashboard("/api/open_software_update") == (200, {"status": "success"})
    popen.assert_called_once_with(
        ["open", "x-apple.systempreferences:com.apple.Software-Update-Settings.extension"]
    )
