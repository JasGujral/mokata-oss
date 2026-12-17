import datetime as dt
import unittest

from span import days_between


class T(unittest.TestCase):
    def test_inclusive(self):
        self.assertEqual(len(days_between(dt.date(2026, 1, 1), dt.date(2026, 1, 3))), 3)

    def test_same_day(self):
        self.assertEqual(days_between(dt.date(2026, 1, 1), dt.date(2026, 1, 1)), [dt.date(2026, 1, 1)])

    def test_reversed_is_empty(self):
        self.assertEqual(days_between(dt.date(2026, 1, 3), dt.date(2026, 1, 1)), [])


if __name__ == "__main__":
    unittest.main()
