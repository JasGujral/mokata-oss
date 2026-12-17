import unittest

from stack import Stack


class T(unittest.TestCase):
    def test_peek_keeps_the_item(self):
        s = Stack()
        s.push(1)
        s.peek()
        self.assertEqual(s.pop(), 1)
