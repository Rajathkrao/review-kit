# Verification: no disproof, no drop

Two failure modes ruin a review. False alarms teach the reader to skim. **Dismissed real bugs
are worse**: the reader trusts the review and ships the bug. So verification is not "keep what
scores high". It sorts each candidate by what the code shows:

| Label | Means | Goes to |
|---|---|---|
| `confirmed` | You traced the trigger to the wrong result in the code (or a repro showed it). | Findings |
| `plausible` | Reachable and not disproven, but one fact you can't see decides it (a caller outside the repo, runtime config, a DB constraint, the deploy topology). | Worth a look |
| `refuted` | You can point at the code, test, doc or contract item that disproves it. | Dismissed (one line, with the disproof) |

**The burden of proof is on dismissal.** "I couldn't confirm it" is `plausible`, never `refuted`.
"It is rare" is never a disproof. "Nothing calls it yet" is not a disproof for a public or new
function: it will be called, and the code is what ships.

## For each candidate

1. **Re-read the code** at the cited lines and enough around them to follow the claimed path:
   the function, its callers when the claim depends on input, the guard the claim says is missing.
   Fix line numbers that are off.
2. **Write the minimal trigger**: the smallest concrete input or sequence that causes it here,
   with real values ("`split_installments(1000, 3)` returns `[333, 333, 333]`, sum 999"; "two
   deliveries of event e1 both pass the existence check during `await ack()`"). If you cannot
   write one, the candidate is `refuted` (say why) or a style opinion (drop it as out of scope).
3. **Try to disprove it**, and name what you checked: an upstream guard or validation, the caller
   that already handles it, a type or schema constraint, a unique index, a lock, a test you ran
   that exercises exactly this trigger (see "A test is a disproof only when it ran"), the contract
   or a comment declaring it intended, unchanged pre-existing code.
4. **Prove contested ones by running them** (see "Proof by run" below). For a Critical or
   Important candidate in pure logic that reading alone does not settle, a 5–15 line repro test
   is the best evidence and it runs by default. A failing repro makes it `confirmed` with
   `evidence_status: test-reproduced`; a passing one that exercises the exact trigger makes it
   `refuted`, with the output as the disproof.
5. **Label, then set severity by impact** (below). Likelihood belongs in the text, not in the label.

## Proof by run

A write-up that sounds right reads the same whether or not it is true. So every finding says how
far its proof got, and the cheap step from "I traced it" to "I ran it" is taken by default.

| Level | Proof | `evidence_status` |
|---|---|---|
| 1 | Said so: no line cited | never reported |
| 2 | Pointed at the line | never `confirmed` on its own |
| 3 | Traced: the trigger walked step by step to the wrong result in the code | `source-verified` |
| 4 | Ran: a repro calling the real code fails the way the finding says | `test-reproduced` |

**When to run.** Unless `--no-run` was given, write and run a repro for each Critical or
Important candidate that is (a) pure logic: arithmetic, parsing, dates, string handling, state in
one class, a function you can call with literal inputs, and (b) contested: you could not settle it
by reading, or you are about to label it `plausible` or `refuted`. Also run one for any confirmed
Critical in such code, so the report carries the output. At most 6 repros per review. Skip code
that needs a database, network, queue, real files outside a temp folder, a running server or
secrets: those stay at level 3, and the report says "not run: needs <thing>".

**How.** One file per finding, `$PKG/repro/test_<id>_<slug>.py`, written as a pytest test with
plain `assert`s that state the **correct** behavior with the trigger's real values, so it fails
today and passes after the fix:

```python
from shop.money import split            # import the project the way its tests do

def test_split_keeps_total():
    parts = split(1000, 3)
    assert sum(parts) == 1000, f"split(1000, 3) -> {parts}, sum {sum(parts)}"
```

Run every repro at once, in one Bash call:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/run_repro.py" --source <source root> "$PKG"/repro/test_*.py
```

It needs no pytest, uses the project's `.venv` when there is one, refuses outside network, and
stops each file after 20 s. Read the result per file:

- **exit 1, `failed`** (or `error` with the exception the finding predicts): the bug is shown.
  `confirmed`, `test-reproduced`; `test_evidence` gets the printed command, `exit_code: 1`, the
  `observed` line, `setup_succeeded: true`, `target_exercised: true`, and `repro` (the file path).
- **exit 0, `passed`**: the trigger behaves. If the test called the cited code with the exact
  trigger, `refuted`, and the disproof is the command and its output. If you are not sure it
  reached the cited lines, keep the earlier label and say what the run showed.
- **exit 2 (setup failed), exit 3 (timeout), `error` with an unrelated exception, or "network
  blocked"**: the run proves nothing. Fix the repro once if the fix is obvious (a wrong import
  path); otherwise keep the label from reading and say "repro inconclusive: <why>".

Never weaken a repro until it passes, and never edit the project to make one import. Repros live
only in `PKG`; the report gives each run-proven finding's file so `/rk:fix` (or the author) can
copy it into the project's tests.

**Generated inputs.** When the claim is "for some input" rather than one known trigger (rounding,
parsing, ordering), the repro may loop over a few hundred generated inputs (`random.Random(0)`, or
`hypothesis` if the project already depends on it) and assert the property; print the first
input that breaks it.

### A test is a disproof only when it ran

"A test covers this" refutes a candidate only after you ran that one test (its pytest node id,
with a timeout) and it passed, **and** you read it and it drives the exact trigger, not a nearby
case. Running one named unit test is allowed by default; a test that needs a database, services
or the whole suite needs `--run`. Not run, or a nearby case only: the test is not a disproof, so
the candidate is `plausible` with "run `<test id>`" as its check.

### Safe because

A review that finds nothing still makes a claim: that the change is safe. Most changes that look
risky are safe because of one fact ("the new cache key includes the tenant id, so entries never
cross tenants"; "`retry()` only re-sends when the first call raised before the write"). For every
completed review of a nonempty change, name that one fact, the level its proof reached, and the
evidence, in `safe_because`. Prove it by running when it is pure logic and cheap; otherwise trace
it and cite the line. If you cannot name one, say so: that itself is worth knowing. With
Critical or Important findings, the fact is about the rest of the change and may be omitted.

## Never a reason to refute

- The trigger is uncommon (month-end, two requests in the same millisecond, a retry after a
  timeout, an empty list, a second worker, a name with an apostrophe). Ordinary production
  events are reachable. Put the trigger in `evidence` and let severity carry likelihood.
- The author's description says it is fine, or the code "looks intentional" without a comment,
  doc or test saying so.
- The input "probably" comes from a trusted source. Trace it, or label `plausible` and say
  which source to check.
- A linter or type checker "would catch it". Only if the repo's CI actually runs that tool on
  this file. Static hints printed by the context command are exactly such catches that CI missed.

Lost or duplicated money, lost or corrupted data, broken auth or tenant isolation, a crash on a
main path, and silent failures are never dropped for being rare.

## Always out of scope (drop silently, not even "Dismissed")

- Formatting, naming taste, and anything the repo's formatter or linter config enforces.
- Pre-existing problems on lines this change didn't touch and doesn't make reachable or worse.
- Pedantic nitpicks a senior engineer wouldn't raise; "consider" suggestions without a defect.
- Missing docs or coverage, unless the contract, project rules or mode asks for them.
- Rules explicitly silenced in the code (a lint-ignore with a reason).
- A `shortcut:` comment that names its limit, unless the expected load already crosses it.
- Harm that needs code which doesn't exist yet ("once multi-currency lands, this total is wrong").
  The trigger must work against the repository as it is. A docstring or comment that overclaims
  is at most Minor.
- Framework defaults the change merely inherits (Django admin's delete action and per-field
  editability, default permissions, a library's default timeout already used elsewhere) unless the
  contract or project rules forbid them, or the change makes them newly reachable by untrusted
  users. Report those at most as Minor.

## Severity (impact, not effort)

- **Critical** (blocks merge): security hole, data loss or corruption, lost or duplicated money,
  broken main path, tenant-isolation break.
- **Important** (fix before merge): wrong behavior on a real path, a missed contract requirement,
  swallowed errors, a crash on a reachable input, a caller broken by the change, weakened tests.
- **Minor**: polish, simplification, a narrow edge with small impact. Also log wording and
  observability-only changes, unless something in the repo (a test, parser, alert rule or the
  contract) depends on the old text.

A requirement you inferred yourself (not written in a doc, PR, issue, comment or rule file) never
raises severity on its own: judge the finding by its real impact. A candidate you would score below
70 confidence is `plausible`, whatever its severity.

A finding whose harm depends on something you cannot see (deployment config, a formatter, a
caller outside the repo) is `plausible` with that fact as its `check`, not `confirmed`. A
validation gap in an untouched model is in scope only when the change adds the first path that
writes the bad value *and* nothing else (form, serializer, DB constraint) stops it; otherwise
it is pre-existing.

A stated rationale in the PR ("kept simple") does not lower severity. Judge the code.

## Confidence

0–100, your certainty that the defect is real and reachable, not how often it happens:
`confirmed` is usually 80–100, `plausible` 40–79. Report it; it no longer decides what is hidden.

## `$PKG/findings.json` (only when HTML or posting needs it)

```json
{
  "execution_status": "completed",
  "verdict": "dont-ship | ship-after-fixes | ship",
  "summary": "Terse ship/no-ship reasoning, not a recap.",
  "findings": [
    {
      "id": "F1", "severity": "critical", "title": "...",
      "file": "...", "line_start": 0, "line_end": 0,
      "body": "What goes wrong and why.",
      "evidence": "What you re-read or ran, and the minimal trigger.",
      "recommendation": "Concrete fix.",
      "confidence": 90, "lenses": ["adversarial"],
      "found_by": "claude | codex | claude-<model> | ruff",
      "verified_by": "read | test",
      "evidence_status": "source-verified | test-reproduced",
      "contract_ref": "M2",
      "suggestion": "optional exact replacement for line_start..line_end",
      "test_evidence": {"command": "python3 repro/test_F1_split.py", "exit_code": 1,
        "observed": "split(1000, 3) -> [333, 333, 333], sum 999", "setup_succeeded": true,
        "target_exercised": true, "repro": "<PKG>/repro/test_F1_split.py"}
    }
  ],
  "safe_because": {"fact": "the one fact the change is safe because of", "proof": "ran | traced | unproven",
                   "evidence": "the command and output, or file:line"},
  "plausible": [{"title": "...", "file": "...", "line_start": 0, "check": "what fact decides it", "confidence": 60}],
  "dropped": [{"title": "...", "reason": "the disproof, with file:line"}],
  "spec_status": [{"id": "M1", "status": "met | missing | misunderstood | cannot_verify", "evidence": "file:line"}],
  "not_checked": []
}
```

Verdict: `dont-ship` if any Critical finding; `ship-after-fixes` if any Important; else `ship`.
`execution_status` is `completed` only if the selected stages ran; `partial` when context, a lens,
a requested test run or the second model was unavailable; `failed` for a failed review;
`nothing-to-review` for an empty diff. Every non-completed status uses `verdict: inconclusive`.
`test-reproduced` needs `test_evidence` with `command`, numeric `exit_code`, `observed`,
`setup_succeeded: true` and `target_exercised: true` (plus `repro`, the file, when it is a repro).
`safe_because` is optional; when present, `fact` is nonempty and `proof` is `ran`, `traced` or
`unproven`.
