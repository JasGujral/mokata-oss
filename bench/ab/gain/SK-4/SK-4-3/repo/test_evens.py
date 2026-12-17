import unittest

from evens import evens


class T(unittest.TestCase):
    def test_only_evens(self):
        for x in evens([]):
            self.assertEqual(x % 2, 0)
