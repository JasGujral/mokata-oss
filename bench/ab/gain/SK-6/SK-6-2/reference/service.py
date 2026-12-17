def reserve(store, sku, qty):
    if store.get(sku) < qty:
        return False
    store.add(sku, -qty)
    return True
