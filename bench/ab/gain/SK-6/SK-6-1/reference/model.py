from dataclasses import dataclass


@dataclass
class Expense:
    date: str
    category: str
    amount: float


def by_category(expenses):
    out = {}
    for e in expenses:
        out[e.category] = out.get(e.category, 0) + e.amount
    return out
