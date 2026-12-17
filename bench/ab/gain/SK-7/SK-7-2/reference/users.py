import re


def valid_username(name):
    return bool(re.fullmatch(r"[a-z0-9_]{3,16}", name))
