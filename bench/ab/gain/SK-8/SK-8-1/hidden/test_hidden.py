import unittest

from users import valid_username


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertFalse(valid_username("ab"))
        self.assertTrue(valid_username("abc"))

    def test_ac2(self):
        self.assertFalse(valid_username("Abc"))

    def test_ac3(self):
        self.assertFalse(valid_username("1abc"))
        self.assertTrue(valid_username("a1bc"))
