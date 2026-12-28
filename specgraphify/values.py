"""Tie a declared value to the exact place in a requirement that states it.

Nothing is inferred from equal numbers: a parameter names its place with a quote.
"""

import re
from decimal import Decimal

WIDE = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)} | {0x2212: ord("-")}
# Digits after a letter (A4), in an ID (FR-30) or in a version (v1.2) are names.
NUMBER = re.compile(
    r"(?<![0-9A-Za-z_])(?<![A-Za-z]-)(?<![0-9]\.)"
    r"(?:(?<![0-9])-)?(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])|[0-9]+)(?:\.[0-9]+)?"
)
RUN = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)*")
# 3万 or 5千 is not the number that its digits show.
SCALE = "百千万億兆"


def _plain(text):
    return text.translate(WIDE)


def _places(quote, text):
    """Where the quote occurs without cutting a number such as 130 in two."""
    runs = [m.span() for m in RUN.finditer(text)]
    found, start = [], text.find(quote)
    while start >= 0:
        end = start + len(quote)
        if all(b <= start or a >= end or (start <= a and b <= end) for a, b in runs):
            found.append((start, end))
        start = text.find(quote, start + 1)
    return found


def _find(row, item):
    """The field and places of a quote. The condition is searched only on request:
    an old number left there must not hide a changed text."""
    field = item.get("quote_from", "text")
    return field, _places(_plain(item["quote"]), _plain(row[field]))


def _numbers(text):
    return {Decimal(m[0].replace(",", "")) for m in NUMBER.finditer(_plain(text))}


def quote_state(row, item):
    """Return ok, converted, unconverted, missing, ambiguous, unreadable or mismatch."""
    field, places = _find(row, item)
    if len(places) != 1:
        return "ambiguous" if places else "missing"
    if "conversion" in item:
        # Whether the conversion is right is for people, but it must be about this quote.
        shown = _numbers(item["quote"]) <= _numbers(item["conversion"])
        return "converted" if shown else "unconverted"
    text, (start, end) = _plain(row[field]), places[0]
    inside = [m for m in NUMBER.finditer(text) if start <= m.start() and m.end() <= end]
    value = item["value"]
    if (
        len(inside) != 1
        or isinstance(value, bool)
        or not isinstance(value, (int, float))
        or text[inside[0].end() : inside[0].end() + 1] in tuple(SCALE)
        or text[max(0, inside[0].start() - 1) : inside[0].start()] in tuple(SCALE)
    ):
        return "unreadable"
    written = Decimal(inside[0][0].replace(",", ""))
    return "ok" if written == Decimal(repr(value)) else "mismatch"


def problems(row, items):
    """Describe each quote that does not support its declared value."""
    for x in items:
        if "quote" in x:
            state = quote_state(row, x)
            if state not in ("ok", "converted"):
                yield f"quote_{state} ({x.get('ref', 'no ref')}: {x['quote']})"


def unquoted(row, items):
    """Numbers in the requirement text that no parameter quotes, with context."""
    text = _plain(row["text"])
    covered = []
    for x in items:
        if "quote" in x:
            field, places = _find(row, x)
            if field == "text" and len(places) == 1:
                covered += places
    found = []
    for m in NUMBER.finditer(text):
        if not any(a <= m.start() and m.end() <= b for a, b in covered):
            before = text[max(0, m.start() - 6) : m.start()]
            found.append(f"{before}【{m[0]}】{text[m.end() : m.end() + 6]}")
    return found
