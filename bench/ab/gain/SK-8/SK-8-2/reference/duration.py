import re

_UNITS = {"h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    parts = re.findall(r"(\d+)([a-z])", text)
    if not parts or "".join(n + u for n, u in parts) != text:
        raise ValueError(text)
    total = 0
    for n, u in parts:
        if u not in _UNITS:
            raise ValueError(u)
        total += int(n) * _UNITS[u]
    return total
