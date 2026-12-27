"""Requirements authoring and Graphify integration."""

import argparse
import json
import os
import sys
from importlib.resources import files
from pathlib import Path

from .diff import compare, format_diff
from .graph import combine, notes, undecided, validate
from .load import loads
from .parameters import files_of
from .stale import format_stale, stale
from .trace import gaps_of, matrix, trace


def read(path, unique=True):
    try:
        return loads(path.read_text(encoding="utf-8-sig"), unique)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def use_utf8_when_redirected():
    # Windows pipes default to a legacy code page, which breaks SKILL.md and briefs.
    if os.environ.get("PYTHONIOENCODING"):
        return
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def _separate(outputs, inputs):
    """Refuse to write over an input, also when it has another name."""
    for out in outputs:
        for src in filter(None, inputs):
            if out.resolve() == src.resolve() or (
                out.exists() and src.exists() and out.samefile(src)
            ):
                raise ValueError(f"output must differ from the input {src}")


def main(argv=None):
    use_utf8_when_redirected()
    p = argparse.ArgumentParser(prog="specgraphify", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    prompt = sub.add_parser(
        "prompt", help="print authoring instructions for your AI agent"
    )
    prompt.add_argument("brief", nargs="?", type=Path)
    sub.add_parser("skill", help="print SKILL.md for Codex or Claude Code")
    diff = sub.add_parser("diff", help="compare two requirement files by exact ID")
    diff.add_argument("before", type=Path, help="previous requirements JSON")
    diff.add_argument(
        "after",
        nargs="?",
        type=Path,
        default=Path("requirements.json"),
        help="new requirements JSON (default: requirements.json)",
    )
    diff.add_argument(
        "--json", action="store_true", help="print a machine-readable diff"
    )
    old = sub.add_parser(
        "stale", help="find changed requirements whose tests also pass on the old code"
    )
    old.add_argument(
        "requirements", nargs="?", type=Path, default=Path("requirements.json")
    )
    old.add_argument(
        "--code",
        type=Path,
        action="append",
        required=True,
        help="code directory or file; repeat for more than one",
    )
    old.add_argument(
        "--tests",
        type=Path,
        default=Path("tests"),
        help="unittest directory (default: tests)",
    )
    old.add_argument("--since", help="check only changes after this Git revision")
    tr = sub.add_parser(
        "trace", help="add test items to the graph and write a traceability matrix"
    )
    tr.add_argument(
        "requirements", nargs="?", type=Path, default=Path("requirements.json")
    )
    tr.add_argument("--code", type=Path, action="append", required=True)
    tr.add_argument("--tests", type=Path, default=Path("tests"))
    tr.add_argument("--items", type=Path, help="manual test items JSON")
    tr.add_argument("--since", help="check only changes after this Git revision")
    tr.add_argument("--graph", type=Path, default=Path("graphify-out/graph.json"))
    tr.add_argument(
        "-o", "--output", type=Path, default=Path("specgraphify-out"), help="directory"
    )
    for cmd, desc in [
        ("check", "validate requirements"),
        ("build", "write a Graphify-compatible graph"),
    ]:
        c = sub.add_parser(cmd, help=desc)
        c.add_argument(
            "requirements", nargs="?", type=Path, default=Path("requirements.json")
        )
    c.add_argument("--graph", type=Path, help="Graphify graph.json to extend")
    c.add_argument(
        "-o", "--output", type=Path, default=Path("specgraphify-out/graph.json")
    )
    a = p.parse_args(argv)
    missed = False
    try:
        if a.command == "skill":
            print(
                files("specgraphify").joinpath("SKILL.md").read_text(encoding="utf-8"),
                end="",
            )
            return 0
        if a.command == "prompt":
            text = (
                files("specgraphify").joinpath("prompt.md").read_text(encoding="utf-8")
            )
            if a.brief:
                text += (
                    "\n依頼文（JSON文字列）\n"
                    + json.dumps(
                        a.brief.read_text(encoding="utf-8-sig"), ensure_ascii=False
                    )
                    + "\n"
                )
            print(text, end="")
            return 0
        if a.command == "diff":
            before, after = read(a.before), read(a.after)
            report, gaps = compare(before, after)
            hints = [f"before: {n}" for n in notes(before)]
            hints += [f"after: {n}" for n in notes(after) + undecided(after)]
            if a.json:
                # PowerShell decodes pipes with a legacy code page; ASCII survives it.
                ascii_only = not sys.stdout.isatty()
                print(
                    json.dumps(
                        report, ensure_ascii=ascii_only, indent=2, allow_nan=False
                    )
                )
            else:
                print("\n".join(format_diff(report)))
        elif a.command == "stale":
            records, hints, gaps = stale(a.requirements, a.code, a.tests, a.since)
            print("\n".join(format_stale(records)))
            missed = any(r["result"] in ("not_noticed", "unclear") for r in records)
        elif a.command == "trace":
            dest, table = a.output / "graph.json", a.output / "rtm.md"
            _separate([dest, table], [a.requirements, a.items, a.graph])
            graph, hints = trace(
                a.requirements,
                read(a.graph, unique=False),
                a.code,
                a.tests,
                a.items,
                a.since,
                lambda rows: _separate([dest, table], map(Path, files_of(rows))),
            )
            a.output.mkdir(parents=True, exist_ok=True)
            dest.write_text(
                json.dumps(graph, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
            table.write_text("\n".join(matrix(graph)) + "\n", encoding="utf-8")
            gaps = gaps_of(graph)
            print(f"{table}  gaps={len(gaps)}")
        elif a.command == "check":
            rows = read(a.requirements)
            gaps = validate(rows)
            hints = notes(rows) + undecided(rows)
            print(f"requirements={len(rows)}")
        else:
            rows = read(a.requirements)
            graph = read(a.graph, unique=False) if a.graph else None
            if a.graph and graph is None:
                raise ValueError("empty Graphify input")
            merged, gaps = combine(rows, graph, a.requirements.name)
            hints = notes(rows) + undecided(rows)
            dest = a.output
            _separate([dest], [a.requirements, a.graph, *map(Path, files_of(rows))])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(
                json.dumps(merged, ensure_ascii=False, indent=2, allow_nan=False)
                + "\n",
                encoding="utf-8",
            )
            print(f"{dest}  nodes={len(merged['nodes'])} links={len(merged['links'])}")
        for n in hints:
            print(f"note: {n}", file=sys.stderr)
        for w in gaps:
            print(w, file=sys.stderr)
        return 1 if gaps or missed else 0
    except (OSError, TypeError, ValueError) as exc:
        p.error(str(exc))
