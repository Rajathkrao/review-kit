#!/usr/bin/env python3
"""Run small repro tests against the real code, with a time limit and outside network blocked.

  run_repro.py --source ROOT [--timeout 20] [--json OUT] FILE [FILE ...]

Each FILE is a pytest-style module: plain `assert`s inside `test_*` functions that state the
CORRECT behavior. A test that fails shows the bug; one that passes means the claimed trigger
does not misbehave. No pytest is needed to run them, and each file can later be copied into the
project's tests unchanged.

Files run in parallel, each in its own process with:
  - the source root first on sys.path (and the project's .venv interpreter when one exists),
  - socket connections to anything but localhost refused,
  - a working directory inside a fresh temporary folder,
  - a wall-clock limit (default 20 s).

Prints one block per file and, last, a JSON summary line. Exit code: 0 every test passed,
1 a test failed (bug shown), 2 a file could not even import (setup failed), 3 a timeout.
"""
import argparse
import concurrent.futures as cf
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MARK = "@@rk-repro@@"


def block_network():
    """Refuse socket connections to anything but localhost. Returns the list of refused hosts."""
    import socket

    blocked = []
    local = ("localhost", "127.0.0.1", "::1", "")

    def guard(addr):
        host = addr[0] if isinstance(addr, tuple) and addr else addr
        if isinstance(host, bytes):
            host = host.decode()
        if isinstance(host, str) and host not in local and not host.startswith("127."):
            blocked.append(str(host))
            raise ConnectionRefusedError(f"review-kit repro: network to {host} is blocked")

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_gai = socket.getaddrinfo
    socket.getaddrinfo = lambda host, *a, **k: (guard((host,)), real_gai(host, *a, **k))[1]
    socket.socket.connect = lambda self, addr: (guard(addr), real_connect(self, addr))[1]
    socket.socket.connect_ex = lambda self, addr: (guard(addr), real_connect_ex(self, addr))[1]
    return blocked


def sandbox_env():
    """Environment for a sandboxed child: no PYTHONPATH, fixed hash seed, proxies pointed at a dead port."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSTARTUP")}
    env.update(PYTHONDONTWRITEBYTECODE="1", NO_PROXY="*", PYTHONHASHSEED="0")
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env[k] = "http://127.0.0.1:9"  # a dead local port: HTTP clients fail fast
    return env


def child(path, source):
    """Runs inside the sandboxed interpreter: import the file, run its tests, print JSON."""
    import importlib.util
    import traceback

    blocked = block_network()
    sys.path[:0] = [source, str(Path(path).parent)]
    result = {"tests": [], "setup_succeeded": True, "blocked_hosts": blocked}
    try:
        spec = importlib.util.spec_from_file_location(Path(path).stem, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except BaseException as exc:  # noqa: BLE001 - report every import failure
        result["setup_succeeded"] = False
        result["setup_error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc(limit=4)[-1500:]
        print(MARK + json.dumps(result))
        return
    tests = [(n, f) for n, f in vars(mod).items() if n.startswith("test") and callable(f)]
    for name, fn in tests:
        start = time.perf_counter()
        entry = {"name": name}
        try:
            fn()
            entry["status"] = "passed"
        except AssertionError as exc:
            entry["status"] = "failed"
            entry["detail"] = (str(exc) or traceback.format_exc(limit=2).strip().splitlines()[-2].strip())[:600]
        except BaseException as exc:  # noqa: BLE001 - a crash may be the bug itself
            entry["status"] = "error"
            entry["detail"] = f"{type(exc).__name__}: {exc}"[:600]
            entry["where"] = traceback.format_exc(limit=-2)[-600:]
        entry["seconds"] = round(time.perf_counter() - start, 3)
        result["tests"].append(entry)
    print(MARK + json.dumps(result))


def interpreter(source):
    for rel in (".venv/bin/python", "venv/bin/python", ".venv/Scripts/python.exe"):
        p = Path(source) / rel
        if p.exists():
            return str(p)
    return sys.executable


def run_one(path, source, timeout):
    path = str(Path(path).resolve())
    py = interpreter(source)
    cmd = [py, str(Path(__file__).resolve()), "--child", path, "--source", source]
    shown = f"python3 {shlex.quote(os.path.relpath(path))}"
    env = sandbox_env()
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="rk-repro-") as cwd:
        try:
            proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"file": path, "command": shown, "exit_code": 3, "setup_succeeded": True,
                    "tests": [], "observed": f"timed out after {timeout} s",
                    "seconds": round(time.perf_counter() - start, 2)}
    data = None
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(MARK):
            data = json.loads(line[len(MARK):])
            break
    if data is None:
        data = {"setup_succeeded": False, "tests": [],
                "setup_error": (proc.stderr.strip().splitlines() or ["no output"])[-1][:600]}
    tests = data["tests"]
    if not data["setup_succeeded"]:
        code, observed = 2, "setup failed: " + data.get("setup_error", "")
    elif not tests:
        code, observed = 2, "setup failed: no test_* functions in the file"
    elif any(t["status"] != "passed" for t in tests):
        code = 1
        observed = "; ".join(f"{t['name']} {t['status']}" + (f": {t['detail']}" if t.get("detail") else "")
                             for t in tests if t["status"] != "passed")
    else:
        code, observed = 0, f"{len(tests)} passed: the claimed trigger behaves correctly"
    out = {"file": path, "command": shown, "exit_code": code, "observed": observed,
           "seconds": round(time.perf_counter() - start, 2), **data}
    out["stdout_tail"] = "\n".join(l for l in proc.stdout.splitlines() if not l.startswith(MARK))[-800:]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--source", required=True, help="source root the repro imports from")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--json", help="also write the results here")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.child:
        child(a.files[0], a.source)
        return 0
    source = str(Path(a.source).resolve())
    with cf.ThreadPoolExecutor(max_workers=min(8, len(a.files))) as pool:
        results = list(pool.map(lambda f: run_one(f, source, a.timeout), a.files))
    for r in results:
        print(f"== {r['command']} → exit {r['exit_code']} ({r['seconds']} s)")
        print(f"   {r['observed']}")
        if r.get("blocked_hosts"):
            print(f"   network blocked: {', '.join(sorted(set(r['blocked_hosts'])))} (the repro is not pure; treat it as inconclusive)")
    summary = [{k: r.get(k) for k in ("file", "command", "exit_code", "observed", "seconds", "setup_succeeded", "tests", "blocked_hosts")} for r in results]
    if a.json:
        Path(a.json).write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))
    return max(r["exit_code"] for r in results)


if __name__ == "__main__":
    sys.exit(main())
