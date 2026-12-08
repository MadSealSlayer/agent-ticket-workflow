"""Linked git worktrees of a local (git_mode "local") install.

The install lives only in the ATW home (the main checkout). A linked worktree
gets copies, never links (git deletes through a link when it removes a
worktree):

  - the installer-owned files that hosts read from the checkout: skills, the
    instruction files, the config, the presets and `.atw/local/` scripts that
    gate commands name by a relative path;
  - `.atw/core/atw.py` as a launcher stub that runs the home's core, so there
    is one core and one state.

`.atw/worktree.json` records what the last sync wrote. Sync writes a path
only when it is absent or still holds what sync wrote; it never writes a
file that git tracks in the worktree or that someone edited there.

`remove` is the workflow's cleanup: it refuses while work could be lost and
keeps the worktree's notes (`.atw/tmp/`) in home before git removes it.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import state, util

MANIFEST = ".atw/install-manifest.json"
RECORD = ".atw/worktree.json"
NOTES_DIR = ".atw/tmp"
SKIP_PREFIXES = (".atw/core/atwlib/",)

STUB = '''"""ATW launcher of a linked worktree (written by `atw worktree sync`).

The install lives in the main checkout of this repository. This file runs
that core, with this worktree as the checkout to work in.
"""
import os
import runpy
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
try:
    out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=here, capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=60).stdout
except Exception as e:  # git missing
    sys.exit(f"atw: cannot find the main checkout: {e}")
home = next((line[len("worktree "):] for line in out.splitlines() if line.startswith("worktree ")), "")
core = os.path.join(home, ".atw", "core", "atw.py")
if not home or not os.path.isfile(core) or os.path.normcase(os.path.abspath(core)) == os.path.normcase(
        os.path.abspath(__file__)):
    sys.exit(f"atw: no ATW install in the main checkout ({home or 'unknown'})")
sys.argv[0] = core
runpy.run_path(core, run_name="__main__")
'''


class WorktreeError(Exception):
    pass


def manifest(home: Path) -> dict:
    data = util.read_json(home / MANIFEST, default=None)
    return data if isinstance(data, dict) else {}


def is_local_install(home: Path) -> bool:
    return manifest(home).get("git_mode") == "local"


def linked(home: Path) -> list[Path]:
    """The linked worktrees of the repository (not the home), that exist."""
    rc, out = util.git(home, "worktree", "list", "--porcelain")
    if rc != 0:
        return []
    paths = [Path(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]
    return [p for p in paths[1:] if p.is_dir() and not util.same_path(p, home)]


def payload(home: Path) -> dict[str, bytes]:
    """rel path -> bytes that a worktree of this home should hold."""
    m = manifest(home)
    out: dict[str, bytes] = {}
    for rel in m.get("files") or {}:
        if rel.startswith(SKIP_PREFIXES) or rel == ".atw/core/atw.py":
            continue
        p = home / rel
        if p.is_file():
            out[rel] = p.read_bytes()
    for rel, info in (m.get("merges") or {}).items():
        if isinstance(info, dict) and info.get("kind") == "block" and not Path(rel).is_absolute():
            p = home / rel
            if p.is_file():
                out[rel] = p.read_bytes()
    local = home / ".atw/local"
    if local.is_dir():
        for p in sorted(local.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out[util.rel(home, p)] = p.read_bytes()
    if out:
        out[".atw/core/atw.py"] = STUB.encode("utf-8")
    return out


def _tracked(wt: Path, rels: list[str]) -> set[str]:
    if not rels:
        return set()
    rc, out = util.git(wt, "ls-files", "--", *rels)
    return {util.posix(x) for x in out.splitlines()} if rc == 0 else set()


def _record(wt: Path) -> dict:
    data = util.read_json(wt / RECORD, default=None)
    return data if isinstance(data, dict) else {}


def plan_sync(home: Path, wt: Path) -> dict:
    """What a sync would do: {"write": [rel], "remove": [rel], "kept": {rel: why}}."""
    want = payload(home)
    written = _record(wt).get("files") or {}
    tracked = _tracked(wt, sorted(set(want) | set(written)))
    write, remove, kept = [], [], {}
    for rel, data in want.items():
        p = wt / rel
        if rel in tracked:
            kept[rel] = "tracked by git in this worktree"
            continue
        if not p.exists():
            write.append(rel)
            continue
        current = p.read_bytes()
        if current == data:
            continue
        if written.get(rel) == util.sha256_bytes(current):
            write.append(rel)
        else:
            kept[rel] = "edited in this worktree"
    for rel, sha in written.items():
        p = wt / rel
        if rel not in want and rel not in tracked and p.is_file() and util.sha256_bytes(p.read_bytes()) == sha:
            remove.append(rel)
    return {"write": sorted(write), "remove": sorted(remove), "kept": kept}


def sync(home: Path, wt: Path, dry_run: bool = False) -> dict:
    if util.same_path(home, wt):
        raise WorktreeError("this is the main checkout (the ATW home); sync a linked worktree")
    want = payload(home)
    result = plan_sync(home, wt)
    if dry_run:
        return result
    for rel in result["write"]:
        p = wt / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".atw-tmp")
        tmp.write_bytes(want[rel])
        tmp.replace(p)
    for rel in result["remove"]:
        (wt / rel).unlink()
    files = {rel: util.sha256_bytes((wt / rel).read_bytes()) for rel in want
             if rel not in result["kept"] and (wt / rel).is_file()}
    util.write_json(wt / RECORD, {"home": util.posix(home), "version": manifest(home).get("version"),
                                  "synced_at": util.now_iso(), "files": files})
    return result


def is_stale(home: Path, wt: Path) -> bool:
    r = plan_sync(home, wt)
    return bool(r["write"] or r["remove"])


# ---------------------------------------------------------------------------
# post-checkout hook: sync a new worktree before any session starts in it
# ---------------------------------------------------------------------------

HOOK_BEGIN = "# atw:begin - sync the local ATW files into a new git worktree"
HOOK_END = "# atw:end"
ZERO = "0000000000000000000000000000000000000000"


def hooks_dir(home: Path) -> Path | None:
    rc, out = util.git(home, "rev-parse", "--git-path", "hooks")
    if rc != 0 or not out.strip():
        return None
    p = Path(out.strip())
    return p if p.is_absolute() else home / p


def hook_block(home: Path, python: str) -> str:
    core = util.posix(home / ".atw/core/atw.py")
    return (f'{HOOK_BEGIN}\n'
            f'if [ "$1" = "{ZERO}" ]; then\n'
            f'  {python} "{core}" worktree sync . >/dev/null 2>&1 || true\n'
            f'fi\n{HOOK_END}')


def post_checkout_text(current: str, block: str) -> str | None:
    """The hook file with our block, or None when the hook is not a shell
    script we can extend safely (then doctor prints the line to add)."""
    from .install import upsert_block  # local import: install imports this module
    if not current.strip():
        return "#!/bin/sh\n" + block + "\n"
    first = current.splitlines()[0]
    if not (first.startswith("#!") and "sh" in first.rsplit("/", 1)[-1]):
        return None
    return upsert_block(current, block, HOOK_BEGIN, HOOK_END)


# ---------------------------------------------------------------------------
# remove: the workflow's cleanup of a finished worktree
# ---------------------------------------------------------------------------

def _branch(wt: Path) -> str | None:
    rc, out = util.git(wt, "symbolic-ref", "--quiet", "--short", "HEAD")
    return out.strip() if rc == 0 and out.strip() else None


def preflight(home: Path, wt: Path) -> list[str]:
    """Reasons the worktree must not be removed yet. Empty = safe."""
    problems = []
    if util.same_path(home, wt):
        return ["this is the main checkout (the ATW home), not a linked worktree"]
    if not any(util.same_path(wt, p) for p in linked(home)):
        return [f"{util.posix(wt)} is not a linked worktree of this repository"]
    for run in state.open_runs(home):
        if state.in_checkout(run, wt):
            problems.append(f"open run {run['ticket']}/{run['run_id']} works in it - close or abort it first")
    rc, out = util.git(wt, "status", "--porcelain", "-uall")
    if rc != 0:
        problems.append("cannot read git status of the worktree")
    elif out.strip():
        problems.append("modified or untracked files: " + ", ".join(line[3:] for line in out.splitlines()))
    branch = _branch(wt)
    others = ["--branches", "--remotes"] if not branch else [f"--exclude={branch}", "--branches",
                                                              "--remotes"]
    rc, out = util.git(wt, "rev-list", "--count", "HEAD", "--not", *others)
    if rc == 0 and out.strip() not in ("", "0"):
        problems.append(f"{out.strip()} commit(s) of HEAD are not on any other branch or remote - push them first")
    return problems


def remove(home: Path, wt: Path) -> dict:
    problems = preflight(home, wt)
    if problems:
        raise WorktreeError("refused to remove the worktree:\n  - " + "\n  - ".join(problems))
    kept = None
    notes = wt / NOTES_DIR
    files = [p for p in notes.rglob("*") if p.is_file()] if notes.is_dir() else []
    if files:
        kept = state.runs_dir(home) / "worktree-notes" / f"{util.slug(wt.name)}-{util.now_iso()[:19].replace(':', '')}"
        for p in files:
            dest = kept / p.relative_to(notes)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    # No --force: ignored files (synced copies, build output) do not block a plain remove, and
    # anything else git refuses for (a lock, a submodule) is the user's call.
    rc, out = util.git(home, "worktree", "remove", str(wt))
    if rc != 0:
        raise WorktreeError(f"git worktree remove failed: {out.strip()[:300]}")
    return {"notes": util.posix(kept) if kept else None, "files": len(files)}


def describe(result: dict) -> list[str]:
    lines = [f"  write  {r}" for r in result["write"]] + [f"  remove {r}" for r in result["remove"]]
    lines += [f"  kept   {r} ({why})" for r, why in sorted(result["kept"].items())]
    return lines


def dumps(result: dict) -> str:
    return json.dumps(result, indent=2)
