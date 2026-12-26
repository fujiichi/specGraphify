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
        for field in (*FIELDS, *sorted(custom)):
            left, right = _value(old[key], field), _value(new[key], field)
            if left != right:
                fields[field] = {"before": left, "after": right}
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
                before = json.dumps(values["before"], ensure_ascii=False)
                after = json.dumps(values["after"], ensure_ascii=False)
                yield f"~ {row['id']} {field}: {before} -> {after}"
