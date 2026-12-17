def summary(orders):
    return sum(o["qty"] for o in orders)
