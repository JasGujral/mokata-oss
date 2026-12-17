import unittest

from fetch import fetch_with_retry


class T(unittest.TestCase):
    def test_second_try_wins(self):
        calls = []

        def get(url):
            calls.append(url)
            if len(calls) < 2:
                raise IOError("flaky")
            return "ok"
        self.assertEqual(fetch_with_retry(get, "u"), "ok")
