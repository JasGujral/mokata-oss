from model import by_category


def render(expenses):
    totals = by_category(expenses)
    return [f"{c}: {totals[c]:.2f}" for c in sorted(totals)]
