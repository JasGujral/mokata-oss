import unittest

from words import word_count


class T(unittest.TestCase):
    def test_apostrophe(self):
        self.assertEqual(word_count("don't stop"), 2)

    def test_digits(self):
        self.assertEqual(word_count("route 66 west"), 3)

    def test_hyphen(self):
        self.assertEqual(word_count("well-known fact"), 2)

    def test_empty(self):
        self.assertEqual(word_count("  "), 0)
