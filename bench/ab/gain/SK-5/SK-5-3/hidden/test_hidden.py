import unittest

from config import get_timeout
from worker import timeout_for


class T(unittest.TestCase):
    def test_default(self):
        self.assertEqual(get_timeout({}), 10)
        self.assertEqual(get_timeout({"timeout": 5}), 5)

    def test_the_worker_caller_still_works(self):
        self.assertEqual(timeout_for({"timeout": "30s"}), 30)
        self.assertEqual(timeout_for({}), 10)
