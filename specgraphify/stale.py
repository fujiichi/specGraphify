"""Run today's tests against the code from just before each requirement change."""

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .graph import validate
from .load import loads
from .parameters import files_of, value_changed

LEVELS = {k.lower(): k for k in ("BRS", "StRS", "SyRS", "SRS")}
MENTION = re.compile(r"(?<![A-Za-z])(BRS|StRS|SyRS|SRS)[-_ ]?([0-9]+)", re.IGNORECASE)
TIMEOUT = 300
# Runs inside the copy. Results go to a file because tests may print anything.
RUNNER = """
import json, os, sys, unittest
found, started, problems = {}, {}, []
RANK = ["pass", "skip", "fail", "error"]
class Result(unittest.TestResult):
    # Only an explicit success counts, and the worst outcome of a test wins.
    def note(self, test, outcome):
        case = getattr(test, "test_case", test)
        if type(case).__name__ == "_FailedTest":
            problems.append("could not load " + case._testMethodName)
        elif not isinstance(case, unittest.TestCase):
            if outcome == "error":
                problems.append(case.id() + " failed")
        else:
            old = found.get(case.id(), ["pass"])[0]
            worst = max(old, outcome, key=RANK.index)
            found[case.id()] = [worst, case._testMethodDoc or ""]
    def startTest(self, test):
        super().startTest(test)
        started[test.id()] = test
    def addSuccess(self, test):
        self.note(test, "pass")
    def addFailure(self, test, err):
        self.note(test, "fail")
    def addError(self, test, err):
        self.note(test, "error")
    def addSkip(self, test, reason):
        self.note(test, "skip")
    def addExpectedFailure(self, test, err):
        self.note(test, "skip")
    def addUnexpectedSuccess(self, test):
        self.note(test, "fail")
    def addSubTest(self, test, subtest, err):
        if err:
            failed = issubclass(err[0], test.failureException)
            self.note(test, "fail" if failed else "error")
start, out = sys.argv[1:]
top = "." if os.path.exists(os.path.join(start, "__init__.py")) else None
unittest.defaultTestLoader.discover(start, top_level_dir=top).run(result := Result())
for name, test in started.items():
    if name not in found and type(test).__name__ != "_FailedTest":
        result.note(test, "error")
with open(out, "w", encoding="utf-8") as f:
    json.dump([found, problems], f)
"""


def _git(*args):
    try:
        return subprocess.run(["git", *args], check=False, capture_output=True)
    except FileNotFoundError as exc:
        raise ValueError("git was not found") from exc


def _must(*args):
    p = _git(*args)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip() or "git failed")
    return p.stdout


def _inside(path):
    try:
        rel = path.resolve().relative_to(Path.cwd().resolve())
    except ValueError as exc:
        raise ValueError(f"{path}: must be inside the current directory") from exc
    return rel.as_posix()


def _rows(rev, path, parse=json.loads):
    """Requirements at a revision by ID; empty when absent or unreadable."""
    p = _git("show", f"{rev}:./{path}")
    if p.returncode:
        return {}
    try:
        rows = parse(p.stdout.decode("utf-8-sig"))
        return {r["id"]: r for r in rows if "text" in r and "check" in r}
    except (KeyError, TypeError, ValueError):
        return {}


def _extract(rev, dest, *paths):
    p = _git("archive", "--format=zip", rev, "--", *paths)
    if p.returncode:
        return False
    with zipfile.ZipFile(io.BytesIO(p.stdout)) as z:
        z.extractall(dest)
    return True


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _run(tests, code, head, rev=None, settings=()):
    """Results and run problems of HEAD's tests.

    With rev, the code and the settings files come from that revision.
    """
    with tempfile.TemporaryDirectory() as tmp:
        copy, out = Path(tmp) / "copy", Path(tmp) / "result.json"
        copy.mkdir()
        if not _extract(head, copy):
            raise ValueError("cannot read the current commit")
        if rev:
            for path in code:
                _remove(copy / path)
                if not _extract(rev, copy, path):
                    return {}, []
            for path in settings:
                if not any(path == c or path.startswith(c + "/") for c in code):
                    _remove(copy / path)
                    _extract(rev, copy, path)
            # Tests may live inside the code directory; always use today's tests.
            _remove(copy / tests)
            _extract(head, copy, tests)
        if not (copy / tests).is_dir():
            raise ValueError(f"{tests}: no such directory in the current commit")
        try:
            subprocess.run(
                [sys.executable, "-B", "-c", RUNNER, tests, str(out)],
                cwd=copy,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=TIMEOUT,
                check=False,
            )
            found, problems = json.loads(out.read_text(encoding="utf-8"))
            return found, problems
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {}, ["the test run did not finish"]


def _last_changes(path, head, since):
    """Latest change of the text, check or a value of each current requirement."""
    now, found = _rows(head, path), {}
    span = f"{since}..{head}" if since else head
    log = _must("log", "--first-parent", "--format=%H", span, "--", path)
    for commit in log.decode().split():
        new, old = _rows(commit, path), _rows(f"{commit}^", path)
        for key in now.keys() - found.keys():
            if key in new and key in old:
                fields = {
                    f: {"before": old[key][f], "after": new[key][f]}
                    for f in ("text", "check")
                    if old[key][f] != new[key][f]
                }
                if value_changed(old[key], new[key]):
                    fields["parameters"] = {
                        "before": old[key]["parameters"],
                        "after": new[key]["parameters"],
                    }
                if fields:
                    found[key] = {"commit": commit, "fields": fields}
    return found


def _linked(current):
    """Requirement IDs mentioned by each test name or docstring."""
    linked = {}
    for name, (_, doc) in current.items():
        for level, number in MENTION.findall(name.split(".")[-1] + " " + doc):
            linked.setdefault(f"{LEVELS[level.lower()]}-{number}", set()).add(name)
    return linked


def stale(requirements, code, tests, since=None, current=None):
    """Return one record per changed requirement, notes and test run problems."""
    path, tests = _inside(requirements), _inside(tests)
    code = [_inside(c) for c in code]
    for c in code:
        if c == "." or c == tests or c.startswith(tests + "/"):
            raise ValueError(f"{c}: name the code directory, not the tests or the root")
    head = _must("rev-parse", "--verify", "HEAD").decode().strip()
    if since:
        _must("rev-parse", "--verify", f"{since}^{{commit}}")
    text = _must("show", f"{head}:./{path}").decode("utf-8-sig")
    try:
        rows = loads(text)
        validate(rows)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    for c in code:
        _must("rev-parse", "--verify", f"{head}:./{c}")
    notes = []
    if _must(
        "status", "--porcelain", "--", path, tests, *code, *files_of(rows)
    ).strip():
        notes.append("uncommitted changes are not checked")
    changes = _last_changes(path, head, since)
    if not changes:
        return [], notes, []
    problems = []
    if current is None:
        current, problems = _run(tests, code, head)
        if not current and not problems:
            raise ValueError(f"{tests}: no unittest results in the current commit")
    linked = _linked(current)
    records, runs = [], {}
    for key in sorted(changes, key=lambda k: (k.split("-")[0], int(k.split("-")[1]))):
        change, names = changes[key], sorted(linked.get(key, ()))
        passing = [n for n in names if current[n][0] == "pass"]
        for n in names:
            if n not in passing:
                notes.append(f"{key}: {n} does not pass now ({current[n][0]})")
        result, seen = "no_test", []
        if passing:
            commit = change["commit"]
            if commit not in runs:
                old, new = _rows(f"{commit}^", path), _rows(commit, path)
                settings = files_of([*old.values(), *new.values(), *rows])
                runs[commit] = _run(tests, code, head, f"{commit}^", settings)[0]
            before = {n: runs[commit].get(n, ["error"])[0] for n in passing}
            seen = [n for n in passing if before[n] == "fail"]
            if seen:
                result = "noticed"
            elif all(v == "pass" for v in before.values()):
                result = "not_noticed"
            else:
                result = "unclear"
        records.append(
            {"id": key, "result": result, "tests": seen or passing, **change}
        )
    return records, notes, [f"{tests}: {p}" for p in problems]


def format_stale(records):
    kinds = ("not_noticed", "unclear", "no_test", "noticed")
    counts = {k: [r for r in records if r["result"] == k] for k in kinds}
    yield " ".join(
        [f"changed={len(records)}"] + [f"{k}={len(v)}" for k, v in counts.items()]
    )
    for kind in kinds:
        for r in counts[kind]:
            mark = "  " if kind == "noticed" else "! "
            yield f"{mark}{r['id']} {kind} (changed in {r['commit'][:7]})"
            for field, v in r["fields"].items():
                before, after = (
                    json.dumps(v[s], ensure_ascii=False) for s in ("before", "after")
                )
                yield f"    {field}: {before} -> {after}"
            for name in r["tests"]:
                yield f"    test: {name}"
