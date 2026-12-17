import unittest

from units import km_to_miles


class T(unittest.TestCase):
    def test_ac1(self):
        self.assertEqual(km_to_miles(1), 0.621371)
