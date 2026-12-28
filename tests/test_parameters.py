import unittest

from specgraphify.parameters import check, declared, files_of, value_changed

CODE = "app/rule.py::LIMIT"
CONF = "config/app.json#/loan/limit"


def state(ref, value, text):
    return check({"ref": ref, "value": value}, text)[0]


class ParameterTests(unittest.TestCase):
    def test_constants(self):
        for text, value, expected in (
            ("LIMIT = 5\n", 5, "ok"),
            ("LIMIT: int = 5\n", 5.0, "ok"),
            ("LIMIT = -5\n", -5, "ok"),
            ("LIMIT = (1, 'a')\n", [1, "a"], "ok"),
            ("LIMIT = 5\n\ndef f():\n    LIMIT = 9\n    return LIMIT\n", 5, "ok"),
            ("LIMIT = 6\n", 5, "mismatch"),
            ("LIMIT = '5'\n", 5, "mismatch"),
            ("LIMIT = True\n", 1, "mismatch"),
            ("OTHER = 5\n", 5, "missing"),
            ("def f():\n    LIMIT = 5\n", 5, "missing"),
            ("# LIMIT = 5\n", 5, "missing"),
            ("LIMIT = 5\nx = [LIMIT for LIMIT in range(2)]\n", 5, "ok"),
            ("LIMIT = 5\nf = lambda: (LIMIT := 6)\n", 5, "ok"),
            ("LIMIT = 5\ndef f():\n    (LIMIT := 6)\n", 5, "ok"),
            ("LIMIT = 5\nx = [(LIMIT := n) for n in y]\n", 5, "unreadable"),
            ("LIMIT = 5\ndef f(n=(LIMIT := 6)):\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\ndef f(*, n=(LIMIT := 6)):\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\ndef f(n: (LIMIT := 6)):\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\nf = lambda n=(LIMIT := 6): n\n", 5, "unreadable"),
            ("LIMIT = 5\n@(LIMIT := g)\ndef f():\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\nclass A((LIMIT := B)):\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5 * 60\n", 300, "unreadable"),
            ("LIMIT = 5\nLIMIT = 5\n", 5, "unreadable"),
            ("LIMIT = 5\nLIMIT += 1\n", 5, "unreadable"),
            ("LIMIT = OTHER = 5\n", 5, "unreadable"),
            ("LIMIT = 5\nif x:\n    LIMIT = 6\n", 5, "unreadable"),
            ("LIMIT = 5\ndef f():\n    global LIMIT\n    LIMIT = 6\n", 5, "unreadable"),
            ("LIMIT = 5\nfrom other import *\n", 5, "unreadable"),
            ("LIMIT = 5\nimport x as LIMIT\n", 5, "unreadable"),
            ("LIMIT = 5\ndel LIMIT\n", 5, "unreadable"),
            ("LIMIT = 5\nfor LIMIT in y:\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\ndef LIMIT():\n    pass\n", 5, "unreadable"),
            ("LIMIT = 5\ntry:\n    y\nexcept E as LIMIT:\n    pass\n", 5, "unreadable"),
            ("LIMIT: int\n", 5, "unreadable"),
            ("LIMIT = 1e999\n", 5, "unreadable"),
            ("LIMIT = (\n", 5, "unreadable"),
            (None, 5, "missing"),
        ):
            with self.subTest(text=text):
                self.assertEqual(state(CODE, value, text), expected)

    def test_settings(self):
        for text, value, expected in (
            ('{"loan": {"limit": 5}}', 5, "ok"),
            ('{"loan": {"limit": 5.0}}', 5, "ok"),
            ('{"loan": {"limit": null}}', None, "ok"),
            ('{"loan": {"limit": {"a": [1]}}}', {"a": [1]}, "ok"),
            ('{"loan": {"limit": 6}}', 5, "mismatch"),
            ('{"loan": {"limit": "5"}}', 5, "mismatch"),
            ('{"loan": {"limit": true}}', 1, "mismatch"),
            ('{"loan": {"limit": 0}}', None, "mismatch"),
            ('{"loan": {"limits": 5}}', 5, "missing"),
            ('{"loan": 5}', 5, "missing"),
            ('{"loan": {"limit": 5, "limit": 6}}', 5, "unreadable"),
            ('{"loan": 1, "loan": {"limit": 5}}', 5, "unreadable"),
            ('{"loan": {"limit": {"a": 1, "a": 1}}}', {"a": 1}, "unreadable"),
            ('{"loan": {"limit": 5, "x": 1, "x": 2}}', 5, "ok"),
            ('{"loan": {"limit": 5}, "x": NaN}', 5, "unreadable"),
            ('{"loan": {"limit": 0.1}}', 0.1, "ok"),
            ('{"loan": {"limit": 1.50}}', 1.5, "ok"),
            ('{"loan": {"limit": 9007199254740993}}', 9007199254740992, "mismatch"),
            ('{"loan": {"limit": 9007199254740993.0}}', 2**53, "unreadable"),
            ('{"loan": {"limit": [1e-400]}}', [0], "unreadable"),
            ('{"loan": {"limit": 1e99999999999999999999}}', 0, "unreadable"),
            ('{"loan": {"limit": 5, "x": 1e-400}}', 5, "ok"),
            ("{", 5, "unreadable"),
            (None, 5, "missing"),
        ):
            with self.subTest(text=text):
                self.assertEqual(state(CONF, value, text), expected)

    def test_pointer_escapes_and_arrays(self):
        text = '{"a/b": {"m~n": [10, 20]}, "": 1}'
        self.assertEqual(state("c.json#/a~1b/m~0n/1", 20, text), "ok")
        self.assertEqual(state("c.json#/a~1b/m~0n/2", 20, text), "missing")
        self.assertEqual(state("c.json#/a~1b/m~0n/01", 20, text), "missing")
        self.assertEqual(state("c.json#/", 1, text), "ok")

    def test_a_value_that_is_not_finite_inside_a_container_is_unreadable(self):
        for text in ("1e309", "[1e309]", "(1, -1e309)", "{'a': [1e309]}", "{1e309}"):
            with self.subTest(text):
                self.assertEqual(state("a.py::A", [1], f"A = {text}\n"), "unreadable")
        self.assertEqual(state("a.py::A", [1], "A = [2]\n"), "mismatch")

    def test_invalid_declarations(self):
        for value in (
            {},
            [CODE],
            [{"ref": CODE}],
            [{"ref": "app/rule.py", "value": 1}],
            [{"ref": "app/rule.py::A.b", "value": 1}],
            [{"ref": "../rule.py::A", "value": 1}],
            [{"ref": "/rule.py::A", "value": 1}],
            [{"ref": "app.json#limit", "value": 1}],
            [{"ref": "app.toml#/limit", "value": 1}],
            [{"ref": CODE, "value": 1}, {"ref": CODE, "value": 2}],
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                declared({"id": "SRS-1", "parameters": value})
        self.assertEqual(declared({"id": "SRS-1"}), [])


class UnassignedTests(unittest.TestCase):
    def test_assigning_a_reference_does_not_change_the_value(self):
        def row(**item):
            return {"id": "SRS-1", "parameters": [item]}

        early = row(value=30, quote="30日")
        placed = row(value=30, quote="30日", ref="a.py::A")
        self.assertFalse(value_changed(early, placed))
        self.assertTrue(value_changed(early, row(value=14, quote="14日")))
        self.assertTrue(
            value_changed(early, row(value=14, quote="14日", ref="a.py::A"))
        )
        self.assertEqual(files_of([early]), set())
        self.assertEqual(files_of([early, placed]), {"a.py"})
