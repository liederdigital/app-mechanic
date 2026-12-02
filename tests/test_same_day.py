import unittest
from app_mechanic import different_same_day_build


class SameDayBuildTests(unittest.TestCase):
    def test_only_a_distinct_newer_build_on_the_same_day_needs_cohort_verification(self):
        def check(installed, catalog):
            return different_same_day_build("ChatGPT", "", installed, catalog)
        self.assertTrue(check([26, 1029, 61003], [26, 1029, 70936]))
        self.assertFalse(check([26, 1029, 61003], [26, 1029, 61003]))
        self.assertFalse(check([26, 1029, 70936], [26, 1029, 61003]))
        self.assertFalse(check([26, 1029, 61003], [26, 1030, 70936]))
        self.assertFalse(different_same_day_build("Other", "", [26, 1029, 1], [26, 1029, 2]))
