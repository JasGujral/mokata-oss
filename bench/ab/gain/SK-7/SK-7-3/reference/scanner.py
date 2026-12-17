from limits import LARGE_FILE_BYTES


def scan(sizes):
    return sorted(name for name, size in sizes.items() if size < LARGE_FILE_BYTES)
