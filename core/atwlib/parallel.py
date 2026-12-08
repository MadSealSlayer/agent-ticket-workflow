"""Parallel mode: more agents per step, adopted from the backend harness.

When on, a code plan gets a review by the other provider before it is
approved, the first review round runs from several angles at once, and the
skills dispatch read-only explorers and investigators in parallel. Off is the
0.3.x flow. The switch is read at every gate and dispatch point, never cached:

  - `parallel.default` in the config ("on" unless a project says otherwise);
  - a global marker in the home's runs folder (`atw parallel on|off`) for all
    work in every checkout;
  - a per-run override (`atw parallel off --run T/ID`); a new run starts
    without one. A global "off" wins over a run's "on".
"""
from __future__ import annotations

from pathlib import Path

from . import state, util

MARKER = "parallel-mode.json"


def _marker(root: Path) -> Path:
    return state.runs_dir(root) / MARKER


def global_mode(root: Path) -> str | None:
    data = util.read_json(_marker(root), default=None)
    mode = data.get("mode") if isinstance(data, dict) else None
    return mode if mode in ("on", "off") else None


def is_on(root: Path, cfg: dict, run: dict | None = None) -> bool:
    if run is not None and run.get("parallel") == "off":
        return False
    g = global_mode(root)
    if g == "off":
        return False
    if g == "on" or (run is not None and run.get("parallel") == "on"):
        return True
    return ((cfg.get("parallel") or {}).get("default", "on")) == "on"


def set_global(root: Path, on: bool) -> None:
    util.write_json(_marker(root), {"mode": "on" if on else "off", "ts": util.now_iso()})


def set_run(root: Path, run: dict, on: bool) -> None:
    run["parallel"] = "on" if on else "off"
    state.save(root, run)


def angles(cfg: dict) -> list[str]:
    return list((cfg.get("parallel") or {}).get("angles") or ["correctness", "intent", "integration"])
