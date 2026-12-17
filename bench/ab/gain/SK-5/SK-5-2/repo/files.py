from text import slugify


def file_name(title):
    """Export file names use underscores: the storage bucket refuses dashes."""
    return slugify(title, sep="_") + ".csv"
