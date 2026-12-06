#!/usr/bin/env python3
"""Bookkeeping for refine's apply stage: a baseline copy, one undo record per change, exact undo.

  refine_apply.py baseline --root REPO --journal DIR
      Copy the repository's files (no .git, virtualenvs, caches or .review-kit) to DIR/baseline,
      so compare_impl.py can run the code as it was. Run it once, after any bug fixes are done.
  refine_apply.py begin --root REPO --journal DIR N FILE [FILE ...]
      Before editing change N: record the current bytes of every file it may touch (a file that
      does not exist yet is recorded as absent, so undo deletes it).
  refine_apply.py end --root REPO --journal DIR N [FILE ...]
      After editing change N: record the new bytes (extra FILEs it created) and write
      DIR/N/change.patch plus a line count. Prints the diff stat.
  refine_apply.py undo --root REPO --journal DIR N
      Undo change N and nothing else. Files still exactly as change N left them are restored
      byte for byte; files a later change also edited get change N's patch reversed with
      `git apply -R` (working tree only, never the index). Refuses, and changes nothing, when the
      reverse patch does not apply cleanly.
      A change interrupted between begin and end has no record of what it wrote, so its edits
      cannot be told apart from anything written after them: undo then succeeds only if every
      file is still as `begin` recorded it (nothing to undo). Otherwise it refuses, changes
      nothing, and writes DIR/N/interrupted.patch (recorded state → files now) for review.
  refine_apply.py status --journal DIR

Never touches the git index, HEAD or any file the change did not list. Exit 0 on success, 1 on a
refused undo or a bad call.
"""
import argparse
import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

SKIP = {".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
        ".ruff_cache", ".tox", ".nox", ".review-kit", "build", "dist", ".eggs"}


def state_path(journal):
    return Path(journal) / "journal.json"


def load(journal):
    p = state_path(journal)
    return json.loads(p.read_text()) if p.exists() else {}


def save(journal, state):
    Path(journal).mkdir(parents=True, exist_ok=True)
    state_path(journal).write_text(json.dumps(state, indent=2))


def rel(root, f):
    p = Path(f)
    p = p if p.is_absolute() else Path(root) / p
    return str(p.resolve().relative_to(Path(root).resolve()))


def copy_state(root, files, dest):
    """Copy FILES (relative to ROOT) into DEST; return the list of those that do not exist."""
    absent = []
    for f in files:
        src = Path(root) / f
        if src.is_file():
            (Path(dest) / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, Path(dest) / f)
        else:
            absent.append(f)
    return absent


def read(base, f, absent):
    return None if f in absent else (Path(base) / f).read_bytes()


def baseline(a):
    dest = Path(a.journal) / "baseline"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(a.root, dest, symlinks=True,
                    ignore=lambda d, names: [n for n in names if n in SKIP or n.endswith(".pyc")])
    files = sum(1 for p in dest.rglob("*") if p.is_file())
    print(f"baseline: {files} files copied to {dest}")
    return 0


def begin(a):
    state = load(a.journal)
    n = str(a.n)
    if n in state and state[n].get("status") in ("applied", "editing"):
        # "editing": a begin with no end. Starting again would replace the only copy of the originals.
        print(f"change {n} is already recorded as {state[n]['status']}; undo it or pick another number",
              file=sys.stderr)
        return 1
    files = sorted({rel(a.root, f) for f in a.files})
    d = Path(a.journal) / n
    if d.exists():
        shutil.rmtree(d)
    absent = copy_state(a.root, files, d / "before")
    state[n] = {"files": files, "absent_before": absent, "status": "editing"}
    save(a.journal, state)
    print(f"change {n}: recorded {len(files)} file(s) before editing")
    return 0


def end(a):
    state = load(a.journal)
    n = str(a.n)
    if n not in state:
        print(f"change {n} has no begin record", file=sys.stderr)
        return 1
    entry = state[n]
    extra = sorted({rel(a.root, f) for f in a.files} - set(entry["files"]))
    entry["files"] += extra
    entry["absent_before"] += extra  # created by this change
    d = Path(a.journal) / n
    entry["absent_after"] = copy_state(a.root, entry["files"], d / "after")
    patch, added, removed = diff(entry["files"], lambda f: read(d / "before", f, entry["absent_before"]),
                                 lambda f: read(d / "after", f, entry["absent_after"]))
    (d / "change.patch").write_text(patch, errors="surrogateescape")
    entry.update(status="applied", added=added, removed=removed)
    save(a.journal, state)
    print(f"change {n}: +{added} -{removed} lines in {sum(1 for f in entry['files'])} file(s); patch {d / 'change.patch'}")
    return 0


def current(root, f):
    p = Path(root) / f
    return p.read_bytes() if p.is_file() else None


def diff(files, old_of, new_of):
    """A unified diff of FILES from old_of(f) to new_of(f) (bytes, or None for absent); with +/- counts."""
    patch, added, removed = [], 0, 0
    for f in files:
        old, new = old_of(f), new_of(f)
        if old == new:
            continue
        o = [] if old is None else old.decode(errors="surrogateescape").splitlines(keepends=True)
        w = [] if new is None else new.decode(errors="surrogateescape").splitlines(keepends=True)
        lines = list(difflib.unified_diff(o, w, "/dev/null" if old is None else f"a/{f}",
                                          "/dev/null" if new is None else f"b/{f}"))
        for line in lines:
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
        patch += [ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n" for ln in lines]
    return "".join(patch), added, removed


def undo(a):
    state = load(a.journal)
    n = str(a.n)
    entry = state.get(n)
    if not entry or entry.get("status") not in ("applied", "editing"):
        print(f"change {n} is not applied", file=sys.stderr)
        return 1
    d = Path(a.journal) / n
    if entry["status"] == "editing":
        # Interrupted before `end`: there is no record of what the change wrote, so whatever differs
        # from `begin` may also hold the user's later edits. Never overwrite it; show it instead.
        before = lambda f: read(d / "before", f, entry["absent_before"])  # noqa: E731
        changed = [f for f in entry["files"] if current(a.root, f) != before(f)]
        if not changed:
            entry["status"] = "undone"
            save(a.journal, state)
            print(f"change {n}: interrupted before end, but the files it listed are as begin recorded them; "
                  "nothing to undo (files it created but never listed are not tracked)")
            return 0
        patch, added, removed = diff(changed, before, lambda f: current(a.root, f))
        (d / "interrupted.patch").write_text(patch, errors="surrogateescape")
        print(f"change {n}: refused, it was interrupted before end, so its edits cannot be told apart from\n"
              f"later work in {', '.join(changed)} (+{added} -{removed} lines since begin). Nothing was changed.\n"
              f"Review {d / 'interrupted.patch'} and revert only this change's lines by hand.", file=sys.stderr)
        return 1
    else:
        exact, rest = [], []
        for f in entry["files"]:
            now = current(a.root, f)
            (exact if now == read(d / "after", f, entry["absent_after"]) else rest).append(f)
    if rest:
        cmd = ["git", "apply", "-R", "--whitespace=nowarn"] + [f"--include={f}" for f in rest]
        check = subprocess.run(cmd + ["--check", str(d / "change.patch")], cwd=a.root, capture_output=True, text=True)
        if check.returncode:
            print(f"change {n}: refused, a later change edited the same lines in {', '.join(rest)}.\n"
                  f"Undo the later change first. git said: {check.stderr.strip()[:400]}", file=sys.stderr)
            return 1
    for f in exact:
        target = Path(a.root) / f
        if f in entry["absent_before"]:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d / "before" / f, target)
    if rest:
        subprocess.run(cmd + [str(d / "change.patch")], cwd=a.root, check=True, capture_output=True)
    entry["status"] = "undone"
    save(a.journal, state)
    print(f"change {n}: undone ({len(exact)} file(s) restored exactly, {len(rest)} by reverse patch)")
    return 0


def status(a):
    for n, e in sorted(load(a.journal).items(), key=lambda kv: kv[0]):
        print(f"{n}: {e['status']} +{e.get('added', 0)} -{e.get('removed', 0)} {', '.join(e['files'])}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("baseline", "begin", "end", "undo", "status"):
        p = sub.add_parser(name)
        p.add_argument("--journal", required=True)
        if name != "status":
            p.add_argument("--root", default=".")
        if name in ("begin", "end", "undo"):
            p.add_argument("n")
        if name in ("begin", "end"):
            p.add_argument("files", nargs="*" if name == "end" else "+")
    a = ap.parse_args(argv)
    return {"baseline": baseline, "begin": begin, "end": end, "undo": undo, "status": status}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
