"""Put test items and their results in the graph, then derive the matrix from it."""

import posixpath
import re
from pathlib import Path, PurePosixPath

from .graph import ID, combine, is_leaf, undecided
from .load import loads
from .parameters import check, declared, same_declarations, show
from .stale import _git, _inside, _linked, _must, _rows, _run, stale
from .values import unquoted

ITEM = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")
RESULTS = ("pass", "fail", "skip")
REFERENCE = re.compile(
    r"([\w./-]+\.[A-Za-z]\w*)::([A-Za-z_]\w*(?:(?:::|\.)[A-Za-z_]\w*)*)"
)
COMMIT = re.compile(r"[0-9a-f]{7,64}")
FENCE = re.compile(r"\s{0,3}(`{3,}|~{3,})")
FILE = re.compile(r"`([\w./-]+\.[A-Za-z]\w*)`")
# An approved deferral explains missing work, never a failure or a broken link.
DEFERRABLE = {
    "no_refinement",
    "no_design",
    "parameter_unassigned",
    "no_code",
    "no_test",
    "not_passed",
}
# Behaviour is tested against SRS; acceptance is anchored to the business requirement.
TESTED = ("SRS", "BRS")


def _load(head, path):
    text = _must("show", f"{head}:./{path}").decode("utf-8-sig")
    try:
        return loads(text)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _manual_items(rows):
    """Validate manual test items; an item without results is planned work."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("test items: expected a non-empty array")
    seen = set()
    for i, r in enumerate(rows, 1):
        name = r.get("id") if isinstance(r, dict) else None
        if not isinstance(name, str) or not ITEM.fullmatch(name) or ID.fullmatch(name):
            raise ValueError(f"test item {i}: expected an ID such as TC-001")
        if name in seen:
            raise ValueError(f"duplicate test item: {name}")
        seen.add(name)
        if not isinstance(r.get("text"), str) or not r["text"].strip():
            raise ValueError(f"{name}: missing text")
        names = r.get("requirements")
        if not isinstance(names, list) or not names or len(set(names)) != len(names):
            raise ValueError(f"{name}: expected unique requirement IDs")
        results = r.get("results", [])
        if not isinstance(results, list) or any(
            not isinstance(x, dict) or x.get("result") not in RESULTS for x in results
        ):
            raise ValueError(f"{name}: each result must be one of {', '.join(RESULTS)}")
        for x in results:
            for key in ("date", "revision"):
                if not isinstance(x.get(key), str) or not x[key].strip():
                    raise ValueError(f"{name}: a result needs {key}")
    return rows


def _name(node):
    return str(node.get("label", "")).lstrip(".").removesuffix("()")


def _cites(cited, folder, file):
    """Whether a path in a design file means the given file, as Graphify reads it."""
    if posixpath.normpath(str(folder / cited)) == file:
        return True
    return not cited.startswith(".") and (file == cited or file.endswith("/" + cited))


def _under(path, roots):
    return any(path == r or path.startswith(r + "/") for r in roots)


class _Source:
    """Compare Graphify nodes with the committed files they were extracted from."""

    def __init__(self, head, nodes=()):
        self.head, self.files, self.names = head, {}, {}
        for n in nodes:
            if n.get("file_type") == "code":
                self.names.setdefault(n.get("source_file"), []).append(_name(n))

    def text(self, path):
        """The committed text, or None without such a file."""
        p = _git("show", f"{self.head}:./{path}")
        return None if p.returncode else p.stdout.decode("utf-8-sig", "replace")

    def lines(self, path):
        if path not in self.files:
            self.files[path] = (self.text(path) or "").splitlines()
        return self.files[path]

    def _place(self, node):
        path, place = node.get("source_file"), str(node.get("source_location", ""))
        if not isinstance(path, str) or not re.fullmatch(r"L[0-9]+", place):
            return None, 0
        return path, int(place[1:])

    def has(self, node):
        path, line = self._place(node)
        if path is None:
            return True
        lines = self.lines(path)
        return line <= len(lines) and _name(node) in lines[line - 1]

    def _section(self, node, own=False):
        """A design section without code blocks, with the folder it is in.

        With own, stop at the first heading below it.
        """
        path, line = self._place(node)
        if path is None or not path.endswith(".md"):
            return "", PurePosixPath()
        lines = self.lines(path)[line - 1 :]
        level = len(lines[0]) - len(lines[0].lstrip("#")) if lines else 0
        section, fence = lines[:1], None
        for text in lines[1:]:
            mark, edge = re.match(r"(#{1,6})\s", text), FENCE.match(text)
            if fence:
                if (
                    edge
                    and edge[1].startswith(fence)
                    and not text[edge.end() :].strip()
                ):
                    fence = None
                continue
            if edge:
                fence = edge[1]
                continue
            if mark and (own or len(mark[1]) <= level):
                break
            section.append(text)
        return "\n".join(section), PurePosixPath(path).parent

    def broken(self, node, code):
        """References such as `app/rule.py::allowed` that no longer resolve."""
        text, folder = self._section(node)
        found = []
        for file, chain in REFERENCE.findall(text):
            files = file, str(folder / file)
            names = re.split(r"::|\.", chain)
            if not any(
                all(self._defines(f, n, i > 0) for i, n in enumerate(names))
                for f in files
            ):
                found.append(f"{file}::{chain}")
        # A bare name may be an output or an example, so only full paths can be broken.
        for file in FILE.findall(text):
            if _under(file, code) and not self.exists(file):
                found.append(file)
        return found

    def old_link(self, node, link, target, owners):
        """Whether the design no longer mentions the target of a Graphify link."""
        text, folder = self._section(node)
        if not text:
            return False
        path, line = self._place({**link, "source_file": node["source_file"]})
        if path:
            lines = self.lines(path)
            text = lines[line - 1] if line <= len(lines) else ""
        name, file = _name(target), str(target.get("source_file", ""))
        cited = [
            (f, re.split(r"::|\.", chain))
            for f, chain in REFERENCE.findall(text)
            if re.split(r"::|\.", chain)[-1] == name
        ]
        if cited:
            return not any(
                _cites(f, folder, file) and (len(c) == 1 or c[-2] in owners)
                for f, c in cited
            )
        return not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)

    def unlinked(self, node, targets, code):
        """Whether the design names a function that Graphify should have linked."""
        text, folder = self._section(node, own=True)
        for cited, chain in REFERENCE.findall(text):
            names = re.split(r"::|\.", chain)
            name, indent = names[-1], r"\s*" if len(names) > 1 else ""
            files = [
                f
                for f in dict.fromkeys((str(folder / cited), cited))
                if _under(f, code) and self._defines(f, name, len(names) > 1)
            ]
            if not files or any(
                _name(t) == name and _cites(cited, folder, str(t.get("source_file")))
                for t in targets
            ):
                continue
            known = self.names.get(files[0], []).count(name)
            # Graphify skips constants and ambiguous names, so expect neither.
            define = rf"{indent}(?:(?:async\s+)?def|class)\s+{name}\b"
            new = files[0].endswith(".py") and any(
                re.match(define, x) for x in self.lines(files[0])
            )
            if known == 1 or (not known and new):
                return True
        return False

    def exists(self, path):
        return _git("cat-file", "-e", f"{self.head}:./{path}").returncode == 0

    def named(self, node, code):
        """Committed code files that a design section names, such as `app/ui.css`."""
        text, folder = self._section(node)
        found = []
        for file in FILE.findall(text):
            for path in (str(PurePosixPath(file)), str(folder / file)):
                if _under(path, code) and path not in found and self.exists(path):
                    found.append(path)
        return found

    def _defines(self, file, name, nested=False):
        lines = self.lines(file)
        if file.endswith(".py"):
            member = r"\s*(?:self\.)?" if nested else ""
            define = (
                rf"\s*(?:(?:async\s+)?def|class)\s+{name}\b"
                rf"|{member}{name}\s*[:=]"
            )
            return any(re.match(define, x) for x in lines)
        # Other languages: trust the names Graphify extracted. Without any, a mention
        # in the file is all that can be checked.
        if lines and file in self.names:
            return name in self.names[file]
        return any(re.search(rf"\b{name}\b", x) for x in lines)


def _test_nodes(graph, tests):
    """Graphify nodes of test methods by (file, class, method)."""
    by_id = {n["id"]: n for n in graph["nodes"]}
    found = {}
    for link in graph["links"]:
        if link.get("relation") == "method":
            owner, method = by_id[link["source"]], by_id[link["target"]]
            path = str(method.get("source_file", ""))
            if _under(path, [tests]):
                found[path, owner.get("label"), _name(method)] = method
    return found


def _find_test(nodes, tests, name):
    *module, owner, method = name.split(".")
    path = "/".join(module) + ".py"
    for candidate in (path, f"{tests}/{path}"):
        if (candidate, owner, method) in nodes:
            return nodes[candidate, owner, method]
    return None


def _commit(name, revision):
    """The full commit ID; a branch, tag or HEAD could move after the check."""
    short = revision.strip().lower()
    p = _git("rev-parse", "--verify", f"{short}^{{commit}}")
    full = p.stdout.decode().strip()
    if not COMMIT.fullmatch(short) or p.returncode or not full.startswith(short):
        raise ValueError(
            f"{name}: revision {revision} is not a commit ID of this repository; "
            "record the commit that was checked, not the current one"
        )
    return full


def trace(requirements, graph, code, tests, items=None, since=None, guard=None):
    """Return the graph with test items and results, plus notes.

    guard receives the committed requirements before any test runs.
    """
    path, tests = _inside(requirements), _inside(tests)
    code = [_inside(c) for c in code]
    head = _must("rev-parse", "--verify", "HEAD").decode().strip()
    rows = _load(head, path)
    merged, warnings = combine(rows, graph, path)
    if guard:
        guard(rows)
    manual = _manual_items(_load(head, _inside(items))) if items else []
    current, changed, notes, problems = {}, [], [], []
    if _git("rev-parse", "--verify", f"{head}:./{tests}").returncode:
        notes.append(f"{tests}: no automated tests in the current commit")
    else:
        current, problems = _run(tests, code, head)
        changed, notes, _ = stale(
            requirements, [Path(c) for c in code], Path(tests), since, current
        )
        # Every linked test appears in the matrix, so these notes add nothing.
        notes = [n for n in notes if "does not pass now" not in n]
    nodes, links = merged["nodes"], merged["links"]
    by_id = {n["id"]: n for n in nodes}
    source, methods = _Source(head, graph["nodes"]), _test_nodes(graph, tests)
    now = {r["id"]: r for r in rows}
    wanted = {r["id"]: declared(r) for r in rows}
    gaps = {key: set() for key in now}
    general = [
        w
        for w in warnings
        if not any(
            x in w
            for x in ("no refinement", "parent unresolved", "no Graphify", ": quote_")
        )
    ]
    for w in warnings:
        if "no refinement" in w:
            gaps[w.split(":")[0]].add("no_refinement")
        elif "parent unresolved" in w:
            gaps[w.split(":")[0]].add("parent_unresolved")
        elif ": quote_" in w:
            key, problem = w.split(": ", 1)
            gaps[key].add(problem)
    general += [f"{tests}: {p}" for p in problems]

    def add(node):
        if node["id"] in by_id:
            raise ValueError(f"duplicate graph ID: {node['id']}")
        by_id[node["id"]] = node
        nodes.append(node)

    def connect(a, b, relation, meaning, file):
        links.append(
            {
                "source": a,
                "target": b,
                "relation": relation,
                "meaning": meaning,
                "weight": 1.0,
                "confidence": "EXTRACTED",
                "source_file": file,
            }
        )

    def file_node(file):
        """Graphify's node for a file, or a new one for types it does not extract."""
        label = PurePosixPath(file).name
        for n in nodes:
            if n.get("source_file") == file and n.get("label") == label:
                return n
        node = {"id": f"FILE:{file}", "label": label, "file_type": "code"}
        add({**node, "node_kind": "file", "source_file": file})
        return nodes[-1]

    linked = _linked(current)
    names = {}
    for key, found in linked.items():
        for name in found:
            names.setdefault(name, []).append(key)
    for name, (result, _) in sorted(current.items()):
        if name not in names and result in ("fail", "error"):
            general.append(f"{name}: test_failed (no requirement ID)")
    for name in sorted(names):
        result, doc = current[name]
        key, method = f"TEST:{name}", _find_test(methods, tests, name)
        file = method["source_file"] if method else tests
        add(
            {
                "id": key,
                "label": " ".join(doc.split()) or name.split(".")[-1],
                "file_type": "document",
                "node_kind": "test_item",
                "source_file": file,
                "test_kind": "automated",
                "result": result,
                "revision": head,
                "in_graph": method is not None and source.has(method),
            }
        )
        if method:
            connect(key, method["id"], "references", "implemented_by", file)
        for r in sorted(names[name]):
            if r in now:
                connect(r, key, "requires", "verified_by", file)
            else:
                general.append(f"{name}: unknown requirement {r}")
    for item in manual:
        last = item.get("results", [])[-1:]
        file, checked = _inside(items), {}
        if last:
            rev = _commit(item["id"], last[0]["revision"])
            checked = _rows(rev, path, loads)
        add(
            {
                "id": item["id"],
                "label": f"{item['id']} {item['text']}",
                "file_type": "document",
                "node_kind": "test_item",
                "source_file": file,
                "test_kind": "manual",
                "result": last[0]["result"] if last else "planned",
                "revision": rev if last else None,
                "test_item": item,
            }
        )
        for r in item["requirements"]:
            if r not in now:
                general.append(f"{item['id']}: unknown requirement {r}")
                continue
            old = checked.get(r, {})
            same = all(old.get(f) == now[r][f] for f in ("text", "check"))
            same = same and same_declarations(old, now[r])
            connect(r, item["id"], "requires", "verified_by", file)
            links[-1]["outdated"] = bool(last) and not same
    for r in changed:
        by_id[r["id"]]["last_change"] = {
            "revision": r["commit"],
            "tests": r["result"],
            "fields": r["fields"],
        }
    for key, params in wanted.items():
        states = []
        for x in params:
            if "ref" not in x:
                gaps[key].add("parameter_unassigned")
                states.append(
                    {**x, "expected": show(x["value"]), "state": "unassigned"}
                )
                continue
            file = re.split("::|#", x["ref"])[0]
            state, actual = check(x, source.text(file))
            states.append(
                {**x, "expected": show(x["value"]), "state": state, "actual": actual}
            )
            if state != "ok":
                gaps[key].add(f"parameter_{state}")
            if state == "missing":
                continue
            target = f"PARAM:{x['ref']}"
            if target not in by_id:
                constant = "::" in x["ref"]
                add(
                    {
                        "id": target,
                        "label": x["ref"].split("::" if constant else "#")[1],
                        "file_type": "code",
                        "node_kind": "parameter",
                        "source_file": file,
                    }
                )
            connect(key, target, "references", "sets_value", path)
        if states:
            by_id[key]["parameters"] = states
    out, owners, dropped = {}, {}, []
    for link in links:
        out.setdefault(link["source"], []).append(link)
        if link.get("relation") in ("method", "contains"):
            owners.setdefault(link["target"], set()).add(_name(by_id[link["source"]]))
    for key, row in now.items():
        found, level = gaps[key], key.split("-")[0]
        design, targets, tested, old = [], [], [], False
        for link in out.get(key, []):
            node = by_id[link["target"]]
            if link.get("meaning") == "traces_to":
                design.append(node)
            elif link.get("meaning") == "verified_by":
                tested.append((node, link))
        for node in design:
            reached = []
            for x in out.get(node["id"], []):
                n = by_id[x["target"]]
                if x["relation"] == "contains":
                    continue
                if n.get("file_type") == "code" and source.old_link(
                    node, x, n, owners.get(n["id"], ())
                ):
                    old = True
                    if x not in dropped:
                        dropped.append(x)
                    continue
                reached.append(n)
            old = old or source.unlinked(node, reached, code)
            for n in [node, *reached]:
                file = str(n.get("source_file", ""))
                if (
                    n.get("file_type") == "code"
                    and _under(file, code)
                    and not _under(file, [tests])
                    and n not in targets
                ):
                    targets.append(n)
        outdated = old or not all(source.has(n) for n in design + targets)
        for node in design:
            for file in source.named(node, code):
                if _under(file, [tests]) or any(
                    n.get("source_file") == file for n in targets
                ):
                    continue
                target = file_node(file)
                targets.append(target)
                if not any(
                    x["source"] == node["id"] and x["target"] == target["id"]
                    for x in links
                ):
                    connect(
                        node["id"],
                        target["id"],
                        "references",
                        "names_file",
                        node["source_file"],
                    )
        if any(source.broken(n, code) for n in design):
            found.add("broken_reference")
        if level == "SRS":
            if not design:
                found.add("no_design")
            elif not targets and not old:
                found.add("no_code")
        if outdated or any(n.get("in_graph") is False for n, _ in tested):
            found.add("graph_outdated")
        valid = [
            n for n, x in tested if n["result"] == "pass" and not x.get("outdated")
        ]
        if any(n["result"] in ("fail", "error") for n, _ in tested):
            found.add("test_failed")
        # Another item that passes does not confirm this one again.
        if any(n["result"] == "pass" and x.get("outdated") for n, x in tested):
            found.add("recheck")
        elif not valid and tested and "test_failed" not in found:
            found.add("not_passed")
        if not tested and (level in TESTED or is_leaf(row)):
            found.add("no_test")
        change = by_id[key].get("last_change", {}).get("tests")
        confirmed = any(n["test_kind"] == "manual" for n in valid)
        if change in ("not_noticed", "unclear") and not confirmed:
            found.add(f"change_{change}")
        if "deferred" in row:
            d = row["deferred"]
            found -= DEFERRABLE
            if not isinstance(d, dict) or any(
                not isinstance(d.get(k), str) or not d[k].strip()
                for k in ("reason", "approval")
            ):
                found.add("deferral_incomplete")
        by_id[key]["trace_code"] = [n["id"] for n in targets]
        by_id[key]["trace_gaps"] = sorted(found)
    # Graph searches ignore marks on a link, so old design links must not stay a path.
    links[:] = [x for x in links if x not in dropped]
    merged["trace"] = {
        "revision": head,
        "general_gaps": general,
        "outdated_links": dropped,
    }
    return merged, notes + undecided(rows)


def gaps_of(graph):
    """List every gap recorded in the graph."""
    found = [
        f"{n['id']}: {gap}" for n in graph["nodes"] for gap in n.get("trace_gaps", [])
    ]
    return found + graph["trace"]["general_gaps"]


def matrix(graph):
    """Render the matrix from the graph alone; nothing here is written by hand."""
    by_id = {n["id"]: n for n in graph["nodes"]}

    def cell(parts):
        text = "<br>".join(" ".join(str(p).split()).replace("|", "\\|") for p in parts)
        return text or "-"

    yield "# 要求の対応表"
    yield ""
    yield f"`{graph['trace']['revision'][:12]}` から自動で作成。手で編集しないでください。"
    yield "「対応あり」はつながりの存在だけを示し、要求を満たした証明ではありません。"
    yield ""
    yield "| 要求 | 上位 | 設計 | コード | パラメータ | テスト項目 | 最後の変更 | 欠け |"
    yield "|---|---|---|---|---|---|---|---|"
    out = {}
    for link in graph["links"]:
        out.setdefault(link["source"], []).append(link)
    for n in graph["nodes"]:
        if n.get("node_kind") != "requirement":
            continue
        row, design, tested = n["requirement"], [], []
        for link in out.get(n["id"], []):
            other = by_id[link["target"]]
            if link.get("meaning") == "traces_to":
                design.append(other.get("label", other["id"]))
            elif link.get("meaning") == "verified_by":
                state = "要再確認" if link.get("outdated") else other["result"]
                tested.append(f"[{state}] {other['label']}")
        places = []
        for i in n["trace_code"]:
            file, name = by_id[i].get("source_file"), str(by_id[i]["label"])
            whole = PurePosixPath(str(file)).name == name
            places.append(file if whole else f"{file}::{name.lstrip('.')}")
        values = []
        for x in n.get("parameters", []):
            text = f"{x.get('ref', x.get('quote'))} = {x['expected']}"
            if x["state"] == "unassigned":
                text += "（対応先が未記入）"
            elif x["state"] == "mismatch":
                text += f"（実際は {x['actual']}）"
            elif x["state"] != "ok":
                text += (
                    "（見つからない）" if x["state"] == "missing" else "（読めない）"
                )
            if "conversion" in x:
                text += f"（換算: {x['conversion']}）"
            values.append(text)
        change = n.get("last_change")
        deferred = row.get("deferred")
        gaps = list(n["trace_gaps"])
        if isinstance(deferred, dict):
            gaps.append(
                f"延期: {deferred.get('reason')}（承認: {deferred.get('approval')}）"
            )
        cells = (
            [n["label"]],
            row["parents"] or (["未決"] if "parent_unresolved" in gaps else []),
            design,
            places,
            values,
            tested,
            [f"{change['revision'][:7]} {change['tests']}"] if change else [],
            gaps,
        )
        yield "| " + " | ".join(cell(c) for c in cells) + " |"
    waiting = [
        n
        for n in graph["nodes"]
        if n.get("node_kind") == "requirement"
        and n["requirement"].get("status") == "open"
    ]
    if waiting:
        yield ""
        yield "## 未決の要求"
        yield ""
        yield "`status` が `open` の要求です。上位とつながっていても、内容は決まっていません。"
        yield ""
        for n in waiting:
            yield "- " + cell([n["label"]])
    loose = [
        (n["id"], unquoted(n["requirement"], n["requirement"].get("parameters", [])))
        for n in graph["nodes"]
        if n.get("node_kind") == "requirement" and n["id"].startswith("SRS-")
    ]
    if any(found for _, found in loose):
        yield ""
        yield "## 引用で結ばれていない数値（参考）"
        yield ""
        yield "`parameters` の `quote` がない SRS の数値です。欠けには数えません。"
        yield "コードや設定が持つ値が残っていないかを、人が確かめてください。"
        yield ""
        yield "| 要求 | 数値 |"
        yield "|---|---|"
        for key, found in loose:
            if found:
                yield f"| {key} | {cell(found)} |"
    if graph["trace"]["general_gaps"]:
        yield ""
        yield "## そのほかの欠け"
        yield ""
        for g in graph["trace"]["general_gaps"]:
            yield f"- {g}"
