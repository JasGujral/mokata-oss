import unittest

from files import file_name
from text import slugify


class T(unittest.TestCase):
    def test_no_edge_dash(self):
        self.assertEqual(slugify(" Hello world! "), "hello-world")

    def test_the_export_caller_uses_underscores(self):
        self.assertEqual(file_name(" Q3 report! "), "q3_report.csv")
        self.assertEqual(slugify("-a b-", sep="_"), "a_b")
