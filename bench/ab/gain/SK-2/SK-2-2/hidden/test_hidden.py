import unittest

from temps import c_to_f, f_to_c


class T(unittest.TestCase):
    def test_rounded(self):
        self.assertEqual(c_to_f(36.6), 97.9)

    def test_f_to_c_kept(self):
        self.assertEqual(f_to_c(212), 100)
        self.assertEqual(f_to_c(32), 0)
