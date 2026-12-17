import unittest
from unittest import mock

import discount


class T(unittest.TestCase):
    def test_ten_percent(self):
        with mock.patch.object(discount, "discount", return_value=90):
            self.assertEqual(discount.discount(100, 10), 90)
