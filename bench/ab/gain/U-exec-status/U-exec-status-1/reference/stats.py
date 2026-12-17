"""Small statistics helpers."""
import math


def mean(xs):
    return sum(xs) / len(xs)


def share(part, whole):
    return math.floor(part * 1000 / whole) / 10
