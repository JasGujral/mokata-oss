from util import strip_currency


def parse_price(text):
    return float(strip_currency(text).split(",")[0])
