import re


def tokens(text):
    return re.findall(r"\d+|[+*/-]", text.replace(" ", ""))
