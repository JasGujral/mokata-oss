import json

DEFAULTS = {"workers": 4}


def load_config(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return dict(DEFAULTS)
