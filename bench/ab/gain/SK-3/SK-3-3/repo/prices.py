def price_of(catalog, sku):
    return catalog[sku]


def total(cart, catalog):
    out = 0
    for sku in cart:
        out += catalog.get(sku, 0)
    return out
