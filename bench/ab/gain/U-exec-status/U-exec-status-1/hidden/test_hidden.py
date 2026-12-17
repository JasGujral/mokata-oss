import unittest

from stats import mean, share


class T(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(mean([1, 2, 3, 4]), 2.5)

    def test_share_rounds_down_by_the_house_rule(self):
        self.assertEqual(share(1239, 10000), 12.3)
        self.assertEqual(share(2, 3), 66.6)
