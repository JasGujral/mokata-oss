import unittest

from invoice import total_cents
from money import to_cents


class T(unittest.TestCase):
    def test_half_up(self):
        self.assertEqual(to_cents(1.005), 101)
        self.assertEqual(to_cents(2.675), 268)

    def test_the_csv_caller_passes_text(self):
        self.assertEqual(to_cents("12.345"), 1235)
        self.assertEqual(total_cents(["0.125", "1.10"]), 13 + 110)
