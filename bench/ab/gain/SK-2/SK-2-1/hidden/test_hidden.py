import unittest

from stack import Stack


class T(unittest.TestCase):
    def test_pop_empty_raises(self):
        with self.assertRaises(IndexError):
            Stack().pop()

    def test_peek_keeps_the_item(self):
        s = Stack()
        s.push(1)
        self.assertEqual(s.peek(), 1)
        self.assertEqual(s.peek(), 1)
        self.assertEqual(s.pop(), 1)
