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
        self.git("commit", "-qm", "x", "--allow-empty")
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

    def test_unresolved_parent_stays_visible(self):
        extra = {"id": "StRS-2", "text": "why?", "parents": [], "source": "L"}
        extra = {**extra, "check": "c", "status": "open"}
        ok = {"reason": "next release", "approval": "owner"}
        for more in ({"no_refinement": "asked first"}, {"deferred": ok}):
            with self.subTest(more):
                changed = [*rows(), {**extra, **more}]
                self.write("requirements.json", json.dumps(changed))
                self.commit()
                code, found = self.run_trace()
                self.assertEqual(code, 1)
                self.assertIn("StRS-2: parent_unresolved", found)
                table = Path("out/rtm.md").read_text(encoding="utf-8")
                self.assertIn("| StRS-2 why? | 未決 |", table)
                self.assertIn("## 未決の要求\n", table)
                self.assertIn("- StRS-2 why?", table)

    def test_requirement_without_refinement_needs_its_own_test(self):
        leaf = {"id": "SyRS-2", "text": "fast", "parents": ["StRS-1"], "source": "L"}
        leaf = {**leaf, "check": "c", "no_refinement": "met by the whole system"}
        self.write("requirements.json", json.dumps([*rows(), leaf]))
        added = self.commit()
        self.assertEqual(self.run_trace(), (1, {"SyRS-2: no_test"}))
        self.items([self.result], ("BRS-1", "SyRS-2"))
        self.commit()
        # The recorded check is older than the requirement.
        self.assertEqual(self.run_trace(), (1, {"SyRS-2: recheck"}))
        self.items([{**self.result, "revision": added}], ("BRS-1", "SyRS-2"))
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))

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
        made["links"].append({"source": "d", "target": "j", "relation": "references"})
        for name, gaps in (
            ("app/ui.js::draw", set()),
            ("app/ui.js::gone", {"SRS-1: broken_reference", "SRS-1: graph_outdated"}),
            ("app/ui.css::board", {"SRS-1: graph_outdated"}),
            (
                "app/none.js::draw",
                {"SRS-1: broken_reference", "SRS-1: graph_outdated"},
            ),
        ):
            both = f"`app/rule.py::allowed` and `{name}`"
            self.write("DESIGN.md", DESIGN.replace("`app/rule.py::allowed`", both))
            self.commit()
            with self.subTest(name), patch(f"{__name__}.graph", return_value=made):
                self.assertEqual(self.run_trace()[1], gaps)

    def test_design_reference_changed_without_a_new_graph(self):
        self.write("app/rule.py", CODE + "\n\ndef revised(n):\n    return n < 9\n")
        self.write("app/other.py", CODE)
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))
        made = graph()
        node = {"file_type": "code", "source_file": "app/rule.py"}
        made["nodes"].append(
            {**node, "id": "r", "label": "revised()", "source_location": "L8"}
        )
        both = "`app/rule.py::allowed` and `app/rule.py::revised`"
        for text, old in (
            ("`app/rule.py::revised`", graph()),
            ("`app/rule.py::revised`", made),
            (both, graph()),
            (both, made),
            ("`app/other.py::allowed`", made),
        ):
            self.write("DESIGN.md", DESIGN.replace("`app/rule.py::allowed`", text))
            self.commit()
            with self.subTest(text), patch(f"{__name__}.graph", return_value=old):
                self.assertEqual(self.run_trace()[1], {"SRS-1: graph_outdated"})
                table = Path("out/rtm.md").read_text(encoding="utf-8")
                self.assertEqual("::allowed()" in table, text == both)
        self.write("DESIGN.md", DESIGN.replace("::allowed", "::revised"))
        self.commit()
        made["links"][0]["target"] = "r"
        with patch(f"{__name__}.graph", return_value=made):
            self.assertEqual(self.run_trace(), (0, set()))

    def test_outdated_design_link_is_not_a_path_in_the_output(self):
        self.write("app/rule.py", CODE + "\n\ndef revised(n):\n    return n < 9\n")
        self.write("DESIGN.md", DESIGN.replace("::allowed", "::revised"))
        self.commit()
        self.assertEqual(self.run_trace()[1], {"SRS-1: graph_outdated"})
        made = json.loads(Path("out/graph.json").read_text(encoding="utf-8"))
        self.assertNotIn(("d", "a"), {(x["source"], x["target"]) for x in made["links"]})
        old = made["trace"]["outdated_links"]
        self.assertEqual([(x["source"], x["target"]) for x in old], [("d", "a")])
        # A manual result that needs another check stays linked to its requirement.
        self.write("DESIGN.md", DESIGN)
        changed = rows()
        changed[0]["check"] = "new"
        self.write("requirements.json", json.dumps(changed))
        self.commit()
        self.assertIn("BRS-1: recheck", self.run_trace()[1])
        made = json.loads(Path("out/graph.json").read_text(encoding="utf-8"))
        self.assertEqual(made["trace"]["outdated_links"], [])
        self.assertIn(
            ("BRS-1", "TC-001", True),
            {(x["source"], x["target"], x.get("outdated")) for x in made["links"]},
        )

    def test_same_method_name_in_another_class(self):
        code = "class A:\n    def go(self): ...\n\n\nclass B:\n    def go(self): ...\n"
        self.write("app/rule.py", CODE + "\n\n" + code)
        made = graph()
        for key, label, line in (
            ("A", "A", 8),
            ("Ag", ".go()", 9),
            ("B", "B", 12),
            ("Bg", ".go()", 13),
        ):
            node = {"id": key, "label": label, "file_type": "code"}
            place = {"source_file": "app/rule.py", "source_location": f"L{line}"}
            made["nodes"].append({**node, **place})
        for a in "AB":
            made["links"].append({"source": a, "target": a + "g", "relation": "method"})
        made["links"][0].update(target="Ag", source_location="L5")
        for name, gaps in (("A", set()), ("B", {"SRS-1: graph_outdated"})):
            self.write("DESIGN.md", DESIGN.replace("::allowed", f"::{name}::go"))
            self.commit()
            with self.subTest(name), patch(f"{__name__}.graph", return_value=made):
                self.assertEqual(self.run_trace()[1], gaps)

    def test_constant_and_code_block_are_not_outdated(self):
        more = "`app/rule.py::allowed` and `app/rule.py::LIMIT`"
        block = "\n```sh\n# app/rule.py::gone\n```\n"
        self.write("DESIGN.md", DESIGN.replace("`app/rule.py::allowed`", more) + block)
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))

    def test_run_problems_are_gaps(self):
        head = "import unittest\n\n\nclass OtherTest(unittest.TestCase):\n"
        setup = "    @classmethod\n    def setUpClass(cls):\n        raise OSError\n\n"
        body = "    def test_other(self):\n        "
        name = "test_other.OtherTest.test_other"
        for text, gap in (
            ("import nowhere\n", "tests: could not load test_other"),
            (
                head + setup + body + "pass\n",
                "tests: setUpClass (test_other.OtherTest) failed",
            ),
            (head + body + "self.fail()\n", f"{name}: test_failed (no requirement ID)"),
            ("import os\n\nos._exit(0)\n", "tests: the test run did not finish"),
        ):
            with self.subTest(gap):
                self.write("tests/test_other.py", text)
                self.commit()
                code, gaps = self.run_trace()
                self.assertEqual(code, 1)
                self.assertIn(gap, gaps)
                if "did not finish" not in gap:
                    self.assertEqual(gaps, {gap})

    def test_output_never_replaces_an_input(self):
        Path("out").mkdir()
        same = Path("requirements.json").read_text(encoding="utf-8")
        for name in ("graph.json", "rtm.md"):
            for link in (False, True):
                with self.subTest(name=name, link=link):
                    source = Path("out", name)
                    source.unlink(missing_ok=True)
                    given = Path("reqs.json" if link else source)
                    given.write_text(same, encoding="utf-8")
                    if link:
                        os.link(given, source)
                    self.git("add", "-f", str(given))
                    self.git("commit", "-qm", "x", "--allow-empty")
                    with self.assertRaises(SystemExit) as caught:
                        self.run_trace(str(given))
                    self.assertEqual(caught.exception.code, 2)
                    self.assertEqual(source.read_text(encoding="utf-8"), same)
                    other = "rtm.md" if name == "graph.json" else "graph.json"
                    self.assertFalse(Path("out", other).exists())
                    source.unlink()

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

    def test_other_item_does_not_replace_a_recheck(self):
        changed = rows()
        changed[0]["text"] = "new goal"
        self.write("requirements.json", json.dumps(changed))
        now = self.commit()
        item = {"text": "try it", "requirements": ["BRS-1"]}
        new = {**self.result, "revision": now}
        both = [
            {**item, "id": "TC-001", "results": [self.result]},
            {**item, "id": "TC-002", "results": [new]},
        ]
        self.write("items.json", json.dumps(both))
        self.commit()
        self.assertEqual(self.run_trace(), (1, {"BRS-1: recheck"}))
        both[0]["results"].append(new)
        self.write("items.json", json.dumps(both))
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))

    def test_invalid_items(self):
        self.git("tag", "v1")
        self.git("branch", "abcdef1")
        for results, name in (
            ([{**self.result, "result": "ok"}], "TC-001"),
            ([{**self.result, "revision": "nope"}], "TC-001"),
            ([{**self.result, "revision": "HEAD"}], "TC-001"),
            ([{**self.result, "revision": "v1"}], "TC-001"),
            ([{**self.result, "revision": "abcdef1"}], "TC-001"),
            ([{"result": "pass"}], "TC-001"),
            ([], "SRS-1"),
        ):
            with self.subTest(results=results, name=name):
                self.items(results, name=name)
                self.commit()
                with self.assertRaises(SystemExit) as caught:
                    self.run_trace()
                self.assertEqual(caught.exception.code, 2)

    def test_declared_parameters(self):
        """Either side changing alone is a gap; both changing together is not."""
        conf = "config/app.json"

        def found():
            return {x for x in self.run_trace()[1] if "parameter" in x}

        def declare(limit, days):
            changed = rows()
            changed[3]["parameters"] = [
                {"ref": "app/rule.py::LIMIT", "value": limit},
                {"ref": f"{conf}#/days", "value": days},
            ]
            return json.dumps(changed)

        self.write("requirements.json", declare(3, 14))
        self.write(conf, '{"days": 14}')
        self.commit()
        self.assertEqual(found(), set())
        out = json.loads(Path("out/graph.json").read_text("utf-8"))
        targets = {
            x["target"]
            for x in out["links"]
            if x["source"] == "SRS-1" and x.get("meaning") == "sets_value"
        }
        self.assertEqual(targets, {"PARAM:app/rule.py::LIMIT", f"PARAM:{conf}#/days"})
        table = Path("out/rtm.md").read_text("utf-8")
        self.assertIn(f"{conf}#/days = 14", table)
        for name, path, text, gaps in (
            ("setting", conf, '{"days": 7}', {"SRS-1: parameter_mismatch"}),
            ("requirement", "requirements.json", declare(3, 7), set()),
            ("renamed", conf, '{"day": 7}', {"SRS-1: parameter_missing"}),
            ("restored", conf, '{"days": 7}', set()),
            (
                "constant",
                "app/rule.py",
                CODE.replace("3", "4", 1),
                {"SRS-1: parameter_mismatch"},
            ),
            (
                "computed",
                "app/rule.py",
                CODE.replace("3", "1 + 2", 1),
                {"SRS-1: parameter_unreadable"},
            ),
        ):
            with self.subTest(name):
                self.write(path, text)
                self.commit()
                self.assertEqual(found(), gaps)

    def test_parameter_change_needs_a_new_manual_check(self):
        def declare(*pairs):
            changed = rows()
            changed[0]["parameters"] = [{"ref": r, "value": v} for r, v in pairs]
            self.write("requirements.json", json.dumps(changed))

        limit, days = "app/rule.py::LIMIT", "config/app.json#/days"
        more, on = "config/app.json#/more", "config/app.json#/on"
        self.write("config/app.json", '{"days": 14, "more": 14, "on": true}')
        declare((limit, 3), (days, 14))
        self.items([{**self.result, "revision": self.commit()}])
        self.commit()
        self.assertEqual(self.run_trace(), (0, set()))
        for name, pairs, recheck in (
            ("order and notation", ((days, 14.0), (limit, 3)), False),
            ("value", ((limit, 3), (days, 15)), True),
            ("reference", ((limit, 3), (more, 14)), True),
            ("removed", ((limit, 3),), True),
            ("added", ((limit, 3), (days, 14), (on, True)), True),
        ):
            with self.subTest(name):
                declare(*pairs)
                self.commit()
                self.assertEqual("BRS-1: recheck" in self.run_trace()[1], recheck)

    def test_quotes_tie_values_to_the_text(self):
        def declare(text, **more):
            changed = rows()
            changed[3]["text"] = text
            item = {"ref": "app/rule.py::LIMIT", "value": 3, **more}
            changed[3]["parameters"] = [item]
            self.write("requirements.json", json.dumps(changed))
            self.commit()
            gaps = {x for x in self.run_trace()[1] if "quote" in x}
            return gaps, Path("out/rtm.md").read_text("utf-8")

        gaps, table = declare("1人3冊まで", quote="3冊")
        self.assertEqual(gaps, set())
        self.assertIn("| SRS-1 | 【1】人3冊まで |", table)
        gaps, _ = declare("1人4冊まで", quote="4冊")
        self.assertEqual(gaps, {"SRS-1: quote_mismatch (app/rule.py::LIMIT: 4冊)"})
        gaps, table = declare("3冊まで", quote="3冊")
        self.assertEqual(gaps, set())
        self.assertNotIn("引用で結ばれていない数値", table)
        _, table = declare("三冊まで", quote="三冊", conversion="漢数字")
        self.assertIn("LIMIT = 3（換算: 漢数字）", table)

    def test_value_without_a_reference_stays_a_gap(self):
        def gaps(**more):
            changed = rows()
            changed[3]["text"] = "3冊まで"
            changed[3]["parameters"] = [{"value": 3, "quote": "3冊", **more}]
            self.write("requirements.json", json.dumps(changed))
            self.commit()
            return {x for x in self.run_trace()[1] if "parameter" in x}

        self.assertEqual(gaps(), {"SRS-1: parameter_unassigned"})
        self.assertIn(
            "3冊 = 3（対応先が未記入）", Path("out/rtm.md").read_text("utf-8")
        )
        self.assertEqual(gaps(ref="app/rule.py::LIMIT"), set())

    def test_output_never_replaces_a_parameter_file(self):
        changed = rows()
        changed[3]["parameters"] = [{"ref": "out/graph.json#/n", "value": 3}]
        self.write("requirements.json", json.dumps(changed))
        self.write("out/graph.json", '{"n": 3}')
        self.git("add", "-f", "out/graph.json")
        self.commit()
        self.write("out/graph.json", '{"n": 5}')
        with self.assertRaises(SystemExit) as stop:
            self.run_trace()
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(Path("out/graph.json").read_text("utf-8"), '{"n": 5}')
        self.assertFalse(Path("out/rtm.md").exists())
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(["build", "-o", "out/graph.json"])
        self.assertEqual(Path("out/graph.json").read_text("utf-8"), '{"n": 5}')

    def test_ambiguous_or_incomplete_declarations_are_input_errors(self):
        good, ref = json.dumps(rows()), '"ref": "app/rule.py::LIMIT"'
        for name, extra in (
            ("repeated key", f'{{{ref}, "value": 4, "value": 3}}'),
            ("no value", f"{{{ref}}}"),
            ("rounded", f'{{{ref}, "value": 3.00000000000000000001}}'),
        ):
            self.write(
                "requirements.json", good[:-2] + f', "parameters": [{extra}]' + "}]"
            )
            self.commit()
            for args in (["check"], ["build", "-o", "o.json"], None):
                with (
                    self.subTest(name, args=args),
                    self.assertRaises(SystemExit) as stop,
                    redirect_stderr(io.StringIO()),
                    redirect_stdout(io.StringIO()),
                ):
                    main(args) if args else self.run_trace()
                self.assertEqual(stop.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
