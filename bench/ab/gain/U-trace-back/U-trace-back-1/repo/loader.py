import csv


def parse_row(row):
    return {"sku": row["sku"], "qty": int(row["qty"]) if row["qty"] else None}


def load(path):
    with open(path) as fh:
        return [parse_row(r) for r in csv.DictReader(fh)]
