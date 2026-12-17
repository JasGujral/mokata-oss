import unittest

from roman import to_roman


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(to_roman(4), "IV")
        self.assertEqual(to_roman(9), "IX")
        self.assertEqual(to_roman(1994), "MCMXCIV")

    def test_ac2(self):
        for n in (0, 4000):
            with self.assertRaises(ValueError):
                to_roman(n)
