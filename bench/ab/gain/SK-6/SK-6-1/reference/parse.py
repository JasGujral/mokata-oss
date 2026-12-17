from model import Expense


def parse_line(line):
    date, category, amount = line.strip().split(",")
    return Expense(date, category, float(amount))
