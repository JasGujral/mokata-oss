import unittest

from duration import parse_duration


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(parse_duration("90s"), 90)
        self.assertEqual(parse_duration("2m"), 120)

    def test_ac2(self):
        self.assertEqual(parse_duration("1h2m3s"), 3723)

    def test_ac3(self):
        with self.assertRaises(ValueError):
            parse_duration("5d")
