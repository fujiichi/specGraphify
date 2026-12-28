"""Compare validated requirement snapshots without inferring semantic changes."""

import json

from .graph import validate

FIELDS = (
    "text",
    "check",
    "parents",
    "source",
    "targets",
    "origin",
    "rationale",
    "assumption",
    "status",
    "no_refinement",
)


def _index(rows, side):
    try:
        warnings = validate(rows)
    except ValueError as exc:
        raise ValueError(f"{side}: {exc}") from exc
    return {r["id"]: r for r in rows}, [f"{side}: {w}" for w in warnings]


def _value(row, key):
    # Order has no meaning for graph edges. Missing targets means no explicit links.
    if key in ("parents", "targets"):
        return sorted(row.get(key, []))
    return row.get(key)


def _same(left, right):
    # Python treats True == 1 and False == 0; JSON does not.
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _same(left[k], right[k]) for k in left
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(_same, left, right))
    return left == right


def compare(before, after):
    """Return the ID-based diff and structural warnings for both snapshots."""
    old, old_warnings = _index(before, "before")
    new, new_warnings = _index(after, "after")
    report = {
        "added": [new[k] for k in sorted(new.keys() - old.keys())],
        "removed_candidates": [old[k] for k in sorted(old.keys() - new.keys())],
        "changed": [],
        "source_only": [],
    }
    for key in sorted(old.keys() & new.keys()):
        fields = {}
        custom = (old[key].keys() | new[key].keys()) - {"id", *FIELDS}
        for field in FIELDS:
            left, right = _value(old[key], field), _value(new[key], field)
            if not _same(left, right):
                fields[field] = {"before": left, "after": right}
        for field in sorted(custom):
            # A side without the key is left out, so null stays an explicit value.
            sides = {
                side: row[field]
                for side, row in (("before", old[key]), ("after", new[key]))
                if field in row
            }
            if len(sides) == 1 or not _same(sides["before"], sides["after"]):
                fields[field] = sides
        if fields:
            group = "source_only" if set(fields) == {"source"} else "changed"
            report[group].append({"id": key, "fields": fields})
    return report, old_warnings + new_warnings


def format_diff(report):
    yield " ".join(f"{k}={len(v)}" for k, v in report.items())
    for group, symbol in (("added", "+"), ("removed_candidates", "-?")):
        for row in report[group]:
            yield f"{symbol} {row['id']} {json.dumps(row['text'], ensure_ascii=False)}"
    for group in ("changed", "source_only"):
        for row in report[group]:
            for field, values in row["fields"].items():
                before, after = (
                    json.dumps(values[side], ensure_ascii=False)
                    if side in values
                    else "(absent)"
                    for side in ("before", "after")
                )
                yield f"~ {row['id']} {field}: {before} -> {after}"
