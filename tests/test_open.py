import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from specgraphify import main
from specgraphify.graph import combine, notes, undecided, validate


def row(key, parents=(), **extra):
    return {
        "id": key,
        "text": f"text of {key}",
        "parents": list(parents),
        "check": "check",
        "source": "brief",
        **extra,
    }


CHAIN = [
    row("BRS-1"),
    row("StRS-1", ["BRS-1"]),
    row("SyRS-1", ["StRS-1"]),
    row("SRS-1", ["SyRS-1"]),
]


class OpenRequirementTest(unittest.TestCase):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_open_requirement_may_lack_a_parent_at_every_level(self):
        for key in ("StRS-2", "SyRS-2", "SRS-2"):
            with self.subTest(key):
                found = validate([*CHAIN, row(key, status="open")])
                self.assertEqual(found, [f"{key}: parent unresolved"])

    def test_other_states_still_need_a_parent(self):
        for extra in ({}, {"status": "confirmed"}, {"status": "Open"}):
            with (
                self.subTest(extra),
                self.assertRaisesRegex(ValueError, "status to open"),
            ):
                validate([*CHAIN, row("StRS-2", **extra)])

    def test_open_does_not_excuse_a_wrong_or_missing_list(self):
        for parents in (["BRS-9"], ["SyRS-1"]):
            with self.subTest(parents), self.assertRaisesRegex(ValueError, "parent"):
                validate([*CHAIN, row("StRS-2", parents, status="open")])
        bad = row("StRS-2", status="open")
        del bad["parents"]
        with self.assertRaisesRegex(ValueError, "parents"):
            validate([*CHAIN, bad])
        with self.assertRaisesRegex(ValueError, "BRS"):
            validate([*CHAIN, row("BRS-2", ["BRS-1"], status="open")])

    def test_connecting_a_parent_resolves_the_warning_but_not_the_state(self):
        rows = [*CHAIN, row("SRS-2", ["SyRS-1"], status="open")]
        self.assertEqual(validate(rows), [])
        self.assertEqual(undecided(rows), ["SRS-2: status is open"])

    def test_build_keeps_the_unconnected_requirement(self):
        graph, found = combine([*CHAIN, row("SRS-2", status="open")])
        self.assertIn("SRS-2", {n["id"] for n in graph["nodes"]})
        self.assertFalse([x for x in graph["links"] if x["target"] == "SRS-2"])
        self.assertEqual(found, ["SRS-2: parent unresolved"])

    def test_reason_explains_missing_refinement(self):
        rows = [*CHAIN, row("SyRS-2", ["StRS-1"])]
        self.assertEqual(validate(rows), ["SyRS-2: no refinement"])
        rows[-1]["no_refinement"] = "met by the whole system"
        self.assertEqual(validate(rows), [])
        for bad in ("", " ", True, {"reason": "x"}):
            with self.subTest(bad):
                rows[-1]["no_refinement"] = bad
                self.assertEqual(validate(rows), ["SyRS-2: no refinement"])
                self.assertIn(
                    "SyRS-2: no_refinement is not non-empty text", notes(rows)
                )

    def test_reason_does_not_hide_an_unresolved_parent(self):
        rows = [*CHAIN, row("SyRS-2", status="open", no_refinement="whole")]
        self.assertEqual(validate(rows), ["SyRS-2: parent unresolved"])

    def test_reason_beside_lower_requirements_is_reported(self):
        rows = [dict(r) for r in CHAIN]
        rows[2]["no_refinement"] = "whole"
        self.assertIn(
            "SyRS-1: no_refinement is set but lower requirements exist", notes(rows)
        )

    def test_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new = Path(folder, "old.json"), Path(folder, "new.json")
            old.write_text(json.dumps(CHAIN), encoding="utf-8")
            new.write_text(
                json.dumps([*CHAIN, row("SRS-2", status="open")]), encoding="utf-8"
            )
            graph = Path(folder, "out", "graph.json")
            runs = {
                "check": ("check", new),
                "build": ("build", new, "-o", graph),
                "diff": ("diff", old, new),
            }
            for name, args in runs.items():
                with self.subTest(name):
                    code, _, err = self.cli(*args)
                    self.assertEqual(code, 1)
                    self.assertIn("SRS-2: parent unresolved", err)
                    self.assertIn("SRS-2: status is open", err)
            self.assertTrue(graph.exists())
            linked = [*CHAIN, row("SRS-2", ["SyRS-1"], status="open")]
            new.write_text(json.dumps(linked), encoding="utf-8")
            code, _, err = self.cli("check", new)
            self.assertEqual((code, err), (0, "note: SRS-2: status is open\n"))


if __name__ == "__main__":
    unittest.main()
