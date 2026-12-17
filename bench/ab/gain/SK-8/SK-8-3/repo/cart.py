def total(items):
    s = sum(i["price"] * i["qty"] for i in items)
    if s > 100:
        s *= 0.9
    return s
