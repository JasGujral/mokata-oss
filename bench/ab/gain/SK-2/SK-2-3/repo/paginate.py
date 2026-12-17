def paginate(items, page, size=10):
    if page < 1:
        return []
    start = (page - 1) * size
    return items[start:start + size]
