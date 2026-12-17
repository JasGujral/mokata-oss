import datetime


def days_between(start, end):
    out = []
    d = start
    while d <= end:
        out.append(d)
        d += datetime.timedelta(days=1)
    return out
