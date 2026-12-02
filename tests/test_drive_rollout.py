import unittest
from app_mechanic import drive_rollout_unverified


class DriveRolloutTest(unittest.TestCase):
    def test_real_catalog_differences_are_marked_unverified(self):
        for installed, catalog in [([133, 0, 2], [134, 0, 1]), ([134, 0, 1], [134, 0, 2])]:
            self.assertTrue(drive_rollout_unverified("Drive", "com.google.drivefs", installed, catalog))
        self.assertFalse(drive_rollout_unverified("Google Drive", "", [134], [134]))
        self.assertFalse(drive_rollout_unverified("Other", "", [133], [134]))
