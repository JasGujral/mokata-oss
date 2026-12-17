import ledger


def charge(account, cents):
    ledger.post(account, cents, "charge")


def credit(account, cents):
    ledger.post(account, -cents, "credit")


def refund(account, cents):
    ledger.post(account, -cents, "refund")
