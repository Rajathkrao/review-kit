# Changelog

Claude Code picks up a new release only when `version` in `.claude-plugin/plugin.json` goes up.
Compare the top entry here with the `rk v…` on a report's Execution line, or with `/plugin` → Installed.

## 1.9.1 · 2026-12-06
Three fixes to refine's apply-stage checks.
- `compare_impl.py` keeps types when it normalizes results, also inside containers and dict keys:
  `True` vs `1`, `1` vs `1.0`, `1.0` vs `"1.0"` and an `IntEnum` vs a plain int are now differences
  (before, `True == 1` made them look identical).
- `compare_impl.py` reports blocked network as its own result: `"status": "blocked"`, exit 4, and
  "verification blocked" in `observed`, instead of exit 0. Every summary now has a `status`
  (identical, different, setup_failed, timeout, blocked); only exit 0 is evidence.
- `refine_apply.py undo` on a change interrupted between `begin` and `end` no longer restores the
  recorded files over whatever is there now. If any file changed since `begin`, it refuses, changes
  nothing and writes `interrupted.patch` for review; it succeeds only when there is nothing to undo.
  `begin` on a change still being edited is refused too, so a retry can't replace the saved originals.

## 1.9.0 · 2026-12-05
Refine becomes two stages: explain, then apply with proof.
- **Stage 1 explains, no edits.** Each numbered item says what makes the code harder to maintain,
  what would change and why, what must stay identical, how it will be verified, and any
  uncertainty. Bugs are listed apart from behavior-preserving improvements; recommended items carry
  a ★ so "apply all recommended" works; structures that earn their place are listed as kept.
- **Stage 2 applies what you pick** ("apply 2 and 4") without more questions, and finishes a change
  only with evidence: baseline tests (pre-existing failures recorded), characterization pins seen
  failing on a broken variant, the smallest coherent change, old-vs-new comparison on the same
  inputs for substantial changes, a fresh reviewer for risky ones, and one combined validation
  after all edits. Bug fixes are proven by a repro failing before and passing after.
- New `scripts/compare_impl.py`: runs a `cases()` file against a baseline copy and the changed code,
  each in a sandbox, and compares results, exceptions, argument mutation, files written,
  stdout/stderr and logs; flags a large slowdown.
- New `scripts/refine_apply.py`: baseline copy, a begin/end record per change, and exact undo of one
  change (reverse patch when a later change shares the file; refuses on overlap; never git checkout).
- New `rk:change-checker` agent: reads one applied change's patch, callers and evidence, and tries
  to find a behavior difference (`holds`, `breaks` with the input, or `unsure` with the open question).
- Failed checks get one correction attempt, then only that change is undone. A check that cannot
  run is "verification blocked", never "verified". The answer is a Change / Benefit / Verification /
  Result table.
- `--apply` now means "skip the pause and apply every recommended improvement" (bug fixes still need
  to be named). `--run` is no longer needed in refine: picking items approves the tests.

## 1.8.0 · 2026-12-05
Proof by run, after studying how pstack (cursor/plugins) verifies agent work.
- Findings now say how far their proof got: traced in the code, or shown by running a repro.
  Contested Critical and Important findings in pure logic get a small pytest-style repro that runs
  by default (no `--run` needed) through the new `scripts/run_repro.py`: files run in parallel,
  each in a temp working folder, with outside network refused, a 20 s limit and the project's
  `.venv` if present. A failing repro confirms the finding; a passing one dismisses it with the
  output as the disproof. At most 6 per review. `--no-run` turns them off.
- Each run-proven finding carries its repro file (`test_evidence.repro`); `/rk:fix` copies it
  into the project's tests as the failing test to fix against. Shown in the report, the HTML page
  and the PR comment.
- "A test covers this" dismisses a finding only after that test was run and drives the exact
  trigger; otherwise the finding stays "worth a look" with "run <test>" as the check.
- **Safe because**: a clean review names the one fact the change is safe because of and whether
  it was run, traced or unproven (`safe_because` in findings.json; shown in the report, the
  verdict card and the PR summary).
- Refine: up to 5 refactors of pure functions get a sameness check (today's function vs the
  proposed one on edge and generated inputs), run in one call; a difference drops the refactor or
  becomes a "Must fix". With `--apply`, every pinning test must be seen failing on a broken
  variant of the code before a move relies on it.

## 1.7.0 · 2026-11-22
- HTML report redesign: a slim sticky top bar (repo, branch, commit, verdict, theme), a modern sans
  type scale, stat tiles for size, effort, problems and tests, a verdict card with severity filters,
  numbered sections, and each problem as its own card with a severity badge. Tuned light and dark
  themes; works at phone width without sideways scrolling.
- The contents rail is wider; problem and step titles are clamped to two lines with the full title
  on hover, severity dots, and counts next to each section.
- "Python modules touched" is now a three-column map (uses the change, changed, builds on) at full
  size instead of one long row of shrunken boxes. Imports now resolve in nested `src/` layouts
  (`pkg/src/pkg/...` in a monorepo) and by unique dotted suffix, so the arrows appear.
- Architecture diagrams wrap any row wider than four boxes onto a new row.
- `evals/build_walkthrough_large.py` builds a 12-file, 7-finding package to check the page by eye.
  Rendering stays well under a second.

## 1.6.0 · 2026-11-22
- Clearer PR comments from `/rk:pr --post`: verdict heading with severity counts, a one-line-per-issue
  table, and folded sections for out-of-diff issues, minor issues, agreed comments and an AI fix prompt.
- Inline comments lead with a severity icon and title, keep evidence folded, and add a copyable
  "Prompt for AI agents". Minor findings no longer post inline.
- A one-click suggestion is offered only when the comment covers the finding's whole line range,
  so GitHub can't apply it to the wrong lines. Code fences survive backticks in the code.

## 1.5.0 · 2026-11-22
- HTML walkthrough v5: the header links the PR and reviewed commit; one facts line (size, estimated
  review time, how findings were checked) replaces the stat grid; a verdict card under the title
  holds the verdict, why, and every finding with its fix and the copy-all prompt; explain mode has
  no warning banner or repeated summary; before and after are side-by-side cards; one files table
  shows reading order, role and size. `evals/build_walkthrough_demo.py` previews the page.

## 1.4.0 · 2026-11-22
- The HTML walkthrough and `findings.json` are kept in the project at
  `.review-kit/reviews/<pr-or-branch>-<time>/` instead of only in a temp folder. The folder ignores
  itself in git. `html_dir` / `--html-out` still choose another folder; `"html_dir": "temp"` keeps
  the old behavior.

## 1.3.0 · 2026-11-22
- Reports and the HTML footer show which review-kit version produced them.
- README: which command to run when, where results are written, how to update and check your version.
- CI fails a PR that changes the plugin without bumping its version.

## 1.2.0 · 2026-11-16
- Refine: structure map, up to three structural moves, measured before/after, safer `--apply` (#30).
- Also first release to carry #21–#29, which landed without a version bump: walkthrough with
  architecture, sequence and module diagrams; `/rk:explain`; `/rk:fix`; faster deep runs; problems
  at a glance with copyable fix prompts; no findings for code that doesn't exist yet.

## 1.1.0 · 2026-11-12
- `/rk:refine`: simplify, reuse and refactor mode with `--apply` (#20).

## 1.0.0 · 2026-11-12
- Fast core: one context call, a verifier that never drops a candidate without a disproof, Python lens (#19).

## 0.3.0 · 2026-10-24
- First release: purpose-aware, verified code review plugin.
