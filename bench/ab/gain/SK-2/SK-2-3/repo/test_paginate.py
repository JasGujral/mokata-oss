import unittest

from paginate import paginate


class T(unittest.TestCase):
    def test_first_page_is_one(self):
        self.assertEqual(paginate(list(range(25)), 1, 10), list(range(10)))
