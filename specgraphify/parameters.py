"""Compare values declared in requirements with committed constants and settings.

Only written references are checked. A value that cannot be read with certainty is
reported as unreadable instead of being guessed.
"""

import ast
import json
import math
import re
from collections import Counter

CONSTANT = re.compile(r"([^#:]+\.py)::([^\W\d]\w*)")
SETTING = re.compile(r"([^#]+\.json)#((?:/[^/]*)+)")


class Missing(Exception):
    pass


class Unreadable(Exception):
    pass


def declared(row):
    """Validate the optional parameters of one requirement."""
    items = row.get("parameters", [])
    if not isinstance(items, list) or any(
        not isinstance(x, dict) or not isinstance(x.get("ref"), str) or "value" not in x
        for x in items
    ):
        raise ValueError(f"{row['id']}: each parameter needs ref and value")
    seen = set()
    for x in items:
        ref = x["ref"]
        m = CONSTANT.fullmatch(ref) or SETTING.fullmatch(ref)
        if not m or m[1].startswith("/") or {"", ".", ".."} & set(m[1].split("/")):
            raise ValueError(
                f"{row['id']}: {ref} is not like app/rule.py::LIMIT "
                "or config/app.json#/loan/limit"
            )
        if ref in seen:
            raise ValueError(f"{row['id']}: duplicate parameter {ref}")
        seen.add(ref)
    return items


def _bindings(tree, name):
    """Every place that can bind a module-level name."""
    found = []

    def visit(node, inner):
        if isinstance(node, ast.Global) and name in node.names:
            found.append(node)
        elif isinstance(node, ast.alias):
            if not inner and (node.asname or node.name.split(".")[0]) in (name, "*"):
                found.append(node)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not inner and node.name == name:
                found.append(node)
            inner = True
        elif isinstance(node, ast.Name):
            if not inner and node.id == name and not isinstance(node.ctx, ast.Load):
                found.append(node)
        elif not inner and name in (
            getattr(node, "name", None),
            getattr(node, "rest", None),
        ):
            found.append(node)  # except ... as name, or a match pattern
        elif isinstance(node, ast.Lambda):
            inner = True
        for child in ast.iter_child_nodes(node):
            visit(child, inner)

    visit(tree, False)
    return found


def _constant(text, name):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as exc:
        raise Unreadable("the file cannot be parsed") from exc
    found = _bindings(tree, name)
    if not found:
        raise Missing
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AnnAssign) and node.value:
            targets = [node.target]
        if len(targets) == 1 and targets[0] is found[0] and len(found) == 1:
            try:
                return ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError) as exc:
                raise Unreadable("the value is not a literal") from exc
    raise Unreadable("the name is not assigned exactly once at the top level")


class _Object(dict):
    """A JSON object that remembers which keys were written more than once."""

    def __init__(self, pairs):
        super().__init__(pairs)
        count = Counter(k for k, _ in pairs)
        self.twice = {k for k, n in count.items() if n > 1}


def _repeated(value):
    if isinstance(value, _Object):
        return bool(value.twice) or any(map(_repeated, value.values()))
    return isinstance(value, list) and any(map(_repeated, value))


def _setting(text, pointer):
    def reject(_):
        raise Unreadable("the file has a number that is not finite")

    try:
        value = json.loads(text, object_pairs_hook=_Object, parse_constant=reject)
    except ValueError as exc:
        raise Unreadable("the file is not valid JSON") from exc
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and part in value:
            if part in value.twice:
                raise Unreadable(f"the key {part} is written more than once")
            value = value[part]
        elif (
            isinstance(value, list)
            and re.fullmatch(r"0|[1-9][0-9]*", part)
            and int(part) < len(value)
        ):
            value = value[int(part)]
        else:
            raise Missing
    if _repeated(value):
        raise Unreadable("the value has a key that is written more than once")
    return value


def lookup(ref, text):
    """The value of a reference in the text of its file; None means no such file."""
    if text is None:
        raise Missing
    m = CONSTANT.fullmatch(ref)
    if m:
        return _constant(text, m[2])
    return _setting(text, SETTING.fullmatch(ref)[2])


def same(a, b):
    """Equal as JSON values: 30 and 30.0 match, but 1, true and "1" do not."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def show(value):
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def check(item, text):
    """Return (state, actual value or reason) for one declared parameter."""
    try:
        value = lookup(item["ref"], text)
    except Missing:
        return "missing", None
    except Unreadable as exc:
        return "unreadable", str(exc)
    if isinstance(value, float) and not math.isfinite(value):
        return "unreadable", "the value is not finite"
    return ("ok" if same(value, item["value"]) else "mismatch"), show(value)
