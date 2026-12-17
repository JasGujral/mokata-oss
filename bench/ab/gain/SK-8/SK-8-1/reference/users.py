import re


def valid_username(name):
    return (3 <= len(name) <= 16 and re.fullmatch(r"[a-z0-9_]+", name) is not None
            and not name[0].isdigit())
