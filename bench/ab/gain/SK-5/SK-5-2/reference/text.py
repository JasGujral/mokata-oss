import re


def slugify(title, sep="-"):
    return re.sub(r"[^a-z0-9]+", sep, title.lower()).strip(sep)
