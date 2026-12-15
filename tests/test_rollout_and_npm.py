import json
import unittest
from unittest.mock import patch, MagicMock

from app_mechanic import (
    build_npm_update_cmd,
    get_npm_tools,
    google_earth_rollout_unverified,
    satisfies_node_engine,
)


class GoogleEarthRolloutTest(unittest.TestCase):
    def test_manual_same_patch_build_drift_is_unverified(self):
        self.assertTrue(
            google_earth_rollout_unverified(
                "Google Earth Pro",
                "com.Google.GoogleEarthPro",
                [7, 3, 7, 1327],
                [7, 3, 7, 1463],
                "Manual / OS",
            )
        )
        self.assertTrue(
            google_earth_rollout_unverified(
                "Earth",
                "com.google.googleearthpro",
                [7, 3, 7, 1327],
                [7, 3, 7, 1463],
                "Manual / OS",
            )
        )

    def test_homebrew_or_minor_bump_or_equal_is_not_unverified(self):
        self.assertFalse(
            google_earth_rollout_unverified(
                "Google Earth Pro",
                "com.Google.GoogleEarthPro",
                [7, 3, 7, 1327],
                [7, 3, 7, 1463],
                "Homebrew",
            )
        )
        self.assertFalse(
            google_earth_rollout_unverified(
                "Google Earth Pro",
                "com.Google.GoogleEarthPro",
                [7, 3, 7, 1327],
                [7, 3, 8, 100],
                "Manual / OS",
            )
        )
        self.assertFalse(
            google_earth_rollout_unverified(
                "Google Earth Pro",
                "com.Google.GoogleEarthPro",
                [7, 3, 7, 1463],
                [7, 3, 7, 1463],
                "Manual / OS",
            )
        )
        self.assertFalse(
            google_earth_rollout_unverified(
                "Other App",
                "com.example.other",
                [7, 3, 7, 1327],
                [7, 3, 7, 1463],
                "Manual / OS",
            )
        )


class NpmNodeEngineTests(unittest.TestCase):
    def test_semver_engine_ranges(self):
        self.assertFalse(satisfies_node_engine("v22.24.0", ">=24.0.0"))
        self.assertTrue(satisfies_node_engine("v24.0.0", ">=24.0.0"))
        self.assertTrue(satisfies_node_engine("v22.24.0", ">=22.22"))
        self.assertTrue(satisfies_node_engine("v22.24.0", "^20.17.0 || >=22.9.0"))
        self.assertFalse(satisfies_node_engine("v20.10.0", "^20.17.0 || >=22.9.0"))
        self.assertTrue(satisfies_node_engine("v22.24.0", "~22.24.0"))
        self.assertFalse(satisfies_node_engine("v22.25.0", "~22.24.0"))
        self.assertTrue(satisfies_node_engine("v22.24.0", "22.x"))
        self.assertFalse(satisfies_node_engine("v22.24.0", ">=18 <22"))
        self.assertTrue(satisfies_node_engine("v22.24.0", "18.0.0 - 22.x"))
        self.assertFalse(satisfies_node_engine("v24.1.0", "18.0.0 - 22.x"))
        self.assertTrue(satisfies_node_engine("v22.24.0", "*"))
        self.assertTrue(satisfies_node_engine("v22.24.0", ""))
        self.assertTrue(satisfies_node_engine("v22.24.0", "unparseable-range"))

    def test_npm_update_cmd_avoids_force(self):
        cmd = build_npm_update_cmd("n8n")
        self.assertEqual(cmd, "npm install -g n8n@latest")
        self.assertNotIn("--force", cmd)

    def test_get_npm_tools_marks_incompatible_node_engine_unchecked(self):
        def make_res(stdout, rc=0):
            m = MagicMock()
            m.returncode = rc
            m.stdout = stdout
            return m

        ls_json = json.dumps({"dependencies": {"n8n": {"version": "2.35.7"}}})
        outdated_json = json.dumps({"n8n": {"current": "2.35.7", "latest": "2.50.9"}})

        def fake_run(cmd, **kwargs):
            if cmd[1:3] == ["ls", "-g"]:
                return make_res(ls_json)
            if cmd[1:3] == ["outdated", "-g"]:
                return make_res(outdated_json, rc=1)
            if cmd[1] == "--version":
                return make_res("v22.24.0\n")
            if cmd[1] == "view":
                return make_res(json.dumps(">=24.0.0"))
            return make_res("", rc=1)

        with patch("app_mechanic.get_node_bin_dirs", return_value=[]), \
             patch("app_mechanic.os.path.exists", side_effect=lambda p: p == "/opt/homebrew/bin/npm" or p == "/opt/homebrew/bin/node"), \
             patch("app_mechanic.os.access", return_value=True), \
             patch("app_mechanic.os.path.realpath", side_effect=lambda p: p), \
             patch("app_mechanic.subprocess.run", side_effect=fake_run):
            tools = get_npm_tools()

        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "n8n")
        self.assertEqual(tools[0]["status"], "unchecked")
        self.assertIn("requires Node >=24.0.0", tools[0]["source"])
        self.assertIn("v22.24.0", tools[0]["source"])

    def test_get_npm_tools_marks_compatible_node_engine_outdated(self):
        def make_res(stdout, rc=0):
            m = MagicMock()
            m.returncode = rc
            m.stdout = stdout
            return m

        ls_json = json.dumps({"dependencies": {"n8n": {"version": "2.35.7"}}})
        outdated_json = json.dumps({"n8n": {"current": "2.35.7", "latest": "2.50.9"}})

        def fake_run(cmd, **kwargs):
            if cmd[1:3] == ["ls", "-g"]:
                return make_res(ls_json)
            if cmd[1:3] == ["outdated", "-g"]:
                return make_res(outdated_json, rc=1)
            if cmd[1] == "--version":
                return make_res("v24.1.0\n")
            if cmd[1] == "view":
                return make_res(json.dumps(">=24.0.0"))
            return make_res("", rc=1)

        with patch("app_mechanic.get_node_bin_dirs", return_value=[]), \
             patch("app_mechanic.os.path.exists", side_effect=lambda p: p == "/opt/homebrew/bin/npm" or p == "/opt/homebrew/bin/node"), \
             patch("app_mechanic.os.access", return_value=True), \
             patch("app_mechanic.os.path.realpath", side_effect=lambda p: p), \
             patch("app_mechanic.subprocess.run", side_effect=fake_run):
            tools = get_npm_tools()

        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["status"], "outdated")
        self.assertEqual(tools[0]["source"], "NPM Global")

    def test_get_npm_tools_ignores_lower_latest_version(self):
        def make_res(stdout, rc=0):
            m = MagicMock()
            m.returncode = rc
            m.stdout = stdout
            return m

        ls_json = json.dumps({"dependencies": {"n8n": {"version": "2.50.11"}}})
        outdated_json = json.dumps({"n8n": {"current": "2.50.11", "latest": "1.123.109"}})

        def fake_run(cmd, **kwargs):
            if cmd[1:3] == ["ls", "-g"]:
                return make_res(ls_json)
            if cmd[1:3] == ["outdated", "-g"]:
                return make_res(outdated_json, rc=1)
            if cmd[1] == "--version":
                return make_res("v24.24.0\n")
            return make_res("", rc=1)

        with patch("app_mechanic.get_node_bin_dirs", return_value=[]), \
             patch("app_mechanic.os.path.exists", side_effect=lambda p: p == "/opt/homebrew/bin/npm" or p == "/opt/homebrew/bin/node"), \
             patch("app_mechanic.os.access", return_value=True), \
             patch("app_mechanic.os.path.realpath", side_effect=lambda p: p), \
             patch("app_mechanic.subprocess.run", side_effect=fake_run):
            tools = get_npm_tools()

        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["status"], "up_to_date")
        self.assertEqual(tools[0]["latest"], "2.50.11")


if __name__ == "__main__":
    unittest.main()
