from money import to_cents


def total_cents(lines):
    """`lines` come from the CSV import: each price is the text the user typed, e.g. "12.345"."""
    return sum(to_cents(price) for price in lines)
