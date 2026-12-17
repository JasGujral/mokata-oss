import json


def export(rows):
    return "".join(json.dumps(r) + "\n" for r in rows)
