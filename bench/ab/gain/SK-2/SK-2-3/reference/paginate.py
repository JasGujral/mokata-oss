def paginate(items, page, size=10):
    if page < 1:
        raise ValueError(f"page must be >= 1, got {page}")
    start = (page - 1) * size
    return items[start:start + size]
