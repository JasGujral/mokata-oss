import unittest

from loader import load, parse_row
from report import summary


class T(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(parse_row({"sku": "b", "qty": ""})["qty"], 0)
        self.assertEqual(parse_row({"sku": "b", "qty": " "})["qty"], 0)

    def test_symptom(self):
        self.assertEqual(summary(load("orders.csv")), 5)
