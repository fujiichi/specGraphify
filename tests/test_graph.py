import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path

from specgraphify import main
from specgraphify.graph import LEVELS, combine, validate


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        for level in LEVELS:
            self.rows.append(
                {
                    "id": level + "-1",
                    "text": "t",
                    "check": "c",
                    "source": "s",
                    "parents": [self.rows[-1]["id"]] if self.rows else [],
                }
            )
        self.base = {
            "directed": False,
            "nodes": [
                {"id": "h", "node_kind": "heading", "label": "SRS-1 x"},
                {"id": "f", "label": "f()"},
            ],
            "links": [{"source": "h", "target": "f", "relation": "references"}],
        }

    def test_preserve_graph(self):
        snapshot = deepcopy(self.base)
        combined, w = combine(self.rows, self.base)
        self.assertEqual(w, [])
        self.assertEqual(self.base, snapshot)
        self.assertEqual(combined["links"][0], snapshot["links"][0])
        self.assertEqual(combined["links"][-1]["target"], "h")
        self.assertEqual(len(combined["links"]), 5)
        self.assertFalse(combined["directed"])

    def test_multiple_parents_and_arbitrary_order(self):
        self.rows[-1]["parents"].append("SyRS-2")
        self.rows.append({**self.rows[2], "id": "SyRS-2"})
        self.assertEqual(validate(self.rows), [])

    def test_missing_fields(self):
        for field in ("text", "check", "source", "parents", "id"):
            rows = deepcopy(self.rows)
            del rows[-1][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(rows)

    def test_wrong_parent(self):
        for parents in ([], ["SRS-1"], ["SyRS-9"], ["BRS-1"], ["SyRS-1"] * 2):
            self.rows[-1]["parents"] = parents
            with self.subTest(parents=parents), self.assertRaises(ValueError):
                validate(self.rows)

    def test_id_collision(self):
        with self.assertRaises(ValueError):
            validate(self.rows + self.rows[:1])
        self.base["nodes"][1]["id"] = "SRS-1"
        with self.assertRaises(ValueError):
            combine(self.rows, self.base)

    def test_heading_token_is_exact(self):
        self.base["nodes"][0]["label"] = "SRS-10 other"
        merged, w = combine(self.rows, self.base)
        self.assertEqual(len(w), 2)
        self.assertFalse(any(x.get("meaning") == "traces_to" for x in merged["links"]))

    def test_explicit_targets(self):
        self.rows[-1]["targets"] = ["h", "f"]
        merged, w = combine(self.rows, self.base)
        self.assertEqual(w, [])
        self.assertEqual(
            [x["target"] for x in merged["links"] if x.get("meaning") == "traces_to"],
            ["f", "h"],
        )
        self.rows[-1]["targets"] = ["missing"]
        with self.assertRaises(ValueError):
            combine(self.rows, self.base)

    def test_partial_structure(self):
        self.assertEqual(len(validate(self.rows[:2])), 1)
        g, w = combine(self.rows)
        self.assertEqual(w, [])
        self.assertEqual(len(g["nodes"]), 4)

    def test_cli_preserves_input(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            path = Path(tmp) / "in.json"
            raw = json.dumps(self.rows)
            path.write_text(raw, encoding="utf-8")
            with self.assertRaises(SystemExit):
                main(["build", str(path), "-o", str(path)])
            self.assertEqual(path.read_text(encoding="utf-8"), raw)
