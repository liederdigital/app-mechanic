import subprocess
import unittest
from unittest.mock import patch
import app_mechanic as app


class MasTests(unittest.TestCase):
    def test_unavailable_differs_from_successful_empty_check(self):
        with patch.object(app.subprocess, "run", side_effect=FileNotFoundError()):
            self.assertIsNone(app.get_mas_outdated())
        for code, output, expected in [(0, "", {}), (1, "", None), (0, "unexpected format", None)]:
            with patch.object(app.subprocess, "run", return_value=subprocess.CompletedProcess([], code, output)):
                self.assertEqual(app.get_mas_outdated(), expected)
    def test_valid_updates_remain_actionable(self):
        with patch.object(app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "123 Sample (1.0 -> 1.1)")):
            self.assertEqual(app.get_mas_outdated()["sample"]["latest"], "1.1")
