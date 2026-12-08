"""User-level hook entry of the agent ticket workflow (installed as ~/.atw/atw-hook.py).

Claude Code runs this for every session, in every project. It finds the
main checkout of the repository the hook fires in and runs that checkout's
ATW core - but only when the checkout is registered in ~/.atw/homes.json,
which only an explicit ATW install writes. Any other checkout, even one that
contains its own `.atw/core/atw.py`, runs nothing. Fails open: any problem
here prints nothing and exits 0.

Usage (from settings.json): python ~/.atw/atw-hook.py <stop|guard|planproposed|planmode|sessionstart>
"""
import io
import json
import os
import runpy
import subprocess
import sys


def _norm(path):
    return os.path.normcase(os.path.realpath(path))


def _home_of(cwd):
    out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=cwd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=30)
    if out.returncode != 0:
        return None
    first = next((line[len("worktree "):] for line in out.stdout.splitlines() if line.startswith("worktree ")), "")
    return first or None


def main():
    if len(sys.argv) < 2:
        return 0
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        cwd = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
        home = _home_of(cwd)
        if not home:
            return 0
        user = os.environ.get("ATW_USER_HOME") or os.path.expanduser("~")
        with open(os.path.join(user, ".atw", "homes.json"), encoding="utf-8") as f:
            registered = {_norm(h) for h in json.load(f).get("homes") or []}
        if _norm(home) not in registered:
            return 0
        core = os.path.join(home, ".atw", "core", "atw.py")
        if not os.path.isfile(core):
            return 0
    except Exception:
        return 0
    sys.stdin = io.StringIO(raw)
    sys.argv = [core, "hook", sys.argv[1]]
    runpy.run_path(core, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
