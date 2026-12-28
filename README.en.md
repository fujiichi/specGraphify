# specGraphify

[日本語](README.md)

Trace requirements from business goals to Markdown design headings and functions in an existing Graphify graph. The CLI runs locally on Python 3.10+ with no runtime dependencies. You can author and compare requirements without installing Graphify.

## Quick start

Run `python -m pip install .` in this checkout. In your own project, give your agent a UTF-8 brief and ask it to run `specgraphify prompt brief.md` and follow the printed instructions. The bundled instructions are in Japanese. The CLI itself does not call an AI service. For repeat use, `specgraphify skill` prints a shared SKILL.md for Codex and Claude Code. v0.2.0 was tried with Claude Code only, not yet with Codex. `trace`, added in v0.3.0, was tried on a copy of one finished JavaScript project, not during ongoing development. Quoting values, added in v0.5.0, was tried with Claude Code on four made-up briefs.

```sh
specgraphify check requirements.json
specgraphify build requirements.json
```

Keep the original JSON when revising a brief. Ask your agent to write a separate candidate, retaining existing IDs. Review field changes before adopting it.

```sh
specgraphify diff requirements.json candidate.json
specgraphify diff requirements.json candidate.json --json
```

The comparison matches exact IDs and separates additions, removal candidates, field changes and source-only edits. Order of records, parents and targets is ignored. Booleans and numbers are different values (`true` is not `1`). For your own custom keys, a missing key differs from `null`: it prints as `(absent)`, and `--json` omits that side (`before` or `after`). For the optional fields listed below, missing and `null` are the same. Both files must contain valid, non-empty arrays. A successful comparison returns 0 even with changes. Structural warnings return 1 with output. Piped or redirected `--json` output is ASCII with `\uXXXX` escapes. Other output is UTF-8. If PowerShell garbles it in a pipeline, run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first. Input errors return 2, including numbers that are not finite (`NaN`, `Infinity`, `1e999`).

## Keep a record of checks

A connected path, or a test suite that passes, does not show that the current requirement was checked. Old tests can still pass after a condition changes. Put the requirement ID in test names or descriptions, and add a test when a condition changes. For manual and field checks, note the date, the version (commit or tag), the requirement ID, the values tried and the result. Keep the requirements JSON and these notes in Git, so the wording at the time of each check can be recovered. specGraphify does not read free-form notes or decide whether a requirement is confirmed.

## Check that tests noticed a requirement change

`specgraphify stale --code app` runs today's `unittest` tests against the code from just before each requirement last changed. Tests are matched by the requirement ID in their name or docstring. `not_noticed` means every matching test also passes on the old code, so compare the two wordings and add a test if the condition changed. `unclear` means the tests could not finish on the old code, and `no_test` means no passing test names the ID. `noticed` does not mean the requirement is verified, and unchanged requirements are not checked. Only committed files are used; change a requirement and its code in the same commit. The command runs current and past code in a temporary copy, so use it only on repositories you trust. It exits with 1 for `not_noticed` or `unclear`, 2 for input errors, and 0 otherwise.

## Put test items in the graph and generate the matrix

`specgraphify trace --code app --items test-items.json` writes `specgraphify-out/graph.json` and a readable `specgraphify-out/rtm.md`. Run `graphify update . --no-cluster` first, ignore both output directories in Git, and never edit the matrix by hand. Automated tests are run and become graph nodes linked from requirements (`meaning` is `verified_by`), under the same conditions as `stale`. Manual test items come from the optional JSON file, oldest result first:

```json
[{"id": "TC-001", "text": "Staff can refuse a fourth request",
  "requirements": ["BRS-001"],
  "results": [{"date": "2026-01-10", "revision": "3f2a9c1", "result": "pass"}]}]
```

Every SRS needs a design heading, code under `--code` and a passing test. Every BRS needs a passing test item. The command also reports broken `path.py::name` references in the design, requirements changed since a manual check (`recheck`), changes no test noticed and an outdated Graphify graph. To postpone a requirement, add `"deferred": {"reason": "...", "approval": "..."}` to it; failures and broken links are still reported. The exit code is 1 when there are gaps, 0 when there are none and 2 for input errors. No gaps means that the links exist. It does not show that the tests are sufficient or that manual results and approvals are true. A code change after a manual check is not reported.

Record the ID of the commit that was checked in `revision`; branches, tags and `HEAD` are rejected because they can move. Tests or modules that fail to load, and design references that no longer match the Graphify graph, are reported as gaps.

## Compare required values with constants and settings

Add `"parameters": [{"ref": "app/storage.py::FREE_DAYS", "value": 30}, {"ref": "config/app.json#/loan/limit", "value": 7}]` to a requirement, and `trace` compares each value with the committed one. A `ref` is a module-level Python constant or a JSON item (JSON Pointer). `parameter_mismatch` means the values differ, `parameter_missing` means the file, constant or item does not exist, and `parameter_unreadable` means the value cannot be read with certainty, for example an expression, a second assignment or a repeated JSON key. Write the value the requirement calls for, not a copy of the code. Only written references are checked: undeclared values, changes at run time, environment variables, units and values derived from others are not. Changing a declaration, or adding one, marks earlier manual checks as `recheck`. A match does not show that the constant or setting is actually used, so confirm behaviour with tests. A value written directly in an expression has no name to refer to; give required values a constant or a setting.

Add `"quote": "30日"` to a parameter to name the words of the requirement that state the value. The commands then also report a quote that is gone (`quote_missing`), occurs more than once (`quote_ambiguous`), shows another number (`quote_mismatch`) or holds no single plain number (`quote_unreadable`). Quotes are looked up in `text`, or in `check` with `"quote_from": "check"`. While no code exists, write only `value` and `quote`; `trace` reports `parameter_unassigned` until `ref` is added. Which numbers the software must hold is a judgement, so the bundled skill tells agents to quote them when they write requirements. For a unit conversion, explain it in `"conversion"`; the quoted number is then not compared with the value, but it must appear in the explanation (`quote_unconverted`). Whether the conversion is right is for people to check. `rtm.md` lists numbers in SRS text that no quote covers. The list is a reminder, not a gap, because many such numbers never appear in code.

## Records and traceability

The five required keys from v0.1 still work. Each record has a unique `id` (level, hyphen, digits), a single requirement in `text`, a list of immediate `parents`, an observable `check` and a `source` reference. Follow the order BRS, StRS, SyRS, SRS. Only BRS has no parents, with one exception. When a request has no known purpose, keep it at its own level with `"parents": []` and `"status": "open"` instead of linking it to a purpose that does not fit. `check`, `build` and `diff` report `parent unresolved` and return 1, and `trace` reports `parent_unresolved`, until someone adds the purpose, links the request or withdraws it. Every open requirement, linked or not, is also listed as a `note:`, which does not change the exit code. The tool cannot tell whether a link is right or whether a request is missing. These levels draw on ISO/IEC/IEEE 29148. The link rules are specific to this tool.

Optional fields include `origin` (explicit, derived, assumed), `rationale`, `assumption`, `status` (open, confirmed), `no_refinement` and `targets` (Graphify node IDs). Missing status implies no confirmation. Other values under these optional names, as v0.1 files may contain, are kept and reported as a `note:` on stderr without changing the exit code. Treat inferences and unresolved decisions separately. In `no_refinement`, state why a requirement needs no lower one, for example a document or a response time met by the whole system; `trace` then expects a test item for that requirement itself.

To connect code, install `graphifyy==0.9.133`, which needs Python 3.11.5 or later, below 3.15. Start a design heading with the exact ID, e.g. `## SRS-001 Title`, and mention the implementation as an inline code reference of the form `relative/path.py::function_name`. Run these commands in the target project, substituting your ID and function.

```sh
graphify update . --no-cluster
specgraphify build --graph graphify-out/graph.json
graphify path BRS-001 "function_name()" --graph specgraphify-out/graph.json --undirected
graphify path "function_name()" BRS-001 --graph specgraphify-out/graph.json --undirected
```

`graphify affected "function_name()" --graph specgraphify-out/graph.json --depth 8` lists what a change to a function may touch, up to the business requirements. It does not follow constants or relations of meaning, so a place missing from the list may still be affected. For this, the relation names changed after 0.2.0: `refined_by` is now `requires` and `traces_to` is now `references`. The old names remain in the `meaning` attribute of each link.

`trace` cannot report code changed after a manual check while the requirement stayed the same, a test without a requirement ID that misses a change, or a value replaced at run time. A change of wording alone may be reported as `change_not_noticed`.

The merged graph goes to a separate file. A path establishes traceability. Use independent tests to check behavior.
