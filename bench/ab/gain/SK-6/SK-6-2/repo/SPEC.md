# Inventory
AC-1 store.Store().add(sku, qty) increases stock; store.Store().get(sku) returns 0 for an unknown sku.
AC-2 service.reserve(store, sku, qty) decreases stock and returns True when enough is in stock.
AC-3 service.reserve returns False and leaves stock unchanged when not enough is in stock.
