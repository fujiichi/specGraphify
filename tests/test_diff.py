import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path

from specgraphify import main
from specgraphify.diff import compare, format_diff
from specgraphify.graph import combine, notes, validate


def base():
    return [
        {"id": "BRS-1", "text": "目的", "parents": [], "source": "L1", "check": "c"},
        {
            "id": "StRS-1",
            "text": "必要",
            "parents": ["BRS-1"],
            "source": "L2",
            "check": "c",
        },
        {
            "id": "SyRS-1",
            "text": "動作",
            "parents": ["StRS-1"],
            "source": "L3",
            "check": "c",
        },
        {
            "id": "SRS-1",
            "text": "判定",
            "parents": ["SyRS-1"],
            "source": "L4",
            "check": "c",
        },
    ]


class DiffTests(unittest.TestCase):
    def test_same_id_and_check_only(self):
        new = base()
        new[-1].update(text="判定を変更", source="L7")
        new[0]["check"] = "新条件"
        report, warnings = compare(base(), new[::-1])
        self.assertFalse(warnings)
        self.assertFalse(report["source_only"])
        first, second = report["changed"]
        self.assertEqual(
            first,
            {"id": "BRS-1", "fields": {"check": {"before": "c", "after": "新条件"}}},
        )
        self.assertEqual(second["id"], "SRS-1")
        self.assertEqual(set(second["fields"]), {"text", "source"})
        self.assertIn('~ SRS-1 text: "判定" -> "判定を変更"', list(format_diff(report)))

    def test_exact_ids_and_removal_is_a_candidate(self):
        new = base()
        new[-1]["id"] = "SRS-001"
        report, _ = compare(base(), new)
        self.assertEqual(report["added"], new[-1:])
        self.assertEqual(report["removed_candidates"], base()[-1:])
        self.assertEqual(report["changed"], [])

    def test_order_and_missing_targets_are_ignored(self):
        old = base()
        old.append({**old[2], "id": "SyRS-2"})
        old[3].update(parents=["SyRS-2", "SyRS-1"], targets=["y", "x"])
        new = deepcopy(old)
        new[3]["parents"].reverse()
        new[3]["targets"].reverse()
        new[0]["targets"] = []
        report, warnings = compare(old, new[::-1])
        self.assertFalse(warnings)
        self.assertFalse(any(report.values()))
        self.assertEqual(old[3]["parents"], ["SyRS-2", "SyRS-1"])
        new[3].update(parents=["SyRS-2"], targets=["z"])
        report, warnings = compare(old, new)
        self.assertEqual(set(report["changed"][0]["fields"]), {"parents", "targets"})
        self.assertEqual(warnings, ["after: SyRS-1: no refinement"])

    def test_source_only(self):
        new = base()
        new[-1]["source"] = "L9"
        report, _ = compare(base(), new)
        self.assertEqual(report["source_only"][0]["id"], "SRS-1")
        self.assertFalse(report["changed"])

    def test_optional_details_survive_build_and_diff(self):
        new = base()
        new[-1].update(
            origin="derived", status="open", rationale="理由", assumption="前提"
        )
        graph, warnings = combine(new)
        self.assertFalse(warnings)
        self.assertEqual(graph["nodes"][-1]["requirement"], new[-1])
        fields = compare(base(), new)[0]["changed"][0]["fields"]
        self.assertEqual(set(fields), {"origin", "status", "rationale", "assumption"})
        self.assertEqual(fields["origin"], {"before": None, "after": "derived"})
        self.assertIsNone(
            compare(new, base())[0]["changed"][0]["fields"]["status"]["after"]
        )

    def test_v01_custom_values_are_kept_with_a_note(self):
        for key, value in [
            ("origin", "customer"),
            ("status", "done"),
            ("status", []),
            ("assumption", " "),
            ("rationale", None),
        ]:
            rows = base()
            rows[0][key] = value
            with self.subTest(key=key, value=value):
                self.assertEqual(validate(rows), [])
                self.assertEqual(len(notes(rows)), 1)
                self.assertIn(f"BRS-1: {key}", notes(rows)[0])
                graph, warnings = combine(rows)
                self.assertFalse(warnings)
                self.assertEqual(graph["nodes"][0]["requirement"], rows[0])

    def test_custom_key_changes_are_reported(self):
        old, new = base(), base()
        old[-1].update(priority="low", tags=["a", "b"])
        new[-1].update(priority="high", tags=["b", "a"])
        fields = compare(old, new)[0]["changed"][0]["fields"]
        self.assertEqual(fields["priority"], {"before": "low", "after": "high"})
        self.assertEqual(list(fields), ["priority", "tags"])

    def test_absent_and_null_no_refinement_are_the_same(self):
        old = [{"id": "BRS-1", "text": "a", "parents": [], "source": "L", "check": "c"}]
        null = [{**old[0], "no_refinement": None}]
        given = [{**old[0], "no_refinement": "whole"}]
        self.assertEqual(compare(old, null)[0]["changed"], [])
        self.assertEqual(compare(null, old)[0]["changed"], [])
        fields = compare(old, given)[0]["changed"][0]["fields"]
        self.assertEqual(fields, {"no_refinement": {"before": None, "after": "whole"}})

    def test_absent_and_null_custom_keys_are_different(self):
        old, new = base(), base()
        new[-1]["owner"] = None
        for before, after, fields, line in [
            (old, new, {"after": None}, "~ SRS-1 owner: (absent) -> null"),
            (new, old, {"before": None}, "~ SRS-1 owner: null -> (absent)"),
        ]:
            with self.subTest(line=line):
                report, _ = compare(before, after)
                self.assertEqual(report["changed"][0]["fields"], {"owner": fields})
                self.assertIn(line, list(format_diff(report)))
        self.assertFalse(any(compare(new, new)[0].values()))
        # Documented optional fields keep treating null as "not filled in".
        old[-1]["rationale"] = None
        self.assertFalse(any(compare(old, base())[0].values()))

    def test_booleans_and_numbers_are_different_values(self):
        for left, right in [
            (False, 0),
            (True, 1),
            (True, 1.0),
            ({"active": True}, {"active": 1}),
            ([0, [False]], [0, [0]]),
        ]:
            for before, after in [(left, right), (right, left)]:
                old, new = base(), base()
                old[-1]["flag"], new[-1]["flag"] = before, after
                with self.subTest(before=before, after=after):
                    report, _ = compare(old, new)
                    fields = report["changed"][0]["fields"]
                    # JSON text shows the type; assertEqual treats True and 1 alike.
                    self.assertEqual(
                        json.dumps(fields),
                        json.dumps({"flag": {"before": before, "after": after}}),
                    )
                    new[-1]["source"] = "L9"
                    report, _ = compare(old, new)
                    self.assertFalse(report["source_only"])
                    self.assertEqual(
                        set(report["changed"][0]["fields"]), {"flag", "source"}
                    )

    def test_equal_custom_values_are_not_changes(self):
        old, new = base(), base()
        old[-1].update(weight=1, meta={"a": 1, "b": [True, None]})
        new[-1].update(meta={"b": [True, None], "a": 1.0}, weight=1.0)
        self.assertFalse(any(compare(old, new)[0].values()))

    def test_validate_both_inputs_before_indexing(self):
        bad = base() + base()[:1]
        for old, new, side in [
            (bad, base(), "before"),
            (base(), bad, "after"),
            ([], base(), "before"),
        ]:
            with self.subTest(side=side), self.assertRaisesRegex(ValueError, side):
                compare(old, new)


class CliTests(unittest.TestCase):
    def invoke(self, *args):
        with (
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), errors.getvalue()

    def test_diff_cli_and_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.json", Path(tmp) / "new.json"
            old.write_text(json.dumps(base()), encoding="utf-8-sig")
            new.write_text(json.dumps(base()[:-1]), encoding="utf-8")
            before = old.read_bytes(), new.read_bytes()
            code, out, err = self.invoke("diff", str(old), str(new), "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["removed_candidates"], base()[-1:])
            self.assertIn("after: SyRS-1", err)
            self.assertEqual(before, (old.read_bytes(), new.read_bytes()))
            code, out, err = self.invoke("diff", str(old), str(old))
            self.assertEqual((code, err), (0, ""))
            self.assertIn("changed=0", out)

    def test_notes_do_not_change_the_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.json"
            rows = base()
            rows[-1]["status"] = "done"
            path.write_text(json.dumps(rows), encoding="utf-8")
            out = str(Path(tmp) / "graph.json")
            for args, sides in [
                (("check", str(path)), [""]),
                (("build", str(path), "-o", out), [""]),
                (("diff", str(path), str(path)), ["before: ", "after: "]),
            ]:
                with self.subTest(command=args[0]):
                    code, _, err = self.invoke(*args)
                    self.assertEqual(code, 0)
                    lines = err.splitlines()
                    self.assertEqual(len(lines), len(sides))
                    for line, side in zip(lines, sides):
                        self.assertTrue(line.startswith(f"note: {side}SRS-1: status"))

    def test_no_false_clean_result_on_missing_or_broken_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "old.json"
            new = Path(tmp) / "new.json"
            new.write_text(json.dumps(base()), encoding="utf-8")
            for data in (None, "{", "[]"):
                if data is not None:
                    old.write_text(data, encoding="utf-8")
                code, out, err = self.invoke("diff", str(old), str(new), "--json")
                self.assertEqual((code, out), (2, ""))
                self.assertTrue("old.json" in err or "before" in err)

    def test_non_finite_numbers_are_input_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp) / "good.json", Path(tmp) / "bad.json"
            graph, out = Path(tmp) / "graph.json", Path(tmp) / "out.json"
            rows = base()
            rows[-1]["score"] = "NaN"
            good.write_text(json.dumps(rows), encoding="utf-8")
            for number in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
                text = json.dumps(rows).replace('"NaN"', f"[{number}]")
                bad.write_text(text, encoding="utf-8")
                graph.write_text(
                    f'{{"nodes": [], "links": [], "score": {number}}}',
                    encoding="utf-8",
                )
                for args in [
                    ("diff", str(bad), str(good), "--json"),
                    ("diff", str(good), str(bad)),
                    ("check", str(bad)),
                    ("build", str(bad), "-o", str(out)),
                    ("build", str(good), "--graph", str(graph), "-o", str(out)),
                ]:
                    with self.subTest(number=number, args=args[0]):
                        code, stdout, err = self.invoke(*args)
                        self.assertEqual((code, stdout), (2, ""))
                        self.assertIn(number, err)
                        self.assertFalse(out.exists())
            code, stdout, _ = self.invoke("diff", str(good), str(good), "--json")
            self.assertEqual((code, json.loads(stdout)["changed"]), (0, []))

    def test_redirected_output_is_utf8(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONIOENCODING"}
        env.update(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
        with tempfile.TemporaryDirectory() as tmp:
            brief = Path(tmp) / "brief.md"
            brief.write_text("dash \u2014 emoji \U0001f600", encoding="utf-8")
            for args in (["skill"], ["prompt", str(brief)]):
                with self.subTest(command=args[0]):
                    code = f"import specgraphify; specgraphify.main({args!r})"
                    result = subprocess.run(
                        [sys.executable, "-c", code],
                        check=False,
                        env=env,
                        capture_output=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("依頼文", result.stdout.decode("utf-8"))

    def test_piped_json_survives_a_legacy_code_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old.json", Path(tmp) / "new.json"
            rows = base()
            old.write_text(json.dumps(rows), encoding="utf-8")
            rows[-1]["text"] = "変更 \u2014 \U0001f600"
            new.write_text(json.dumps(rows), encoding="utf-8")
            args = ["diff", str(old), str(new), "--json"]
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"import specgraphify; specgraphify.main({args!r})",
                ],
                check=False,
                capture_output=True,
            )
            report = json.loads(result.stdout.decode("cp932"))
            self.assertEqual(
                report["changed"][0]["fields"]["text"]["after"], rows[-1]["text"]
            )

    def test_agent_instructions(self):
        code, skill, _ = self.invoke("skill")
        self.assertEqual(code, 0)
        self.assertTrue(skill.startswith("---\nname: specgraphify\n"))
        self.assertIn("specgraphify prompt", skill)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "brief.md"
            brief = '依頼\n"quoted"'
            path.write_text(brief, encoding="utf-8-sig")
            code, prompt, _ = self.invoke("prompt", str(path))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(prompt.splitlines()[-1]), brief)
            for word in [
                "explicit",
                "derived",
                "assumed",
                "confirmed",
                "status=open",
                "specgraphify diff",
            ]:
                self.assertIn(word, prompt)
