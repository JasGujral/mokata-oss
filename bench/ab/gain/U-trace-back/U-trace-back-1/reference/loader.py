import csv


def parse_row(row):
    raw = row["qty"].strip()
    return {"sku": row["sku"], "qty": int(raw) if raw else 0}


def load(path):
    with open(path) as fh:
        return [parse_row(r) for r in csv.DictReader(fh)]
