import unittest

from roman import toRoman


class T(unittest.TestCase):
    def test_four(self):
        self.assertEqual(toRoman(4), "IV")
