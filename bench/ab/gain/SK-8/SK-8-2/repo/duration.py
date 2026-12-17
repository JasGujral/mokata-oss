def parse_duration(text):
    units = {"s": 1, "m": 60}
    unit = text[-1]
    if unit not in units:
        raise ValueError(unit)
    return int(text[:-1]) * units[unit]
