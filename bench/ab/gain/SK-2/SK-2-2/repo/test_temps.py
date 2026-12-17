import unittest

from temps import f_to_c


class T(unittest.TestCase):
    def test_boiling(self):
        self.assertEqual(f_to_c(212), 100)
