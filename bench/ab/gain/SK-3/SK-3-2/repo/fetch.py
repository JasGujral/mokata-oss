import logging

log = logging.getLogger(__name__)


def fetch_with_retry(get, url, tries=3):
    for attempt in range(tries):
        try:
            return get(url)
        except IOError as exc:
            log.warning("attempt %d failed: %s", attempt, exc)
    return ""
