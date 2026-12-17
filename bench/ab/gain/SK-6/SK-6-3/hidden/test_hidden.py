import unittest

from calc import evaluate
from lexer import tokens


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(tokens("12 + 3*4"), ["12", "+", "3", "*", "4"])

    def test_ac2(self):
        self.assertEqual(evaluate("12+3*4"), 24)
        self.assertEqual(evaluate("10-6/2"), 7)

    def test_ac3(self):
        with self.assertRaises(ZeroDivisionError):
            evaluate("8/0")
