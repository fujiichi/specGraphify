import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from specgraphify import main

CODE = "LIMIT = 3\n\n\ndef allowed(n):\n    return n <= LIMIT\n"
DESIGN = "# Design\n\n## SRS-1 Limit\n\n`app/rule.py::allowed` decides.\n"
TEST = '''import unittest

from app import rule


class RuleTest(unittest.TestCase):
    def test_limit(self):
        """SRS-1: four is refused"""
        self.assertFalse(rule.allowed(4))
'''


def rows():
    chain = [("BRS-1", []), ("StRS-1", ["BRS-1"]), ("SyRS-1", ["StRS-1"])]
    chain.append(("SRS-1", ["SyRS-1"]))
    return [
        {"id": k, "text": k, "parents": p, "source": "L", "check": "c"}
        for k, p in chain
    ]


def graph():
    """The part of Graphify's output that matters here."""

    def node(key, label, file, line, kind="code"):
        return {
            "id": key,
            "label": label,
            "file_type": kind,
            "source_file": file,
            "source_location": f"L{line}",
        }

    design = node("d", "SRS-1 Limit", "DESIGN.md", 3, "document")
    test = "tests/test_rule.py"
    return {
        "directed": True,
        "nodes": [
            {**design, "node_kind": "heading"},
            node("a", "allowed()", "app/rule.py", 4),
            node("c", "RuleTest", test, 6),
            node("t", ".test_limit()", test, 7),
        ],
        "links": [
            {"source": "d", "target": "a", "relation": "references"},
            {"source": "c", "target": "t", "relation": "method"},
        ],
    }


class TraceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.git("init", "-q")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.write("app/__init__.py", "")
        self.write("app/rule.py", CODE)
        self.write("DESIGN.md", DESIGN)
        self.write("tests/test_rule.py", TEST)
        self.write("requirements.json", json.dumps(rows()))
        first = self.commit()
        self.result = {"date": "2026-01-10", "revision": first, "result": "pass"}
        self.items([self.result])
        self.commit()

    def git(self, *args):
        p = subprocess.run(["git", *args], capture_output=True, text=True, check=True)
        return p.stdout.strip()

    def write(self, name, text):
        Path(name).parent.mkdir(exist_ok=True)
        Path(name).write_text(text, encoding="utf-8", newline="\n")

    def items(self, results, targets=("BRS-1",), name="TC-001"):
        item = {"id": name, "text": "try it", "requirements": list(targets)}
        self.write("items.json", json.dumps([{**item, "results": results}]))

    def commit(self):
        self.git("add", "-A", ":!g.json", ":!out")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD")

    def run_trace(self, *extra):
        self.write("g.json", json.dumps(graph()))
        out, err = io.StringIO(), io.StringIO()
        args = ["trace", "--code", "app", "--items", "items.json"]
        with redirect_stdout(out), redirect_stderr(err):
            code = main([*args, "--graph", "g.json", "-o", "out", *extra])
        lines = err.getvalue().splitlines()
        return code, {x for x in lines if not x.startswith("note:")}

    def test_complete_chain_has_no_gap_and_tests_are_nodes(self):
        self.assertEqual(self.run_trace(), (0, set()))
        made = json.loads(Path("out/graph.json").read_text(encoding="utf-8"))
        kinds = {
            n["id"]: n["result"]
            for n in made["nodes"]
            if n.get("node_kind") == "test_item"
        }
        automated = "TEST:test_rule.RuleTest.test_limit"
        self.assertEqual(kinds, {automated: "pass", "TC-001": "pass"})
        links = {(x["source"], x.get("meaning"), x["target"]) for x in made["links"]}
        self.assertIn(("SRS-1", "verified_by", automated), links)
        self.assertIn((automated, "implemented_by", "t"), links)
        self.assertIn(("BRS-1", "verified_by", "TC-001"), links)
        table = Path("out/rtm.md").read_text(encoding="utf-8")
        self.assertIn("app/rule.py::allowed()", table)
        self.assertIn("[pass] TC-001 try it", table)

    def test_missing_design_and_test(self):
        extra = {"id": "SRS-2", "text": "n", "parents": ["SyRS-1"], "source": "L"}
        self.write("requirements.json", json.dumps([*rows(), {**extra, "check": "c"}]))
        self.commit()
        self.assertEqual(self.run_trace(), (1, {"SRS-2: no_design", "SRS-2: no_test"}))
        ok = {"reason": "next version", "approval": "2026-01-10 owner"}
        for deferred, gaps in (
            (ok, set()),
            ({"reason": "later"}, {"SRS-2: deferral_incomplete"}),
        ):
            row = {**extra, "check": "c", "deferred": deferred}
            self.write("requirements.json", json.dumps([*rows(), row]))
            self.commit()
            self.assertEqual(self.run_trace()[1], gaps)

    def test_deferral_does_not_hide_a_failure(self):
        changed = rows()
        changed[-1]["deferred"] = {"reason": "later", "approval": "owner"}
        self.write("requirements.json", json.dumps(changed))
        self.write("app/rule.py", CODE.replace("n <= LIMIT", "True"))
        self.commit()
        self.assertEqual(self.run_trace()[1], {"SRS-1: test_failed"})

    def test_design_that_names_only_a_file(self):
        self.write("app/ui.css", ".board {}\n")
        self.write("app/main.js", "// start\ndraw();\n")
        made = graph()
        made["links"] = made["links"][1:]
        main_js = {"id": "m", "label": "main.js", "file_type": "code"}
        made["nodes"].append(
            {**main_js, "source_file": "app/main.js", "source_location": "L1"}
        )
        for text, gaps, cell, node in (
            ("`app/ui.css`", set(), "| app/ui.css |", "FILE:app/ui.css"),
            ("`app/main.js`", set(), "| app/main.js |", "m"),
            ("`app/gone.css`", {"SRS-1: broken_reference", "SRS-1: no_code"}, "", ""),
            ("`out.json`", {"SRS-1: no_code"}, "", ""),
            ("`tests/test_rule.py`", {"SRS-1: no_code"}, "", ""),
        ):
            self.write("DESIGN.md", f"# Design\n\n## SRS-1 Limit\n\n{text}\n")
            self.commit()
            with self.subTest(text), patch(f"{__name__}.graph", return_value=made):
                self.assertEqual(self.run_trace()[1], gaps)
                self.assertIn(cell, Path("out/rtm.md").read_text(encoding="utf-8"))
                result = json.loads(Path("out/graph.json").read_text(encoding="utf-8"))
                named = [
                    x["target"]
                    for x in result["links"]
                    if x.get("meaning") == "names_file"
                ]
                self.assertEqual(named, [node] if node else [])

    def test_broken_reference_in_another_language(self):
        self.write("app/ui.js", "function draw() {}\n// gone was removed\n")
        self.write("app/ui.css", ".board {}\n")
        made = graph()
        node = {"id": "j", "label": "draw()", "file_type": "code"}
        made["nodes"].append(
            {**node, "source_file": "app/ui.js", "source_location": "L1"}
        )
        for name, gaps in (
            ("app/ui.js::draw", set()),
            ("app/ui.js::gone", {"SRS-1: broken_reference"}),
            ("app/ui.css::board", set()),
            ("app/none.js::draw", {"SRS-1: broken_reference"}),
        ):
            both = f"`app/rule.py::allowed` and `{name}`"
            self.write("DESIGN.md", DESIGN.replace("`app/rule.py::allowed`", both))
            self.commit()
            with self.subTest(name), patch(f"{__name__}.graph", return_value=made):
                self.assertEqual(self.run_trace()[1], gaps)

    def test_broken_design_reference_and_outdated_graph(self):
        self.write("app/rule.py", CODE + "\n\ndef other():\n    pass\n")
        both = "`app/rule.py::allowed` and `app/rule.py::gone`"
        self.write("DESIGN.md", DESIGN.replace("`app/rule.py::allowed`", both))
        self.commit()
        self.assertEqual(self.run_trace()[1], {"SRS-1: broken_reference"})
        self.write("DESIGN.md", DESIGN)
        self.write("app/rule.py", "# moved\n" + CODE)
        self.commit()
        self.assertEqual(self.run_trace()[1], {"SRS-1: graph_outdated"})

    def test_manual_results(self):
        self.items([])
        self.commit()
        self.assertEqual(self.run_trace()[1], {"BRS-1: not_passed"})
        self.items([self.result, {**self.result, "result": "fail"}])
        self.commit()
        self.assertEqual(self.run_trace()[1], {"BRS-1: test_failed"})
        self.items([self.result], ["StRS-1", "SRS-9"])
        self.commit()
        gaps = {"BRS-1: no_test", "TC-001: unknown requirement SRS-9"}
        self.assertEqual(self.run_trace()[1], gaps)

    def test_requirement_changed_after_acceptance(self):
        changed = rows()
        changed[0]["text"] = "new goal"
        self.write("requirements.json", json.dumps(changed))
        self.commit()
        self.assertEqual(self.run_trace()[1], {"BRS-1: recheck"})
        table = Path("out/rtm.md").read_text(encoding="utf-8")
        self.assertIn("[要再確認] TC-001", table)

    def test_requirement_change_not_noticed_until_checked_by_hand(self):
        changed = rows()
        changed[-1]["check"] = "two at most"
        self.write("requirements.json", json.dumps(changed))
        self.write("app/rule.py", CODE.replace("LIMIT = 3", "LIMIT = 2"))
        now = self.commit()
        self.assertEqual(self.run_trace()[1], {"SRS-1: change_not_noticed"})
        self.items([{**self.result, "revision": now}], ["BRS-1", "SRS-1"])
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))

    def test_invalid_items(self):
        for results, name in (
            ([{**self.result, "result": "ok"}], "TC-001"),
            ([{**self.result, "revision": "nope"}], "TC-001"),
            ([{"result": "pass"}], "TC-001"),
            ([], "SRS-1"),
        ):
            with self.subTest(results=results, name=name):
                self.items(results, name=name)
                self.commit()
                with self.assertRaises(SystemExit) as caught:
                    self.run_trace()
                self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
