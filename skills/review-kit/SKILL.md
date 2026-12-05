---
name: review-kit
description: >-
  Fast, purpose-aware code review with modes review (auto depth), quick, deep (parallel adversarial
  lenses), pr, spec, arch, refine (stage 1 explains numbered moves and refactors with no edits; stage 2 applies the chosen ones and verifies each), explain
  (HTML walkthrough with architecture and sequence diagrams), test and full. Use when the user invokes $review-kit, runs any /rk:
  command, or asks for a review-kit review of a diff, branch, commit range, path or GitHub pull
  request. Checks the change against its stated purpose, verifies every finding against the code,
  and never drops a candidate without a concrete disproof. Strong on Python.
---

# review-kit

A review is worth reading only if every line in it is worth the author's time, and it is worth
running only if it is fast. This skill gathers all context in **one** command, hunts with focused
lenses (one inline pass, or parallel subagents in deep mode), then tries to disprove each
candidate. A candidate is dropped only when the code disproves it. Otherwise it is reported, as a
confirmed finding or as "worth a look".

In Codex, read `references/codex.md` first. Invoke as `$review-kit <mode> [target] [flags]`.

## Arguments

| Part | Values | Default |
|---|---|---|
| mode | `review` `quick` `deep` `pr` `spec` `arch` `refine` `explain` `test` `fix` `full` (`standards` = `refine`) | `review` |
| target | empty (current branch + uncommitted), `A..B` / `A...B`, a sha, PR number / `#123` / PR URL, a path | current branch |
| `--base <ref>` | base for a branch review | upstream, else `origin/HEAD`, `main`, `master` |
| `--focus "<text>"` | area to weight heavily | none |
| `--html` / `--no-html` | write or skip the HTML walkthrough | on in deep, full, pr, arch, explain |
| `--open` | open the HTML page in the browser when it is written | off (`"open": true` in config) |
| `--html-out <dir>` | put the HTML page in this folder instead | `<repo>/.review-kit/reviews/<run>/` (`"html_dir"` in config; `"temp"` = scratch only) |
| `--second-model` | add an independent review by a different model | off |
| `--post` | post the review to the PR (pr mode) | off |
| `--run` | pre-approve running the project's tests (suites, tests that need services) | off |
| `--no-run` | do not run repro tests either (they run by default: small, sandboxed, under `PKG`) | off |
| `--all` | also show minor findings | off |
| `--quick` | in pr mode, quick depth instead of deep | off |
| `--apply` | in refine mode, go straight to stage 2 with every recommended improvement (bug fixes still need the user to name them) | off: stage 1 only, then the user picks |
| `--for "<next change>"` | in refine mode, rank everything by how much it eases that change | rank by where change keeps landing |
| `--comments` / `--tests` | in refine mode, also clean up comments that repeat the code / tests that cannot fail | off |

`review` mode uses the `suggested depth` that the context command prints (quick for small or
low-risk changes, deep for large or risky ones). A bare PR number or URL means `pr` mode.

**Never block on a question.** Do not ask which mode to run or what the change is for; infer the
purpose from docs, PR, commits and code, and state your reading in one line of the report. Ask
only before an outward action (posting to GitHub, running a server) or in `spec` mode when no
purpose source exists at all. Headless runs never ask: they take the default and say so.

## 1. Context: one command

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/collect.py" --mode <mode> [--target "<target>"] [--base <ref>] [--whole]
```

In refine and explain modes with a file or folder target, pass `--whole`: it reviews the whole current files,
not only their pending changes, and adds ruff's simplification rules to the hints. In refine mode
the output also carries a **structure map** (scoreboard, special cases, wrappers, copies, imports,
git churn and files that change together), and `$PKG/refine-before.json` for the after-apply comparison.

It prints everything the review needs and writes nothing inside the repository: size and risk
signals, suggested depth, files, commits, PR description, purpose documents, project rule files,
learnings from earlier reviews, **static hints** (ruff bug rules on added Python lines), **call
sites** of changed Python symbols, and the numbered diff itself when it is under ~1500 lines. The
last line is `PKG=<dir>`, a scratch folder in the system temp directory holding `diff-numbered.txt`,
`summary.md` and `meta.json` for subagents and the renderer.

- Nonzero exit: stop and report `execution_status: failed`. Never treat a failure as an empty diff.
- `EMPTY:` line: report "nothing to review", say what was compared, verdict inconclusive, stop.
- Cite line numbers from the left column of the numbered diff (new-file line numbers).
- Read source from the printed `Read source from:` path. For a PR or commit that is not the
  current checkout, that is a pinned copy inside PKG; never write into it.
- Over ~1000 changed lines: say so and review the riskiest areas first; list what you skipped.

**Purpose (the contract).** In the same turn, read in parallel: the relevant purpose documents,
the project rule files, and the learnings. Form the contract in your head: intent (one line), must
and must-not requirements numbered M1.. / N1.., each with its source. A behavior the sources are
silent on is judged by what a reasonable user expects; silence is not permission. Write it down
only when you dispatch subagents (it goes in their prompt) or the mode is `spec`.

## 2. Hunt

| Mode | How | Lenses (`references/lenses.md`) |
|---|---|---|
| quick | inline, one pass | adversarial (lead), correctness, contract, security-light, project rules |
| deep | 4 parallel subagents | `correctness`, `adversarial`, `contract`, `history` |
| pr | deep (quick with `--quick`) + comment triage | as deep, plus `references/pr.md` |
| spec | 2 parallel subagents | `contract` (all requirements), `correctness` (requirement areas only) |
| arch | 2 parallel subagents | `architecture`, `adversarial` (approach focus) |
| refine | inline up to ~1500 lines; else parallel `refine` subagents, one per module group | `references/refine.md` |
| explain | inline: read the code and its callers, no bug hunt | `references/html-explainer.md` (explain mode) |
| test | `references/testing.md` | `contract` (tests part), then run tests |
| full | 6 parallel subagents | deep's four + `architecture` + `refine`, then offer test |

**Quick (inline).** You already hold the diff. If a changed function's body or callers matter and
are not in the diff, read them (parallel Read calls, one focused check per named risk). Take the
adversarial stance first: try to break the change (failure paths, retries, concurrency, trust
boundaries, empty and boundary inputs, money and data integrity). Then check each contract item,
then the remaining quick lenses. Every static hint is a lead: decide in one line whether it is a
real defect here.

**Deep (parallel).** In ONE message launch every lens for the mode as `rk:lens-reviewer` subagents
(foreground, so they run concurrently). Each prompt holds only: lens name, `PKG`, path of
`references/lenses.md`, the contract text, `--focus` if any, and the source root. Never pass your
own opinion of the code. Each lens returns its candidates as JSON in its final message; nothing is
written to disk. With `--second-model`, start it in the same message (`references/second-model.md`).
In quick mode with the walkthrough on, launch the same writer with `run_in_background: true`
right after the context step, review inline while it writes, and render when both are done.
When the HTML walkthrough is on, also launch one `rk:walkthrough-writer` in that same message with
`PKG`, `EXPLAINER_FILE` (path of `references/html-explainer.md`), the contract text
and the source root: it writes `$PKG/explainer.json` while the lenses hunt.
If you cannot spawn subagents, run the lenses yourself in sequence and say "lenses ran inline".

**Refine.** Read `references/refine.md` and follow it. **Stage 1 (explain, no edits):** start from
the structure map the context command printed, run its three structure tests, group the problems
into at most three moves, then the line-level refactors; bugs come first and are kept apart from
behavior-preserving improvements. Each numbered item says what makes the code harder to maintain,
what would change and why, what must stay identical, how it will be verified, and any uncertainty;
structures that earn their place are listed as kept. Then stop. **Stage 2** starts when the user
picks ("apply 2 and 4", "apply all recommended") or with `--apply`: that choice authorizes the edits
and every check, with no more questions. Each change is finished only with evidence (baseline,
pins seen failing, smallest change, before/after comparison via `scripts/compare_impl.py`, an
`rk:change-checker` subagent for risky changes, combined validation), undone exactly with
`scripts/refine_apply.py` when it fails, and "verification blocked" when a check cannot run. The
answer is the Change / Benefit / Verification / Result table. It is the one mode (with fix) allowed
to edit files.

## 3. Verify (no disproof, no drop)

Follow `references/verification.md`. Merge duplicate candidates (same location and root cause).

- quick, or 5 or fewer candidates: verify inline. Re-read each cited range in the source (one
  parallel batch of Read calls), try to disprove it, label it `confirmed`, `plausible` or `refuted`.
  Then write the repro tests that "Proof by run" in verification.md calls for and run them all
  in ONE `run_repro.py` call (a second of runtime each); relabel from the output.
- More than 5 candidates in deep/pr/full: number them `F1`, `F2`, … (the `id` field), split them
  by file into at most 3 groups and launch one `rk:finding-verifier` per group in ONE message,
  passing the candidate JSON inline, `RUN_ALLOWED` (`no` only with `--no-run`), `RUN_TESTS`
  (`yes` with `--run`) and `RUN_SCRIPT` (the path of `scripts/run_repro.py`). With the HTML walkthrough on, also pass `HTML=yes`, the group
  number `K` and `EXPLAINER_FILE`: each verifier writes the problem write-ups for what it confirms,
  so no extra pass is needed. Keep the verifiers' ids in `findings.json`; the renderer renumbers.

Static hints you confirmed are candidates like any other.

**Safe because.** Before the report, name the one fact the change is safe because of and how far
you proved it (verification.md, "Safe because"). When it is pure logic, add its repro to the same
`run_repro.py` call.

## 4. Report

Read `references/output-format.md` and write the report exactly in that format:

- **Findings**: `confirmed`, ordered Critical, Important, then Minor (Minor shown only in arch
  mode or with `--all`; otherwise a one-line count). Every Critical and Important finding is shown in full, never cut
  by a cap; past 7 in quick or 12 otherwise, write the extra ones in 2–3 lines each. One
  structural problem outranks ten nits.
- **Worth a look**: `plausible` candidates, one or two lines each with what to check. Show the 4
  that matter most (money, data, security first); give the rest as a one-line count, or in full
  with `--all`. Hardening ideas with no trigger (fsync, BOM, "add a test") are not candidates.
- **Dismissed**: every `refuted` candidate in one line with the disproof (file:line), so the
  reader can overrule it.
- Zero findings is a valid result: say what was checked. Never pad.

**JSON and HTML only when needed.** When the HTML walkthrough is on, or with `--post`, write
`$PKG/findings.json` (schema in `references/verification.md`) and run
`python3 "${CLAUDE_SKILL_DIR}/scripts/review_data.py" "$PKG"`; fix the file if it fails, never by
changing the verdict. For HTML, follow `references/html-explainer.md` ("Parallel writers" when
the walkthrough writer and verifiers wrote parts): add `finding_ids` to `explainer.json`, write
any missing problem entries yourself, then render and give the printed path.
With `--post`, follow `references/pr.md`. Finally, for a pinned PR or commit review, run
`python3 "${CLAUDE_SKILL_DIR}/scripts/collect.py" --done "$PKG"`.

After the report, stop. Fix nothing unless asked.

**Fix mode** (`/rk:fix 1 3`, or "fix 1 and 3" after any report). Numbers are the report's finding
numbers; none given means every Critical and Important finding. If no review is in this
conversation, run a quick review first, show its report, then fix. For each finding, in severity
order:
1. If the finding has a repro (`test_evidence.repro`, or the report's **Test:** line), copy it
   into the project's tests where similar tests live and run it to see it fail. Otherwise, if the
   project has tests, write the finding's failing test first and run it to see it fail (skip this
   when the fix is trivial or the code has no test setup; say so).
2. Make the smallest change that removes the root cause. No drive-by refactors.
3. Run that test plus the closest existing test file. If something else breaks and you can't fix
   it in one more try, revert this finding's edits and report it as not applied.
End with a table: finding, files changed, test command and result. Never commit, push or touch
"Worth a look" items unless asked; for those, say what fact you would need.

## Rules for every mode

- **Evidence before claims.** No finding without a file and line range you read. No "tests pass"
  without output from a run in this session. A run beats a reading: when a repro can settle a
  finding cheaply, run it (verification.md, "Proof by run").
- **Changed code, real impact.** Problems on untouched lines are out of scope unless the change
  makes them reachable or worse. A change that breaks an untouched caller is in scope.
- **Descriptions are claims.** The PR body, commit messages and comments are verified, not trusted.
- **No formatter or style feedback.** Type errors are in scope unless the repo's CI runs a type
  checker on these files (check its config).
- **Severity is impact; confidence is certainty.** A rare trigger lowers neither below what the
  code supports; see verification.md.
- **Say what you did not check**: lenses not run, tests not run, requirements you couldn't verify.
- **Read-only** (except refine's stage 2 and fix mode; picking items there also approves running the tests they need). Never edit files, move HEAD
  or change the index. Repro tests and test output go under `PKG` only. Repros run by default
  through `run_repro.py` (sandboxed: temp working folder, outside network refused, 20 s limit);
  `--no-run` turns them off. The project's own tests run only with `--run` or after the user
  approves, except one named unit test used as a disproof.
- **Learnings.** When the user rejects a finding with a reason or says "remember …", append one
  line to `<repo>/.review-kit/learnings.md` (create it, and add `/.review-kit/` to
  `.git/info/exclude` so it stays out of `git status`). Every review reads it.
