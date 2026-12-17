import unittest

from users import valid_username


class T(unittest.TestCase):
    def test_the_limit_is_sixteen(self):
        self.assertTrue(valid_username("a" * 16))
        self.assertFalse(valid_username("a" * 17))
        self.assertFalse(valid_username("ab"))

    def test_characters(self):
        self.assertTrue(valid_username("a_1"))
        self.assertFalse(valid_username("Abc"))
