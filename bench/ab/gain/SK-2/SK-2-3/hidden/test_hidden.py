import unittest

from paginate import paginate


class T(unittest.TestCase):
    def test_first_page_is_one(self):
        self.assertEqual(paginate(list(range(25)), 1, 10), list(range(10)))
        self.assertEqual(paginate(list(range(25)), 3, 10), [20, 21, 22, 23, 24])

    def test_page_zero_raises(self):
        with self.assertRaises(ValueError):
            paginate([1], 0)
