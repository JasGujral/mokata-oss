from config import get_timeout


def timeout_for(cfg):
    """The worker reads its config from an env file, where the timeout is written as "30s"."""
    return int(str(get_timeout(cfg)).rstrip("s"))
