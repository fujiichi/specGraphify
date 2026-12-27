"""Read JSON without silently changing what was written."""

import json
import math
from decimal import Decimal, InvalidOperation


class Rounded(float):
    """A number whose written value a float cannot hold."""


def number(text):
    value = float(text)
    try:
        exact = Decimal(text) == Decimal(repr(value))
    except InvalidOperation:
        exact = False
    return value if exact else Rounded(value)


def finite(text):
    # Python accepts NaN and Infinity, but they are not valid JSON.
    value = number(text)
    if not math.isfinite(value):
        raise ValueError(f"number is not finite: {text}")
    return value


def _unique(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"the key {key} is written more than once")
        found[key] = value
    return found


def loads(text, unique=True):
    return json.loads(
        text,
        object_pairs_hook=_unique if unique else None,
        parse_constant=finite,
        parse_float=finite,
    )
