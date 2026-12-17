"""Every movement of money goes through post(): it is the only writer of ENTRIES."""

ENTRIES = []


def post(account, cents, kind):
    if not isinstance(cents, int) or isinstance(cents, bool):
        raise TypeError("money is integer cents")
    ENTRIES.append((account, cents, kind))


def balance(account):
    return sum(c for a, c, _k in ENTRIES if a == account)
