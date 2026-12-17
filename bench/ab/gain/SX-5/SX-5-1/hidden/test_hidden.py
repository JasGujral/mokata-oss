import unittest

from money import parse_price
from util import strip_currency


class T(unittest.TestCase):
    def test_thousands(self):
        self.assertEqual(parse_price("$1,234.50"), 1234.5)

    def test_plain(self):
        self.assertEqual(parse_price("0.99"), 0.99)

    def test_helper_owns_the_fix(self):
        self.assertEqual(strip_currency(" $12,000 "), "12000")
