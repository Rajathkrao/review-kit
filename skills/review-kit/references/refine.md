# Refine: make the code smaller, clearer and easier to change

`/rk:refine <file | folder | target> [--apply] [--no-run] [--for "<next change>"] [--comments] [--tests]`
works in two stages, and only the second one edits anything.

1. **Explain.** Read the code, its callers, its tests and the project's conventions, then give a
   short numbered list of what is worth changing: what makes the code harder to maintain today,
   what would change and why that helps, what behavior must stay identical, how the change will be
   verified, and any uncertainty. Bugs are kept apart from behavior-preserving improvements, and
   structures that earn their place are named as kept. **No edits.**
2. **Apply and verify.** The user picks: "apply 2 and 4" or "apply all recommended". That
   authorizes the edits and every check needed to finish them, with no further questions. Each
   chosen change is finished only when its evidence is in: baseline, pins, smallest change,
   equivalence checks, an independent reviewer where the change is risky, then one combined
   validation. The answer is a four-column table: Change, Benefit, Verification, Result.

The suggestions come at two levels:

- **Moves**: at most three structural changes, each one removing several problems at once
  (a missing concept, a module in the wrong place, a tie that should not exist).
- **Refactors**: line-level changes (delete, reuse, merge, flatten), each with the lines it saves.

The stance is the lazy senior developer who will maintain this: the best code is the code never
written, every extra line must be read, tested and fixed later, and a change should land in one
place. Nothing is asked up front; options are flags.

Order of importance: **correct, safe, holds under load, tested, then lean.** A bug you notice while
simplifying is reported first, as a bug. Lean never beats correct.

**The acceptance rule** for every applied change: a useful improvement, a preserved contract, and
convincing evidence. Passing tests alone do not establish all three. Neither does removing lines.

## 1. Scope and map

- A file or folder: review its current contents as a whole (the context command reviews a path
  with no pending changes as whole files). A branch, range or PR: review the changed code, plus
  the unchanged code it duplicates or should reuse.
- The context command prints a **structure map** measured from the code and git history: a
  scoreboard (code lines, longest function, nesting, special cases), the special cases
  themselves, pass-through wrappers, copied function bodies, repeated literals, names nothing
  else mentions, who imports whom, which files keep changing, and which files change together
  without importing each other. Start from it instead of crawling. Every line in it is a lead:
  open the code before you believe it. Over ~1500 code lines it also prints a skeleton
  (signatures only); read bodies only where a lead or a caller points.
- Then, in one batch of reads: who calls the code (the call sites the context command lists, or
  `git grep -n -w <name>`), the helpers the codebase already has near it (`git grep` for similar
  names, the package's `utils`/`common`/`core` modules), the installed dependencies
  (`pyproject.toml`, `requirements*.txt`, `package.json`), and the tests that pin its behavior.
- State the expected load (a script run by one person, or a service under concurrency) and judge
  scale against it.
- Use the project's own words. Name things the way its docs, glossary, ADRs and existing code
  name them; never invent a `Manager`, `Handler` or `Processor` the domain doesn't have.
- **`--for "<next change>"`** (or the user says what they are about to build): the question
  becomes "what would make that change land in one place?". Rank everything by how much it helps
  that change, and leave out cleanups that don't touch its path. Without it, rank by where change
  keeps landing (the map's git history): a mess nobody edits costs nothing.

## 2. First, what must be fixed

These go under "Bugs", before any move or refactor. Bugs change behavior on purpose, so they are
never described as refactors:
- **Bug**: a wrong result, a crash, a missed edge case (empty input, zero, negative, the last item,
  rounding, time zones), a caller broken by the code's contract. An empty input that silently
  produces a malformed result (a CSV with no header, an empty page with no error) counts.
- **Risk**: injection, missing checks on user input, secrets, errors swallowed, writes in the
  wrong order or without a transaction.
- **Scale**: fine for one user, wrong for the expected load: loading every row into memory to
  count or sum it (push it into the query), a query per item, O(n²) on big input, work every
  process repeats, lists that only grow.
- **Missing test**: risky logic (money, parsing, auth, data writes, a branch a refactor below
  touches) with no test that would fail if it broke. One good test, not coverage.
  It changes no behavior, so it goes under "Improvements" as its own item, ahead of the refactors
  that need it.

## 3. Structure: three tests, then group by cause

Run these on the map's leads and on what you read. Each lead that survives is a **problem**; do
not write a refactor for it yet.

**A. Change-together test.** For each piece, ask: when this changes, what else has to change?
- *Apart, but they change together*: the same rule or value in two places, a module that reads a
  global, file or env var another one writes, an order of calls nothing enforces, one feature
  smeared over several layers so a small change opens five files, two files the git history shows
  changing together with no import between them. Fix: put them in one place, or make the link
  visible (one shared definition, a type, a function that owns the order).
- *Together, but they change for different reasons*: a caller reaching into another module's
  internals, a general function that takes a parameter only one caller understands, a shared
  helper with a branch per feature, code many files depend on importing code that changes often
  (the map marks these `STABLE ON VOLATILE`), an import cycle. Fix: cut the tie, turn the
  dependency around, or move the feature's part back to the feature.

**B. Delete-it test.** For each wrapper, class, layer and module, imagine it gone.
- Nothing is lost, the callers just call what it called: it is surplus. Delete it.
- Its job reappears, copied, in every caller: it earns its place. Keep it, and say so under
  "Considered and kept".
- Callers must still know almost everything it knows (they pass its internals in, call it in a
  set order, unpack what it returns): it is shallow. Either fold it into its one caller, or make
  it deep: move the steps every caller repeats behind one small call. A pure function pulled out
  only so it could be tested, while the bugs live in how callers combine it, is this case.

**C. Special-case test.** The map lists them: a branch for one value, a parameter for one caller,
a swallowed exception, a sleep or retry, a skipped test, a silenced check, a workaround note. Each
is one of three things, and you decide which by reading it:
- a real requirement nobody wrote down: keep it, and give it a name (a constant, a table row, a
  function) so it stops looking like an accident;
- a symptom of a missing concept: three branches on `kind == ...` in three functions are one
  missing type or one table. This is where moves come from;
- a leftover: the caller, flag or bug it served is gone. Delete it, after the grep in "Delete"
  below.
The number of special cases is the best single measure of how tangled the code is. Report it
before and after.

**Group by cause.** Now look at the problem list as a whole and ask: if this code had been written
knowing today's requirements, what would be different? Look for the one change that makes several
problems disappear, even when it resembles none of them: a table instead of scattered branches, a
small type instead of a dict threaded through four functions, one owner for a rule that lives in
three places, an interface where callers ask which provider they have. That change is a **move**.
- A move must remove at least two listed problems or it is an ordinary refactor.
- At most three moves, the strongest first. One move well argued beats five sketched.
- Give each a strength. **Strong**: the tests above pass clearly and the cost is paid today
  (churn, a bug, duplicated edits). **Worth exploring**: sound, but the payoff depends on where
  the code is heading; say what would settle it. Anything weaker is not reported; count it in
  one line.
- Problems no move covers fall through to the refactor list below.
- Small, tidy code has no moves. Say "no structural move needed" and go on; never invent one.

## 4. Then, what to make leaner

Line-level refactors, ranked by what they save. Skip any that a move already covers.

1. **Delete**: dead code (unreachable branches, unused functions, options, flags, config keys,
   parameters nobody passes, commented-out code, back-compat shims nothing calls). Before calling
   anything unused, grep the whole tree, including tests, fixtures, config, string and dynamic
   references (`getattr`, registries, entry points, `__all__`, templates). One reference found:
   not dead.
2. **Reuse**: the codebase already has this (name the path and line). A near-copy of an existing
   helper, a re-implemented validation, a second HTTP client wrapper, a hand-rolled retry next to
   the project's retry decorator.
3. **Standard library or platform**: the stdlib or an installed dependency already does it.
   Python: `pathlib`, `dataclasses`, `enum`, `functools` (`cache`, `partial`, `reduce`),
   `itertools` (`groupby`, `chain`, `batched`, `pairwise`), `collections` (`Counter`, `defaultdict`,
   `deque`), `contextlib` (`suppress`, `ExitStack`), `any`/`all`/`sum` with generators,
   `str.removeprefix`, `dict | dict`, `zoneinfo`, `statistics`, `shutil`, `tempfile`, `secrets`.
   A new dependency for a few lines is a finding; so is a dependency the stdlib now covers.
4. **YAGNI**: an abstraction with one implementation, a factory with one product, a base class
   with one subclass, a strategy with one strategy, a wrapper that only passes calls through,
   config nobody sets, a plugin system with one plugin, generality "for later".
5. **Merge**: near-copies that must change together (same shape, different constants): one
   function with a parameter, a table of data, or a loop.
6. **Simplify flow**: nesting 3+ deep (guard clauses and early returns), `if/elif` chains on one
   value (a dict or `match`), flag parameters that switch behavior (two functions), manual index
   loops (`enumerate`, `zip`, comprehension), accumulate-then-return loops (`sum`, `any`, a
   comprehension), try/except used for control flow, temporary variables used once, double
   negatives, repeated lookups.
7. **Structure for reuse**: one function doing several unrelated jobs (split by job, never by line
   count, never into helpers that exist only to shorten a function); business logic mixed with
   I/O (separate the pure part so it can be tested and reused); feature logic inside a shared
   module (move it to its owner); a dict passed through layers where a small `dataclass` or
   `TypedDict` would name the fields. Extract a reusable component only when two real callers
   exist now, in this code or in the change.
8. **Types and names that lie**: a `get_` that mutates, a return type that is sometimes `None`,
   a name that no longer matches what the code does after the change.

## 5. Check before you propose

- **Name the contract.** For each suggestion, write what must stay identical: return values and
  their types, raised exceptions (type and when), side effects and their order (writes, logs,
  calls to outside systems), mutation of arguments, edge cases (empty, None, zero, duplicates, the
  last item), public names, performance class. If anything changes, it is not a
  behavior-preserving improvement: make it a bug fix (it corrects wrong behavior) or drop it.
- **Plan the proof.** For each suggestion, name the checks that will finish it in stage 2: the
  existing tests that reach the changed lines (name them), a pin to add where nothing covers the
  behavior, a before/after comparison for substantial changes, and whether an independent review
  is needed (see stage 2, step 5). If you cannot name a check that would fail when the change is
  wrong, say so under "Uncertainty"; such a change is not recommended.
- **Pre-check where it is cheap.** "Same behavior because" is a claim, and a claim that sounds
  right reads the same whether or not it is true. Unless `--no-run` was given, for up to 5
  refactors or move steps that rewrite a pure function's body (merge, simplify flow, stdlib swap,
  reuse of an existing helper), write a **sameness check**: `$PKG/repro/test_same_<n>.py` that
  imports today's function, defines the proposed version inline, and asserts both give the same
  result or raise the same exception type, on the edge inputs you named plus a few hundred
  generated ones (`random.Random(0)`). Pick the riskiest first. Run them all in ONE call:
  `python3 "${CLAUDE_SKILL_DIR}/scripts/run_repro.py" --source <source root> "$PKG"/repro/test_same_*.py`.
  A difference means it is not behavior-preserving: drop it, or, when the difference shows today's
  code is wrong, report it as a bug. A setup failure or timeout proves nothing; say "not run".
- **Bugs get a proof of the wrong behavior.** A bug in pure logic gets a repro test that fails today
  (verification.md, "Proof by run"), run in the same call. Stage 2 reuses it.
- **Every caller still works.** Read the call sites of anything whose signature or behavior you
  touch.
- **Shorter means easier to read.** A one-liner that needs decoding is not shorter. Clever
  comprehensions nested two deep, chained ternaries and dense lambdas are rejected.
- **Keep the codebase's shape**: its layers, conventions and error handling. Code you move or
  merge keeps its validation and error handling.
- **Never cut**: validation at trust boundaries, error handling that prevents data loss,
  security checks, accessibility, anything a test or the contract requires.
- A `shortcut:` comment naming its limit is a decision, not a finding, unless the load crosses it.
- No taste, no "consider", no rename-only suggestions, nothing a formatter does.
- **A move is a sequence of safe steps**, each leaving the tests green: add the new shape beside
  the old, switch callers over, delete the old. If you cannot break it into such steps, it is a
  rewrite; say so and do not recommend it.
- **Obey earlier decisions.** A structure listed in the learnings file as kept on purpose is not
  proposed again unless the reason given there no longer holds.
- **Recommend** a suggestion (★) only when it is Strong, its contract is clear, and its planned
  checks would catch a mistake. Bug fixes with a clear repro are recommended. Everything else is
  listed without the star, with what would settle it.

## 6. Stage 1 output: explain, no edits

```markdown
## Refine · <target>

**What this code does:** <two or three plain sentences> · assumed load: <one line>
**Verdict:** <"Lean already" | "2 recommended: fix 1, then 3; 2 and 4 are optional">
**Scoreboard:** <N> code lines · <S> special cases · longest function <L> lines
**If all recommended are applied:** about −<N> lines · special cases <S> → <S2> · −<M> dependencies

### Bugs (these change behavior on purpose)
**1. ★ Important: split() loses cents on uneven totals** `money.py:12-18`
- **Wrong today:** `split(1000, 3)` returns `[333, 333, 333]`; one cent disappears.
- **Change:** give the remainder to the first parts.
- **After the fix:** parts always sum to the total; even splits are unchanged.
- **Verify by:** `repro/test_F1_split.py` fails today (ran: sum 999), must pass after; existing
  `tests/test_money.py` stays green.
- **Uncertainty:** callers that expect equal parts (`payouts.py:40` sums them; fine).

### Improvements (behavior stays identical)
**2. ★ One fee table instead of per-plan branches** · move · Strong · −31 lines · special cases −5
- **Harder today because:** a new plan means editing `fees.py:14`, `invoice.py:40` and
  `report.py:22`, and the rate `0.015` is copied twice (`fees.py:9`, `report.py:7`).
- **Change:** one `FEES` table in `fees.py` read by `charge()`, `invoice()` and `report()`; a new
  plan becomes one row.
- **Must stay identical:** every plan's amount to the cent, `ValueError` on an unknown plan, the
  order of the invoice lines.
- **Verify by:** `tests/test_fees.py`; a pin for `report()` (nothing covers it); before/after
  comparison of `charge`, `invoice`, `report` on every plan × edge amounts; independent review.
- **Uncertainty:** none · Shape:
  ```text
  before: charge() ─┬─ if plan == "gold" …     invoice() ── if plan == "gold" …
                    └─ if skip_fee …            report()  ── RATE = 0.015 (copy)
  after:  FEES[plan] ◄── charge(), invoice(), report()
  ```
- **Steps:** 1) add `FEES` 2) `charge()` reads it 3) `invoice()`, `report()` read it 4) delete the copies

**3. ★ Reuse `billing/money.py:split_cents` instead of a second splitter** `payouts/service.py:19-22` · −4 lines
- **Harder today because:** two splitters must be kept in step; they already round differently.
- **Change:** call `split_cents`. **Must stay identical:** the parts for every amount and count, `ZeroDivisionError` on n=0.
- **Verify by:** pre-checked (ran `repro/test_same_3.py`, 412 inputs, identical); `tests/test_payouts.py`.
- **Uncertainty:** none
```diff
-    each = amount_cents / n
-    return [round(each) for _ in range(n)]
+    return split_cents(amount_cents, n)
```

**4. Merge the two import paths** · move · Worth exploring · −40 lines
- … **Uncertainty:** the CSV path swallows `UnicodeDecodeError` and the JSON path raises it; merging
  forces a choice. Settle that first.

### Considered and kept
- `Exporter` base class: two real exporters use it and a third is in `docs/roadmap.md`.

Nothing has been edited. Say "apply 1 and 3", "apply all recommended", or ask about any item.
```

Number everything across sections so the user can say "apply 2 and 4". Order: bugs, then moves,
then refactors by lines saved and risk (big safe deletions first). A refactor that a move makes
pointless is not listed separately. At most 15 refactors; say how many smaller ones you left.
Keep each item to its five lines; a patch only when it is under ~8 lines, a "Shape" sketch only
when a sentence won't do. Then stop: stage 1 never edits a file.

## 7. Stage 2: apply and verify

Starts when the user picks ("apply 2 and 4", "apply all recommended", "apply 3 but keep the
wrapper"), or at once when `--apply` was given (then: every ★ improvement, no bug fixes; bug fixes
need the user to name them or say "all recommended" after seeing the list). The choice authorizes
the edits and every check needed to finish them: run tests, write pins, run comparisons, start
reviewers. Ask nothing more. Never commit, push, stage or touch the index; delete files with `rm`.

Set up once: `J="$PKG/refine"` and `A="python3 ${CLAUDE_SKILL_DIR}/scripts/refine_apply.py"`.

**Order:** bug fixes first, then take the equivalence baseline, then the improvements in report
order (a move as its listed steps).

### For every chosen change

1. **Baseline.** Before any edit, run the existing tests that reach all the chosen changes, in one
   run, and record the result. Tests that already fail are pre-existing: reported, not yours to
   fix, and never evidence for a change. Then, after any bug fixes are verified:
   `$A baseline --root <repo> --journal "$J"` (a copy of the code as it was, for comparisons).
2. **Pin what nothing covers.** Where the contract you named has no test that would fail if it
   broke, add a focused characterization test before editing, through the public interface:
   return values, exceptions (type and message), files written (use a temp folder), outside effects
   (patch the client, clock or env at its boundary and record the calls), log lines. See it pass on
   today's code. **A pin you have never seen fail proves nothing**: break the pinned code once (flip
   one condition, change one returned value), see the pin fail, undo the break and confirm the file
   is back byte for byte. A pin that still passes on broken code does not reach the behavior: fix it
   or don't apply the change. Same for an existing test you rely on as the only cover. Pins stay in
   the diff, in the project's test style and folder.
3. **Make the smallest coherent change.** `$A begin --root <repo> --journal "$J" <n> <files…>`, edit,
   then `$A end --root <repo> --journal "$J" <n> [new files…]`. Touch only what this item needs:
   no unrelated cleanup, renames or reformatting, even on lines next to it. If the change turned out
   bigger than described, or no simpler than before, it fails "useful improvement": undo it.
4. **Verify equivalence.** Run the narrowest tests that reach the changed lines, plus its pins and
   any sameness check from stage 1 (with the proposed version now imported from the changed code,
   and today's pasted inline). For a **substantial change** (a move or move step, a rewritten
   function body over ~10 lines, changed control flow, merged paths, anything near exceptions, I/O
   or ordering), also run the old and new code on the same inputs: write
   `$J/cases_<n>.py` with a `cases()` generator over the public entry points that reach the change
   (edge inputs from the contract plus a few hundred generated with `random.Random(0)`; make sure
   every branch you changed is hit), and run
   `python3 "${CLAUDE_SKILL_DIR}/scripts/compare_impl.py" --before "$J/baseline/<import root>" --after <repo>/<import root> "$J/cases_<n>.py"`.
   It compares results (with their types: `True`, `1` and `1.0` differ), exceptions, argument
   mutation, files written, stdout/stderr and logs. Only exit 0 (`"status": "identical"`) counts as
   evidence. Exit 1 (`different`) fails the change. Exit 2 (`setup_failed`), 3 (`timeout`) and
   4 (`blocked`: a case tried to reach the network and was refused) prove nothing: the change is
   "verification blocked", never "verified".
5. **Challenge risky changes independently.** A change needs a fresh reviewer when it is a move or
   move step, removes or changes a public name or signature, merges code paths, touches exception
   handling, I/O, ordering, concurrency or caching, or changes more than ~30 lines. Don't wait for
   it: go on to the next change, and once every chosen change has been through steps 2-4, launch
   one `rk:change-checker` subagent per such change in ONE message, each with `PKG`, `SOURCE`,
   `BASELINE` (`$J/baseline`), `N`, `PATCH` (`$J/<n>/change.patch`), the item's text from the report,
   the evidence so far (commands and their output), `COMPARE_SCRIPT` and `RUN_SCRIPT`. Never pass
   your opinion of the change. `breaks` fails the change. `unsure` must be closed (run the check it
   names) or the change cannot be marked verified. Without subagents, re-read the patch yourself
   against the checklist in `agents/change-checker.md` and say "review ran inline".
6. **Validate the combined result.** After all accepted edits, run the broader checks once: the
   test suite for the touched packages and for every module that imports them (the whole suite
   when it is fast), plus the checkers the project's CI runs on these files (ruff, mypy or pyright
   when configured and installed), plus an import of every touched module. Compare with the
   baseline: only new failures count. A new failure means changes interact: undo the most recent
   change on the failing path (`$A undo`), rerun, and repeat at most once per chosen change.

### A bug fix is proven differently

Show the wrong behavior before the fix and the intended behavior after: the repro test from stage 1
(or a new one) must fail on today's code with the wrong value, then pass after the fix, and the
existing tests must not gain new failures. Report it as "Behavior changed on purpose: <old> →
<new>", never as "unchanged behavior". A fix whose repro never failed fixed nothing you can show.

### When verification fails

- **Bounded correction.** One more attempt at the change itself (never at the test, the pin or the
  comparison cases, unless they were demonstrably wrong about today's behavior; say so). Then
  re-run the same checks.
- **Undo only your own change.** Still failing: `$A undo --root <repo> --journal "$J" <n>`. It
  restores exactly what that change touched and refuses if a later change edited the same lines
  (undo that one first). A change interrupted between `begin` and `end` cannot be told apart from
  later work, so its undo refuses whenever its files changed and writes `$J/<n>/interrupted.patch`:
  leave the files as they are, report "Undo refused (interrupted)" with that path, and don't revert
  by guessing. Never `git checkout`, `git stash`, `git restore` or `git reset`: the user may have
  uncommitted work in the same files. Say what was learned and what remains unresolved.
- **Verification blocked.** A check that cannot run (a missing dependency, an import that fails on
  something absent, a service, database or network that isn't there, no test runner, a timeout,
  `compare_impl.py` exit 2, 3 or 4)
  is "verification blocked: <what is missing>", never "verified", and never a reason to skip to
  "verified" on weaker evidence. The edit stays applied so the user can run the check where it
  works; give the exact command and the undo command. If the only evidence possible is a reading of
  the code, say so in the same words.

### Finish

Run `python3 "${CLAUDE_SKILL_DIR}/scripts/refine_map.py" --compare "$PKG/refine-before.json"` and
`$A status --journal "$J"`, then answer with the table and only these few lines under it:

```markdown
## Refine applied · <target>

| Change | Benefit | Verification | Result |
|---|---|---|---|
| 1. Give split()'s remainder to the first parts | Payouts sum to the total | Repro failed before (999), passes after; existing tests | Fixed and verified (behavior changed on purpose) |
| 2. Consolidate duplicated validation | One place to update the rule | Existing tests + boundary-input comparison (412 cases identical) + independent review | Applied and verified |
| 3. Remove forwarding wrapper | Fewer calls to trace | Caller checks + public-interface tests | Applied and verified |
| 4. Merge two processing paths | Potentially simpler ownership | Comparison found different exception behavior on bad UTF-8 | Left unchanged |
| 5. Use the stdlib CSV writer | −12 lines | Tests need `psycopg`, not installed | Applied, verification blocked |

**Combined:** <suite run, result vs baseline> · pre-existing failures: <list or none>
**Pins added:** `tests/test_report_pin.py` (seen failing on a broken variant)
**Scoreboard:** <lines before → after, special cases before → after> · diff stat: <files, +/->
**No longer exist:** <public names removed; code outside this repo may import them>
**To undo one change:** `python3 <skill>/scripts/refine_apply.py undo --root . --journal <J> <n>`
```

Results are one of: **Applied and verified** · **Fixed and verified** (bug fixes, behavior changed
on purpose) · **Applied, verification blocked** (and what is missing) · **Undone** (what failed,
after the correction attempt) · **Undo refused (interrupted)** (the `interrupted.patch` path) ·
**Left unchanged** (what was discovered before editing, or the
change was no simpler). The Verification cell names the checks that actually ran, not the ones
planned. "Verified" means the acceptance rule holds: a useful improvement, a preserved contract,
and evidence that reached the changed lines.

## 8. Optional cleanups (flags; never on by default, never asked about)

- **`--comments`**: also remove comments that only repeat what the code says, including ones
  dressed up as a reason ("increment the counter because we need to count"). Keep every comment
  that states a fact the code cannot: why, a limit, the behavior of an outside system, a link to
  a bug. A workaround comment goes only when the workaround does.
- **`--tests`**: also review the tests that cover the target. Flag a test that cannot fail
  (asserts nothing, asserts a mock was called the way the test told it to), a test that repeats
  the implementation line for line, and a test tied to internals a refactor would break without
  any behavior changing (rewrite it against behavior). When applied, test changes go last,
  after the code is green, and no test is deleted in the same step as the code it covers.

## 9. When someone rejects a suggestion

If the user says a structure stays, with a reason, append one line to
`<repo>/.review-kit/learnings.md` ("refine: keep the `Exporter` base class, a second exporter is
planned for Q1"). Later runs read it and list that structure under "Considered and kept".
