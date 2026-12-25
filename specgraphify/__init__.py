"""Requirements authoring and Graphify integration."""

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path

from .graph import combine, validate


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main(argv=None):
    p = argparse.ArgumentParser(prog="specgraphify", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    prompt = sub.add_parser(
        "prompt", help="print authoring instructions for your AI agent"
    )
    prompt.add_argument("brief", nargs="?", type=Path)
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
    try:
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
        rows = read(a.requirements)
        if a.command == "check":
            gaps = validate(rows)
            print(f"requirements={len(rows)}")
        else:
            graph = read(a.graph) if a.graph else None
            if a.graph and graph is None:
                raise ValueError("empty Graphify input")
            merged, gaps = combine(rows, graph, a.requirements.name)
            dest = a.output
            for src in [a.requirements, a.graph]:
                if src and (
                    src.resolve() == dest.resolve()
                    or (dest.exists() and dest.samefile(src))
                ):
                    raise ValueError("output must differ from both inputs")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(
                json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"{dest}  nodes={len(merged['nodes'])} links={len(merged['links'])}")
        for w in gaps:
            print(w, file=sys.stderr)
        return 1 if gaps else 0
    except (OSError, TypeError, ValueError) as exc:
        p.error(str(exc))
