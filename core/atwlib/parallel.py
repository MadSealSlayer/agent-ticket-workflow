"""Parallel mode: more agents per step, adopted from the backend harness.

When on, a code plan gets a review by the other provider before it is
approved, the first review round runs from several angles at once, and the
skills may dispatch read-only explorers and investigators in parallel, when
a few direct reads cannot answer the question. Off is the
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


TIER_USE = {
    "light": "gets or finds data, and the author judges it",
    "standard": "reads and explains code, and the author decides",
    "critical": "gives a verdict that controls a gate, or analyzes a critical area",
}


def model_hint(*models: str | None) -> str:
    """How to turn a family pattern into the full id that delegate_task needs; "" when every id is full."""
    if not any("*" in (m or "") for m in models):
        return ""
    return ("a delegate_task model with `*` is a family pattern, not an id: call orchestrator_capabilities with "
            "search: \"<family>\" (for example opus) and use the listed id that matches the pattern and has the "
            "highest version number, on a provider with canRunChildTask: true. Never take the id from memory")


def tier_lines(cfg: dict) -> list[str]:
    """The model table for Claude children, one line per tier, then the critical areas.
    With a family pattern in the table, a line before the areas says how to resolve it."""
    par = cfg.get("parallel") or {}
    tiers = par.get("tiers") or {}
    lines = []
    for name, use in TIER_USE.items():
        t = tiers.get(name) or {}
        lines.append(f"{name:<9} Agent model={t.get('agent', '?')}  delegate_task model={t.get('delegate', '?')}"
                     f"  - {use}")
    hint = model_hint(*((tiers.get(name) or {}).get("delegate") for name in TIER_USE))
    if hint:
        lines.append(hint)
    lines.append("critical areas: " + "; ".join(par.get("critical_areas") or []))
    return lines
