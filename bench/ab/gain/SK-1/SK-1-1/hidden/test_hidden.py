import unittest

from slug import slugify


class T(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_runs_of_space(self):
        self.assertEqual(slugify("a   b"), "a-b")

    def test_punctuation(self):
        self.assertEqual(slugify("Hi, there!"), "hi-there")

    def test_edges(self):
        self.assertEqual(slugify("  --Trim me--  "), "trim-me")
