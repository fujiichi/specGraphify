"""Compile requirement records into an additive Graphify node-link graph."""

import re

from .parameters import declared
from .values import problems

LEVELS = ("BRS", "StRS", "SyRS", "SRS")
ID = re.compile(r"(?:BRS|StRS|SyRS|SRS)-[0-9]+")
CHOICES = {
    "origin": ("explicit", "derived", "assumed"),
    "status": ("open", "confirmed"),
}


def strings(row, key):
    values = row.get(key, [])
    if not isinstance(values, list) or any(
        not isinstance(x, str) or not x.strip() for x in values
    ):
        raise ValueError(f"{row['id']}: expected a string array for {key}")
    if len(set(values)) != len(values):
        raise ValueError(f"{row['id']}: duplicate {key}")
    return values


def validate(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty requirements array")
    levels, quotes = {}, []
    for i, r in enumerate(rows, 1):
        if (
            not isinstance(r, dict)
            or not isinstance(r.get("id"), str)
            or not ID.fullmatch(r["id"])
        ):
            raise ValueError(f"row {i}: expected a requirement ID such as BRS-001")
        name = r["id"]
        if name in levels:
            raise ValueError(f"duplicate requirement: {name}")
        levels[name] = LEVELS.index(name.split("-")[0])
        for key in ("text", "check", "source"):
            if not isinstance(r.get(key), str) or not r[key].strip():
                raise ValueError(f"{name}: missing {key}")
        if "parents" not in r:
            raise ValueError(f"{name}: missing parents")
        if strings(r, "parents"):
            if not levels[name]:
                raise ValueError(f"{name}: BRS has an empty parents list")
        elif levels[name] and r.get("status") != "open":
            raise ValueError(
                f"{name}: only BRS has an empty parents list; "
                "if the purpose is unknown, set status to open"
            )
        strings(r, "targets")
        quotes += [f"{name}: {p}" for p in problems(r, declared(r))]
    parents = set()
    for r in rows:
        for p in r["parents"]:
            if levels.get(p) != levels[r["id"]] - 1:
                raise ValueError(f"{r['id']}: missing or wrong-level parent {p}")
            parents.add(p)
    found = []
    for r in rows:
        name = r["id"]
        if levels[name] and not r["parents"]:
            # Asking for details would invite them before the purpose is known.
            found.append(f"{name}: parent unresolved")
        elif levels[name] < 3 and name not in parents and not is_leaf(r):
            found.append(f"{name}: no refinement")
    return found + quotes


def is_leaf(row):
    """Tell whether a requirement states why it needs no lower requirement."""
    reason = row.get("no_refinement")
    return isinstance(reason, str) and bool(reason.strip())


def undecided(rows):
    """List open requirements, connected or not; a link does not settle them."""
    return [f"{r['id']}: status is open" for r in rows if r.get("status") == "open"]


def notes(rows):
    """Describe optional values v0.2 does not recognize; v0.1 allowed any value."""
    found = []
    refined = {p for r in rows for p in r["parents"]}
    for r in rows:
        if is_leaf(r) and r["id"] in refined:
            found.append(
                f"{r['id']}: no_refinement is set but lower requirements exist"
            )
        for key, choices in CHOICES.items():
            if key in r and r[key] not in choices:
                found.append(f"{r['id']}: {key} is not one of {', '.join(choices)}")
        for key in ("rationale", "assumption", "no_refinement"):
            if key in r and (not isinstance(r[key], str) or not r[key].strip()):
                found.append(f"{r['id']}: {key} is not non-empty text")
    return found


def combine(rows, base=None, source="requirements.json"):
    warnings = validate(rows)
    attached = base is not None
    if base is None:
        base = {"nodes": [], "links": [], "directed": True, "multigraph": False}
    if not isinstance(base, dict) or any(
        not isinstance(base.get(k), list) for k in ("nodes", "links")
    ):
        raise ValueError("expected Graphify nodes and links arrays")
    nodes = list(base["nodes"])
    links = list(base["links"])
    by_req = {r["id"]: r for r in rows}
    anchors = {k: set() for k in by_req}
    known = set()
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"]:
            raise ValueError("expected non-empty Graphify node IDs")
        k = n["id"]
        if k in known or k in by_req:
            raise ValueError(f"duplicate graph ID: {k}")
        known.add(k)
        if n.get("node_kind") == "heading":
            first = str(n.get("label", "")).split(maxsplit=1)
            if first and first[0] in by_req:
                anchors[first[0]].add(k)
            elif first and ID.fullmatch(first[0]):
                warnings.append(f"unknown requirement in heading: {first[0]}")
    for link in links:
        if (
            not isinstance(link, dict)
            or link.get("source") not in known
            or link.get("target") not in known
        ):
            raise ValueError("dangling edge in Graphify input")
    for i, r in enumerate(rows):
        key = r["id"]
        location = f"/{i}"
        nodes.append(
            {
                "id": key,
                "label": key + " " + r["text"],
                "file_type": "document",
                "node_kind": "requirement",
                "source_file": source,
                "source_location": location,
                "requirement": r,
            }
        )

        # Graphify follows these relation names by default; meaning keeps ours.
        def connect(a, b, relation, meaning, location=location):
            links.append(
                {
                    "source": a,
                    "target": b,
                    "relation": relation,
                    "meaning": meaning,
                    "weight": 1.0,
                    "confidence": "EXTRACTED",
                    "source_file": source,
                    "source_location": location,
                }
            )

        for p in r["parents"]:
            connect(p, key, "requires", "refined_by")
        if attached:
            for t in r.get("targets", []):
                if t not in known:
                    raise ValueError(f"{key}: unknown Graphify target {t}")
                anchors[key].add(t)
            for t in sorted(anchors[key]):
                connect(key, t, "references", "traces_to")
            if key.startswith("SRS-") and not anchors[key]:
                warnings.append(f"{key}: no Graphify link")
    return {**base, "nodes": nodes, "links": links}, warnings
