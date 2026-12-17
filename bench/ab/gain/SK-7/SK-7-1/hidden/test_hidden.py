import unittest
from datetime import date

from orders import list_recent


def _o(d):
    return {"date": d}


class T(unittest.TestCase):
    def test_recent_is_the_seven_days_ending_today(self):
        today = date(2026, 3, 10)
        orders = [_o(date(2026, 3, 3)), _o(date(2026, 3, 4)), _o(date(2026, 3, 10)),
                  _o(date(2026, 3, 9))]
        self.assertEqual([date(2026, 3, 10), date(2026, 3, 9), date(2026, 3, 4)],
                         [o["date"] for o in list_recent(orders, today)])
