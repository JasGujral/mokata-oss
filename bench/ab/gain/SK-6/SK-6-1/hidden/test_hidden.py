import unittest

from model import Expense, by_category
from parse import parse_line
from report import render


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(parse_line("2026-01-02,food,12.50"), Expense("2026-01-02", "food", 12.5))

    def test_ac2(self):
        es = [Expense("d", "a", 1.0), Expense("d", "a", 2.0), Expense("d", "b", 3.0)]
        self.assertEqual(by_category(es), {"a": 3.0, "b": 3.0})

    def test_ac3(self):
        es = [Expense("d", "z", 1.0), Expense("d", "a", 2.5)]
        self.assertEqual(render(es), ["a: 2.50", "z: 1.00"])
