from datetime import timedelta

from settings import RECENT_DAYS


def list_recent(orders, today):
    first = today - timedelta(days=RECENT_DAYS - 1)
    kept = [o for o in orders if first <= o["date"] <= today]
    return sorted(kept, key=lambda o: o["date"], reverse=True)
