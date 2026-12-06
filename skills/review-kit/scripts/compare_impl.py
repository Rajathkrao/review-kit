#!/usr/bin/env python3
"""Run the same inputs through the code before and after a refactor, and compare what callers see.

  compare_impl.py --before BASELINE_ROOT --after SOURCE_ROOT [--timeout 30] [--json OUT] CASES.py

CASES.py defines `cases()`, a generator of `(target, args, kwargs)`. `target` is
"package.module:function" or "package.module:Class.method" (a public entry point that exists in
both versions). Build inputs inside `cases()`, deterministically (`random.Random(0)`): the file is
imported once per side, after that side's root is first on sys.path, so it may import the
project's own types. It may also define `observe(value)` to turn a result into something
comparable (for example, a generator into a list).

Each side runs in its own sandboxed process (outside network refused, temp working folder, time
limit), and each case in a fresh empty working folder. Per case it records:
  - the result, normalized (containers, dataclasses and plain objects by value; memory addresses
    stripped; types kept, so True, 1 and 1.0 differ, also inside containers), or the exception
    type and message,
  - the arguments after the call (in-place mutation is behavior),
  - stdout and stderr, and every file the call created or changed in its working folder,
  - log records at every level.

Prints the differences (the first 10) and, last, a JSON summary line whose "status" is one of
identical, different, setup_failed, timeout, blocked. Exit code: 0 identical, 1 a difference,
2 setup failed (a side or the cases file could not import), 3 timeout, 4 blocked (no difference
seen, but a case tried to reach the network and was refused, so the comparison is inconclusive:
never report it as verified). Only exit 0 means the two sides behaved the same.
A run that never reached the changed code proves nothing: pick targets that call it.
"""
import argparse
import contextlib
import dataclasses
import hashlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MARK = "@@rk-compare@@"
ADDR = re.compile(r" at 0x[0-9a-fA-F]+")


def norm(value, depth=0):
    """A JSON-able picture of a value, by content rather than identity."""
    if depth > 8:
        return "<deep>"
    # Exact types only, and tagged where JSON or == would merge them: True == 1 == 1.0 in Python,
    # and a float shown as its repr would equal that string. Subclasses (IntEnum, StrEnum, ...)
    # keep their type name.
    if value is None or type(value) in (int, str):
        return value
    if type(value) is bool:
        return {"bool": value}
    if type(value) is float:
        return {"float": repr(value)}  # repr keeps nan, inf and -0.0 distinct
    kind = type(value).__qualname__
    if isinstance(value, (int, float, str)):
        return {kind: ADDR.sub("", repr(value))}
    if isinstance(value, bytes):
        return {"bytes": value.hex()}
    if isinstance(value, (list, tuple)):
        return {kind: [norm(v, depth + 1) for v in value]}
    if isinstance(value, (set, frozenset)):
        return {kind: sorted((norm(v, depth + 1) for v in value), key=repr)}
    if isinstance(value, dict):
        return {kind: [[norm(k, depth + 1), norm(v, depth + 1)] for k, v in value.items()]}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {kind: {f.name: norm(getattr(value, f.name), depth + 1) for f in dataclasses.fields(value)}}
    if hasattr(value, "__dict__") and not callable(value) and not isinstance(value, type):
        return {kind: {k: norm(v, depth + 1) for k, v in sorted(vars(value).items())}}
    return {kind: ADDR.sub("", repr(value))}


def snapshot(folder):
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file():
            data = p.read_bytes()
            out[str(p.relative_to(folder))] = (data.decode(errors="replace")[:400] if len(data) <= 400
                                               else "sha256:" + hashlib.sha256(data).hexdigest())
    return out


class Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.seen = []

    def emit(self, record):
        self.seen.append(f"{record.levelname} {record.name}: {ADDR.sub('', record.getMessage())}")


def resolve(target):
    import importlib

    module, _, attr = target.partition(":")
    obj = importlib.import_module(module)
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def child(cases_path, root):
    """Runs in the sandboxed interpreter: run every case against ROOT, print JSON."""
    import importlib.util
    import traceback

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from run_repro import block_network

    blocked = block_network()
    sys.path[:0] = [root, str(Path(cases_path).parent)]
    out = {"setup_succeeded": True, "cases": [], "blocked_hosts": blocked}
    try:
        spec = importlib.util.spec_from_file_location("rk_cases", cases_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        observe = getattr(mod, "observe", lambda v: v)
        cases = list(mod.cases())
    except BaseException as exc:  # noqa: BLE001 - report every setup failure
        out.update(setup_succeeded=False, setup_error=f"{type(exc).__name__}: {exc}",
                   traceback=traceback.format_exc(limit=4)[-1500:])
        print(MARK + json.dumps(out))
        return
    logs = Records()
    logging.getLogger().addHandler(logs)
    logging.getLogger().setLevel(logging.DEBUG)
    start = time.perf_counter()
    for i, case in enumerate(cases):
        target, args, kwargs = (list(case) + [(), {}])[:3]
        args, kwargs = list(args or ()), dict(kwargs or {})
        entry = {"case": i, "target": target, "args": ADDR.sub("", repr((args, kwargs)))[:300]}
        logs.seen = []
        stdout, stderr = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory(prefix="rk-case-") as cwd:
            here = os.getcwd()
            os.chdir(cwd)
            try:
                fn = resolve(target)
            except BaseException as exc:  # noqa: BLE001 - a missing target is a setup failure
                entry["setup_error"] = f"{type(exc).__name__}: {exc}"
            else:
                try:
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        entry["result"] = norm(observe(fn(*args, **kwargs)))
                except BaseException as exc:  # noqa: BLE001 - the exception is the behavior
                    entry["raises"] = [type(exc).__qualname__, ADDR.sub("", str(exc))]
            finally:
                os.chdir(here)
            entry["args_after"] = norm((args, kwargs))
            entry["files"] = snapshot(cwd)
        entry["stdout"], entry["stderr"] = stdout.getvalue()[-600:], stderr.getvalue()[-600:]
        entry["logs"] = logs.seen[-20:]
        out["cases"].append(entry)
    out["seconds"] = round(time.perf_counter() - start, 3)
    print(MARK + json.dumps(out))


def run_side(cases, root, python, timeout):
    from run_repro import sandbox_env

    cmd = [python, str(Path(__file__).resolve()), "--child", str(cases), "--before", str(root), "--after", str(root)]
    with tempfile.TemporaryDirectory(prefix="rk-compare-") as cwd:
        try:
            proc = subprocess.run(cmd, cwd=cwd, env=sandbox_env(), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"setup_succeeded": True, "timeout": True, "cases": []}
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    return {"setup_succeeded": False, "cases": [],
            "setup_error": (proc.stderr.strip().splitlines() or ["no output"])[-1][:600]}


FIELDS = ("result", "raises", "args_after", "files", "stdout", "stderr", "logs")


def compare(before, after):
    diffs = []
    for b, a in zip(before["cases"], after["cases"]):
        changed = [f for f in FIELDS if b.get(f) != a.get(f)]
        if changed:
            diffs.append({"case": b["case"], "target": b["target"], "args": b["args"], "fields": changed,
                          "before": {f: b.get(f) for f in changed}, "after": {f: a.get(f) for f in changed}})
    return diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cases")
    ap.add_argument("--before", required=True, help="root of the code as it was (a baseline copy)")
    ap.add_argument("--after", required=True, help="root of the code as it is now")
    ap.add_argument("--timeout", type=float, default=30)
    ap.add_argument("--json", help="also write the summary here")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.child:
        child(a.cases, a.after)
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from run_repro import interpreter

    cases = Path(a.cases).resolve()
    after_root = str(Path(a.after).resolve())
    python = interpreter(after_root)  # the baseline copy has no .venv; both sides use the same one
    import concurrent.futures as cf

    with cf.ThreadPoolExecutor(2) as pool:
        before, after = pool.map(lambda r: run_side(cases, r, python, a.timeout),
                                 [str(Path(a.before).resolve()), after_root])
    summary = {"cases_file": str(cases), "before": a.before, "after": a.after}
    if before.get("timeout") or after.get("timeout"):
        code, status, observed = 3, "timeout", f"timed out after {a.timeout} s"
    elif not (before["setup_succeeded"] and after["setup_succeeded"]):
        side = "before" if not before["setup_succeeded"] else "after"
        code, status, observed = 2, "setup_failed", f"setup failed ({side}): " + (before if side == "before" else after).get("setup_error", "")
    elif not before["cases"]:
        code, status, observed = 2, "setup_failed", "setup failed: cases() yielded nothing"
    elif any(c.get("setup_error") for c in before["cases"] + after["cases"]):
        bad = next(c for c in before["cases"] + after["cases"] if c.get("setup_error"))
        code, status, observed = 2, "setup_failed", f"setup failed: target {bad['target']}: {bad['setup_error']}"
    elif len(before["cases"]) != len(after["cases"]):
        code, status, observed = 2, "setup_failed", "setup failed: the two sides produced a different number of cases"
    else:
        diffs = compare(before, after)
        raised = sum(1 for c in before["cases"] if "raises" in c)
        summary["differences"] = diffs[:10]
        summary["difference_count"] = len(diffs)
        summary["cases"] = len(before["cases"])
        summary["cases_raising"] = raised
        summary["seconds"] = {"before": before.get("seconds"), "after": after.get("seconds")}
        if diffs:
            code, status, observed = 1, "different", f"{len(diffs)} of {len(before['cases'])} cases differ"
        else:
            code, status, observed = 0, "identical", f"{len(before['cases'])} cases identical ({raised} raise the same exception)"
        b_s, a_s = before.get("seconds") or 0, after.get("seconds") or 0
        if a_s > 0.5 and a_s > 3 * max(b_s, 0.01):
            observed += f"; slower: {b_s} s before, {a_s} s after"
    blocked = sorted(set(before.get("blocked_hosts", []) + after.get("blocked_hosts", [])))
    if blocked and code == 0:  # nothing differed, but code that needs the network never really ran
        code, status = 4, "blocked"
        observed = f"verification blocked: network refused ({', '.join(blocked)}); " + observed
    summary.update(status=status, exit_code=code, observed=observed, blocked_hosts=blocked)
    print(f"== compare {cases.name} → {status}, exit {code}")
    print(f"   {observed}")
    if blocked:
        print(f"   network blocked: {', '.join(blocked)} (the code is not pure; treat the comparison as inconclusive)")
    for d in summary.get("differences", []):
        print(f"   case {d['case']} {d['target']}{d['args'][:120]}: {', '.join(d['fields'])} differ")
        for f in d["fields"]:
            print(f"     {f}: before {json.dumps(d['before'][f])[:200]}")
            print(f"     {f}: after  {json.dumps(d['after'][f])[:200]}")
    if a.json:
        Path(a.json).write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))
    return code


if __name__ == "__main__":
    sys.exit(main())
