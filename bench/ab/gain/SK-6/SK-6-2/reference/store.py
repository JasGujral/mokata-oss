class Store:
    def __init__(self):
        self._stock = {}

    def add(self, sku, qty):
        self._stock[sku] = self._stock.get(sku, 0) + qty

    def get(self, sku):
        return self._stock.get(sku, 0)
