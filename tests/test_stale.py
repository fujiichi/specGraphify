import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from specgraphify import main

CODE = "LIMIT = {}\n\n\ndef allowed(n):\n    return n <= LIMIT\n"
TEST = '''import unittest

from app import rule


class RuleTest(unittest.TestCase):
    def test_{name}(self):
        """{doc}"""
        {body}
'''


def rows(text, check="c"):
    first = [("BRS-1", []), ("StRS-1", ["BRS-1"]), ("SyRS-1", ["StRS-1"])]
    made = [
        {"id": k, "text": k, "parents": p, "source": "L", "check": "c"}
        for k, p in first
    ]
    last = {"id": "SRS-1", "text": text, "parents": ["SyRS-1"], "source": "L"}
    return made + [{**last, "check": check}]


class StaleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.git("init", "-q")
        self.write("app/__init__.py", "")
        self.write("tests/__init__.py", "")

    def git(self, *args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        cmd = ["git", *who, "-c", "commit.gpgsign=false", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, text=None, code=None, test=None, check="c"):
        if text:
            self.write("requirements.json", json.dumps(rows(text, check)))
        if code:
            self.write("app/rule.py", code)
        if test:
            self.write("tests/test_rule.py", test)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(["stale", "--code", "app", *args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def limits(self, body, name="limit", doc="SRS-1: limit"):
        """The limit drops from 5 to 3 while the test is given."""
        self.commit("5まで", CODE.format(5), TEST.format(name="x", doc="", body="pass"))
        test = TEST.format(name=name, doc=doc, body=body)
        self.commit("3まで", CODE.format(3), test)

    def test_noticed(self):
        self.limits("self.assertFalse(rule.allowed(4))")
        code, out, err = self.run_cli()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("changed=1 not_noticed=0 unclear=0 no_test=0 noticed=1", out)
        self.assertIn("test: tests.test_rule.RuleTest.test_limit", out)

    def test_old_value_still_passes(self):
        self.limits("self.assertFalse(rule.allowed(9))")
        code, out, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("! SRS-1 not_noticed", out)
        self.assertIn('text: "5まで" -> "3まで"', out)

    def test_expected_value_taken_from_the_code(self):
        self.limits("self.assertFalse(rule.allowed(rule.LIMIT + 1))")
        self.assertEqual(self.run_cli()[0], 1)

    def test_id_in_test_name_is_exact(self):
        body = "self.assertFalse(rule.allowed(4))"
        self.limits(body, name="srs_1_limit", doc="")
        self.assertIn(" noticed=1", self.run_cli()[1])
        self.write("tests/test_rule.py", TEST.format(name="srs_01", doc="", body=body))
        self.commit()
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("! SRS-1 no_test", out)

    def test_error_is_unclear(self):
        body = "self.assertFalse(rule.newer(4))"
        self.commit("5まで", CODE.format(5), TEST.format(name="x", doc="", body="pass"))
        newer = CODE.format(3).replace("allowed", "newer")
        self.commit("3まで", newer, TEST.format(name="a", doc="SRS-1", body=body))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("! SRS-1 unclear", out)

    def test_import_error_and_missing_old_code_are_unclear(self):
        self.write("tests/__init__.py", "")
        self.commit("5まで")
        self.git("rm", "-rq", "--cached", "app")
        self.git("commit", "-qm", "no code")
        test = TEST.format(name="a", doc="SRS-1", body="rule.allowed(3)")
        self.commit("3まで", CODE.format(3), test)
        self.assertIn("! SRS-1 unclear", self.run_cli()[1])

    def test_failing_subtest_is_noticed(self):
        body = "for n in (4, 9):\n            with self.subTest(n):\n"
        self.limits(body + "                self.assertFalse(rule.allowed(n))")
        self.assertIn(" noticed=1", self.run_cli()[1])

    def test_unchanged_and_added_requirements_are_not_listed(self):
        test = TEST.format(name="a", doc="SRS-1", body="rule.allowed(3)")
        self.commit("3まで", CODE.format(3), test)
        self.commit(code=CODE.format(4))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("changed=0 "))

    def test_latest_change_and_since(self):
        self.limits("self.assertFalse(rule.allowed(4))")
        self.git("tag", "v1")
        self.assertIn("changed=0", self.run_cli("--since", "v1")[1])
        self.commit("3冊まで")
        code, out, _ = self.run_cli("--since", "v1")
        self.assertEqual(code, 1)
        self.assertIn('text: "3まで" -> "3冊まで"', out)
        self.assertNotIn("5まで", out)

    def test_parameter_value_change_restores_the_old_setting(self):
        code = (
            "import json\nfrom pathlib import Path\n\n\ndef allowed(n):\n"
            "    path = Path(__file__).parent.parent / 'config' / 'app.json'\n"
            "    return n <= json.loads(path.read_text())['limit']\n"
        )

        def declare(value, limit, *more):
            made = rows("a limit")
            made[3]["parameters"] = [
                {"ref": "config/app.json#/limit", "value": value},
                *({"ref": f"config/app.json#/{k}", "value": 1} for k in more),
            ]
            self.write("requirements.json", json.dumps(made))
            self.write("config/app.json", json.dumps({"limit": limit, "x": 1}))
            self.commit()

        def refuse(n):
            body = f"self.assertFalse(rule.allowed({n}))"
            return TEST.format(name="limit", doc="SRS-1: limit", body=body)

        self.write("app/rule.py", code)
        self.write("tests/test_rule.py", refuse(4))
        declare(5, 5)
        declare(3, 3)
        self.assertIn("SRS-1 noticed", self.run_cli()[1])
        self.commit(test=refuse(9))
        self.assertIn("! SRS-1 not_noticed", self.run_cli()[1])
        # Writing one more declaration does not change what is required.
        first = self.git("rev-parse", "HEAD").strip()
        declare(3, 3, "x")
        self.assertIn("changed=0", self.run_cli("--since", first)[1])

    def test_check_change_counts(self):
        self.limits("self.assertFalse(rule.allowed(4))")
        self.commit("3まで", check="境界も確かめる")
        self.assertIn('check: "c" -> "境界も確かめる"', self.run_cli()[1])

    def test_skipped_test_is_not_evidence(self):
        self.limits("self.skipTest('later')")
        code, out, err = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("! SRS-1 no_test", out)
        self.assertIn("does not pass now (skip)", err)

    def test_skipped_subtest_is_not_evidence(self):
        loop = "for n in (4, 9):\n            with self.subTest(n):\n                "
        skip = "self.skipTest('later')"
        for body in (skip, f"if n == 9: {skip}\n                rule.allowed(n)"):
            with self.subTest(body):
                self.limits(loop + body)
                _, out, err = self.run_cli()
                self.assertIn("! SRS-1 no_test", out)
                self.assertIn("does not pass now (skip)", err)

    def test_failed_subtest_beats_a_skip(self):
        body = "for n in (4, 9):\n            with self.subTest(n):\n                "
        self.limits(body + "self.fail() if n == 4 else self.skipTest('later')")
        self.assertIn("does not pass now (fail)", self.run_cli()[2])

    def test_unloadable_module_is_reported(self):
        self.limits("self.assertFalse(rule.allowed(4))")
        self.write("tests/test_other.py", "import nowhere\n")
        self.commit()
        code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn(" noticed=1", out)
        self.assertIn("tests: could not load tests.test_other", err)

    def test_tests_inside_code_are_kept_current(self):
        self.commit("5まで", CODE.format(5))
        self.write("app/tests/__init__.py", "")
        body = "self.assertFalse(rule.allowed(4))"
        test = TEST.format(name="a", doc="SRS-1", body=body)
        self.write("app/tests/test_rule.py", test)
        self.commit("3まで", CODE.format(3))
        self.assertIn(" noticed=1", self.run_cli("--tests", "app/tests")[1])

    def test_repository_is_untouched_and_dirty_files_are_noted(self):
        self.limits("print('noise'); self.assertFalse(rule.allowed(4))")
        self.write("app/rule.py", CODE.format(7))
        before = self.git("status", "--porcelain")
        code, out, err = self.run_cli()
        self.assertEqual(code, 0)
        self.assertNotIn("noise", out)
        self.assertIn("note: uncommitted changes are not checked", err)
        self.assertEqual(before, self.git("status", "--porcelain"))
        self.assertIn("7", (self.root / "app/rule.py").read_text(encoding="utf-8"))

    def test_works_from_a_subdirectory(self):
        self.root = self.root / "sub"
        self.write("app/__init__.py", "")
        self.write("tests/__init__.py", "")
        os.chdir(self.root)
        self.limits("self.assertFalse(rule.allowed(4))")
        self.assertIn(" noticed=1", self.run_cli()[1])

    def test_input_errors(self):
        self.limits("self.assertFalse(rule.allowed(4))")
        for args in (
            ["--code", "missing"],
            ["--code", "tests"],
            ["--code", "."],
            ["--code", ".."],
            ["--since", "nowhere"],
            ["--tests", "missing"],
            ["missing.json"],
        ):
            with self.subTest(args):
                code, out, _ = self.run_cli(*args)
                self.assertEqual((code, out), (2, ""))

    def test_outside_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                self.assertEqual(self.run_cli()[0], 2)
            finally:
                os.chdir(self.root)


if __name__ == "__main__":
    unittest.main()
