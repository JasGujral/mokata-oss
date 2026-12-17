def strip_currency(text):
    return text.strip().lstrip("$").replace(",", "")
