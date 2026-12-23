"""Clean-room review and simplify packets.

The reviewer must not inherit the author's reasoning. A packet carries only:
  - the diff since the run's baseline (as a patch file),
  - the ticket's requirements (the ticket file, verbatim),
  - the settled decisions (what is closed and why the human chose it),
  - on round 2+, the previous report's open items (delta mode),
  - in a discuss round, one `fixed:` or `disputed:` answer line per open item.
It never carries the plan, other author notes, or a claim that tests pass.

Discuss mode: when the author disputes an item of any round, or a delta
reviewer tags an item `(repeat)` (still open after a fix), the author answers
each open item and a new reviewer replies per item, `- [x] D1 - resolved:
<reason>` or `- [ ] D1 - ... not resolved: <reason>`. The reply is the next
numbered report. `accept_review` also refuses it when an item has no reply.

Each packet is bound to the diff's hash. A report is accepted only for a
packet whose diff still matches the working tree, so any edit after the
review makes it stale by construction.

Report format (markdown), checked by `parse_report`:
    packet: <packet id>
    reviewer: <reviewer id, different from the implementer>
    ## Critical - blocks merge
    - [ ] ...            (open)      - [x] ...  (fixed)
    ## Warning - blocks merge
    ## Nit
Both Critical and Warning headings must be present, even when empty, so an
empty report can never be mistaken for a clean one.

The verification packet (`verify` gate) is bound the same way, but its agent
RUNS the change (integration, browser, end-to-end) instead of reading it:
    packet: <packet id>
    verifier: <id, different from the implementer>
    ## Checked                     - [x] <criterion> - how: <what ran, what was seen>
    ## Failed - blocks close       - [ ] <criterion> - <what happened instead>
    ## Not run                     - [ ] <criterion> - why: <reason>
Open Failed items block. Open Not-run items block unless the user accepts
them in their own words. The verifier writes only into its own folder, so
the review of the same diff can run at the same time.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from . import gates, state, util

_SECTION = re.compile(r"^#{2,6}\s+(.*)$", re.MULTILINE)
_OPEN = re.compile(r"^\s*-\s*\[\s\]\s*(.*)$", re.MULTILINE)
_DONE = re.compile(r"^\s*-\s*\[[xX]\]", re.MULTILINE)
_FIELD = re.compile(r"^\s*(packet|reviewer|agent|verifier)\s*:\s*(\S+)\s*$", re.MULTILINE | re.IGNORECASE)


def fields(text: str) -> dict:
    return {k.lower(): v for k, v in _FIELD.findall(text)}


def parse_report(text: str) -> dict:
    sections = _sections(text)

    def find(label):
        for title, body in sections.items():
            if label in title:
                return body
        return None

    out = {"fields": fields(text)}
    for label in ("critical", "warning", "nit"):
        body = find(label)
        out[f"{label}_present"] = body is not None
        out[f"{label}_open"] = [s.strip() for s in _OPEN.findall(body or "")]
        out[f"{label}_done"] = len(_DONE.findall(body or ""))
    return out


def _dir(root: Path, run: dict, sub: str) -> Path:
    d = state.run_dir(root, run["ticket"], run["run_id"]) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ticket_text(root: Path, run: dict) -> str:
    try:
        return (util.home_root(root) / run["ticket_path"]).read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return f"(ticket file {run.get('ticket_path')} could not be read)"


def _decisions_md(run: dict) -> str:
    items = run.get("decisions") or []
    if not items:
        return "_None._"
    return "\n".join(f"- **{d['verdict']}**: {d['item']} - {d['why']}" for d in items)


# --------------------------------------------------------------------------- review

def plan_review_dir(root: Path, run: dict) -> Path:
    return _dir(root, run, "plan-review")


def plan_review_packet(root: Path, cfg: dict, run: dict, plan_file: Path) -> dict:
    """A clean-context plan review by the other provider (the plan-review skill, Part 2)."""
    if run.get("kind") != "code":
        raise state.RunError("the plan review applies to code runs")
    if not plan_file.is_file():
        raise state.RunError(f"plan file not found: {plan_file}")
    d = plan_review_dir(root, run)
    n = len(list(d.glob("packet-*.md"))) + 1
    if n > 2:
        raise state.RunError("the plan review runs once, plus one re-review - show the plan with what is "
                             "still open")
    plan_copy = d / f"plan-{n}.md"
    plan_copy.write_bytes(plan_file.read_bytes())
    ticket_copy = d / "ticket.md"
    ticket_copy.write_text(_ticket_text(root, run) + "\n", encoding="utf-8", newline="\n")
    decisions = d / "decisions.md"
    decisions.write_text(_decisions_md(run) + "\n", encoding="utf-8", newline="\n")
    report = d / f"report-{n}.md"
    previous = d / f"report-{n - 1}.md"
    packet = d / f"packet-{n}.md"
    packet.write_text(f"""# Plan review packet {n}

Read the plan-review skill, Part 2, and follow it{' as a RE-REVIEW' if n > 1 else ''}.
Requirement: {util.posix(ticket_copy)}
Plan: {util.posix(plan_copy)}
Settled decisions: {util.posix(decisions)}
{f'First report: {util.posix(previous)}' + chr(10) if n > 1 else ''}Report path: {util.posix(report)}
""", encoding="utf-8", newline="\n")
    return {"round": n, "packet": util.posix(packet), "report": util.posix(report)}


_VERDICT = re.compile(r"^VERDICT: (CLEAN|FINDINGS)\s*$")


def plan_review_done(root: Path, run: dict) -> tuple[bool, str]:
    """A report of this run whose last non-empty line is a VERDICT, or a recorded skip."""
    if (run.get("plan_review") or {}).get("skipped"):
        return True, f"not run - {run['plan_review']['skipped']}"
    d = state.run_dir(root, run["ticket"], run["run_id"]) / "plan-review"
    for report in sorted(d.glob("report-*.md")) if d.is_dir() else []:
        lines = [x for x in report.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        if lines and _VERDICT.match(lines[-1].strip()):
            return True, f"{lines[-1].strip()} ({report.name})"
    return False, ("no plan review yet - run `atw plan-review-packet --plan-file <plan>` and hand the packet to "
                   "the other provider (plan-review skill), or `atw plan-review-skip --why \"<reason>\"` when no "
                   "other provider is available")


def _require_gates_before_review(root: Path, cfg: dict, run: dict, what: str) -> None:
    report = gates.evaluate_required(root, cfg, run)
    blocking = [n for n in ("plan", "red", "tests", "lint", "deps", "simplify")
                if n in report and report[n]["state"] != "passed"]
    if blocking:
        raise state.RunError(f"{what} refused - these gates must pass first: "
                             + "; ".join(f"{n} ({report[n]['reason']})" for n in blocking))


def _sections(text: str) -> dict:
    out = {}
    matches = list(_SECTION.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[m.group(1).strip().lower()] = text[m.end():end]
    return out


ANGLE_FOCUS = {
    "correctness": "correctness and edge cases, and error handling (checks 2 and 3 of the ticket-audit skill)",
    "intent": "intent: requirement gaps, and whether each test asserts the new behavior (check 1)",
    "integration": "side effects and integration, and population and denominator (checks 4 and 5)",
}


def _pending_roster(run: dict) -> dict | None:
    rounds = run.get("review_rounds") or []
    last = rounds[-1] if rounds else None
    if last and last.get("roster") and not last.get("retired") and \
            ((run.get("gates") or {}).get("audit") or {}).get("state") != "passed":
        return last
    return None


DISCUSS_ASK_AFTER = 5
_REPLY = re.compile(r"^\s*-\s*\[([xX\s])\]\s*`?D(\d+)\b(.*)$", re.MULTILINE)
_RESOLVED = re.compile(r"`?\s*[-:]\s*`?resolved:\s*\S", re.IGNORECASE)
_LABEL = re.compile(r"^((?:Critical|Warning): )D\d+\s*[-:]\s*")
_ANSWER = re.compile(r"^\s*(?:[-*]\s*)?((?:fixed|disputed):\s*\S.*?)\s*$", re.MULTILINE)


def _open_items(rnd: dict) -> list[str]:
    """Open items of a round: its own, or every angle's for an angle round."""
    if rnd.get("roster"):
        return [i for e in rnd["roster"] for i in e.get("open_items") or []]
    return rnd.get("open_items") or []


def _last_answered(rounds: list[dict]) -> dict | None:
    """The last round a reviewer answered; a round whose child failed has no report to build on."""
    return next((r for r in reversed(rounds) if r.get("reviewer")), rounds[-1] if rounds else None)


def _discuss_answers(run: dict, answers_file: Path) -> list[tuple[str, str]]:
    prev = _last_answered(run.get("review_rounds") or [])
    items = _open_items(prev) if prev else []
    if not items:
        raise state.RunError("discuss mode needs an earlier review round with an open item - accept its "
                             "report first (atw accept-review --report <path>)")
    if not answers_file.is_file():
        raise state.RunError(f"answers file not found: {answers_file}")
    answers = _ANSWER.findall(answers_file.read_text(encoding="utf-8", errors="replace"))
    if len(answers) != len(items):
        raise state.RunError(
            f"the answers file needs one `fixed:` or `disputed:` line per open item, in this order "
            f"({len(answers)} found, {len(items)} open):\n  " + "\n  ".join(items))
    # The label of an earlier discuss round goes: this round numbers the items again.
    return [(_LABEL.sub(r"\1", item), answer) for item, answer in zip(items, answers)]


def _unanswered(text: str, parsed: dict, count: int) -> list[str]:
    """Items of a discuss round with no usable reply: resolved with a reason, or open where it blocks."""
    replied = {int(n) for mark, n, rest in _REPLY.findall(text) if mark in "xX" and _RESOLVED.match(rest)}
    for item in parsed["critical_open"] + parsed["warning_open"]:
        m = re.match(r"`?D(\d+)\b", item)
        if m:
            replied.add(int(m.group(1)))
    return [f"D{n}" for n in range(1, count + 1) if n not in replied]


def review_packet(root: Path, cfg: dict, run: dict, whole: bool = False,
                  discuss_file: Path | None = None) -> dict:
    if run.get("kind") != "code":
        raise state.RunError("a clean-room review applies to code runs only")
    if discuss_file is not None and whole:
        raise state.RunError("--discuss and --whole do not go together: a discuss round is a delta round")
    pairs = _discuss_answers(run, discuss_file) if discuss_file is not None else None
    _require_gates_before_review(root, cfg, run, "review")
    from . import parallel
    rounds = run.setdefault("review_rounds", [])
    pending = _pending_roster(run)
    if pending is not None:
        # A whole-diff packet (asked for, or because the mode went off) replaces the roster:
        # a late angle report can never land in the gate after that.
        pending["retired"] = util.now_iso()
    angles = [] if whole or pending is not None or rounds or not parallel.is_on(root, cfg, run) \
        else parallel.angles(cfg)
    n = len(rounds) + 1
    d = _dir(root, run, "reviews")
    patch = gates.diff_text(root, cfg, run)
    sha = util.sha256_bytes(patch.encode("utf-8"))
    packet_id = uuid.uuid4().hex[:12]
    patch_path = d / f"review-{n}.diff.patch"
    packet_path = d / f"review-{n}.packet.md"
    report_path = d / f"review-{n}.report.md"
    patch_path.write_text(patch, encoding="utf-8", newline="\n")

    delta = ""
    if rounds:
        prev = _last_answered(rounds)
        prev_open = [f"D{k} - {item}" for k, (item, _) in enumerate(pairs, 1)] if pairs is not None \
            else _open_items(prev)
        delta = (
            "\n## Delta mode (round {n})\n\n"
            "Review ONLY: (1) whether each open item below is resolved, and (2) the lines that changed "
            "since the previous round (compare with `{prev_patch}`). When an item is still open after the "
            "fix, write it again with `(repeat)` after its location.\n\nOpen items from round {p}:\n{items}\n"
        ).format(n=n, p=prev["round"], prev_patch=util.rel(root, d / f"review-{prev['round']}.diff.patch"),
                 items="\n".join(f"- {i}" for i in prev_open) or "- (none recorded)")
    if pairs is not None:
        answers_path = d / f"review-{n}.discuss.md"
        answers_path.write_text("".join(f"- D{k} - {item}\n  {answer}\n"
                                        for k, (item, answer) in enumerate(pairs, 1)),
                                encoding="utf-8", newline="\n")
        delta += (
            "\n## Discuss round\n\n"
            "The author answered each open item above in `{path}`, with `fixed: <how>` or "
            "`disputed: <why>`. For each item, decide from the code and the answer: "
            "`resolved: <reason>` or `not resolved: <reason>`. A dispute is resolved when the answer shows that the finding does "
            "not hold. Reply to every item by its number: the report is refused when one has no reply. Write "
            "a resolved item as `- [x] D1 - resolved: <reason>`, and an open item as `- [ ] D1 - <location and "
            "problem> - not resolved: <reason>` under its Critical or Warning heading. Also check the lines that changed "
            "since the previous round, and add any new Critical or Warning item as open.\n"
        ).format(path=util.rel(root, answers_path))

    if angles:
        return _angle_roster(root, cfg, run, n, d, patch_path, sha, angles)

    body = f"""packet: {packet_id}
ticket: {run['ticket']}
run: {run['run_id']}
round: {n}
implementer: {run.get('actor')}
diff_sha256: {sha}
patch: {util.rel(root, patch_path)}
report: {util.rel(root, report_path)}

# Clean-room review packet

You are reviewing a change you did not write. Use only this packet, the patch
file, and the repository itself. Do not ask for, or read, the author's plan or
reasoning. Follow the ticket-audit skill for the five checks and the report format.

## Requirements (ticket, verbatim)

{_ticket_text(root, run)}

## Settled decisions (do not re-raise)

The user made these decisions after the ticket was written. Where one changes the ticket's
wording, the decision is the requirement: a change that follows it is not a finding.

{_decisions_md(run)}
{delta}
## Report

Write the report to `{util.rel(root, report_path)}`. Its first lines must be:

    packet: {packet_id}
    reviewer: <your reviewer id - not "{run.get('actor')}">

and it must contain `## Critical - blocks merge`, `## Warning - blocks merge`
and `## Nit` headings (keep a heading even when it has no items), with each
finding as a `- [ ]` checkbox.
"""
    packet_path.write_text(body, encoding="utf-8", newline="\n")
    rounds.append({"round": n, "packet_id": packet_id, "diff_sha": sha, "created_at": util.now_iso(),
                   "packet": util.rel(root, packet_path), "report": util.rel(root, report_path),
                   **({"discuss": True, "discuss_items": len(pairs)} if pairs is not None else {})})
    state.save(root, run)
    return {"round": n, "packet_id": packet_id, "packet": util.rel(root, packet_path),
            "report": util.rel(root, report_path), "patch": util.rel(root, patch_path), "diff_sha": sha,
            **({"discuss": pairs} if pairs is not None else {})}


def accept_review(root: Path, cfg: dict, run: dict, report_path: Path,
                  override_items: str | None = None, user_approval: str | None = None) -> dict:
    if not report_path.is_file():
        raise state.RunError(f"report not found: {report_path}")
    text = report_path.read_text(encoding="utf-8", errors="replace")
    parsed = parse_report(text)
    pid = parsed["fields"].get("packet")
    angle = _roster_entry(run, pid)
    if angle and angle[0].get("retired"):
        raise state.RunError("this angle packet's round was replaced by a whole-diff review - its report no "
                             "longer counts")
    rnd = angle[0] if angle else next((r for r in run.get("review_rounds") or [] if r["packet_id"] == pid), None)
    if not rnd:
        raise state.RunError("the report's `packet:` line does not match any packet of this run")
    reviewer = parsed["fields"].get("reviewer")
    if not reviewer or reviewer == run.get("actor"):
        raise state.RunError("the report needs a `reviewer:` line naming a reviewer other than the implementer")
    if not (parsed["critical_present"] and parsed["warning_present"]):
        raise state.RunError("the report must keep both the Critical and the Warning headings - "
                             "an unreadable report is never treated as clean")
    if rnd["diff_sha"] != gates.diff_sha(root, cfg, run):
        raise state.RunError("the diff changed after this packet was made - run `atw review-packet` again")
    if rnd.get("discuss") and not rnd.get("discuss_items"):
        raise state.RunError("this discuss packet has no numbered items (an earlier version made it) - run "
                             "`atw review-packet --discuss <file>` again")
    unanswered = _unanswered(text, parsed, rnd.get("discuss_items") or 0)
    if unanswered:
        raise state.RunError(
            f"the discuss report has no reply for {', '.join(unanswered)} - each item needs `- [x] D1 - resolved: "
            "<reason>`, or an open `- [ ] D1 - ... not resolved: <reason>` under Critical or Warning. Do not "
            "write the reply yourself: run the same `atw review-packet --discuss <file>` with a new reviewer")
    open_items = [f"Critical: {i}" for i in parsed["critical_open"]] + [f"Warning: {i}" for i in parsed["warning_open"]]
    (angle[1] if angle else rnd)["open_items"] = open_items
    rnd["reviewer"] = reviewer
    evidence = {"report": util.rel(root, report_path), "packet_id": pid, "round": rnd["round"],
                "reviewer": reviewer, "diff_sha": rnd["diff_sha"], "nit_open": len(parsed["nit_open"])}
    if open_items and parsed["critical_open"]:
        override_items = None  # a Critical item is never overridable
    if open_items and not (override_items and user_approval):
        run.setdefault("gates", {})["audit"] = {"state": "failed", "by": "script", "ts": util.now_iso(),
                                                "reason": f"{len(open_items)} open blocking item(s)",
                                                "evidence": evidence}
        state.save(root, run)
        raise state.RunError(_next_after_open(run, rnd, open_items))
    if angle:
        entry = angle[1]
        entry["accepted"] = {"reviewer": reviewer, "report": util.rel(root, report_path), "ts": util.now_iso(),
                             "nit_open": len(parsed["nit_open"]), **({"override": override_items} if open_items else {})}
        if open_items:
            evidence["override"] = {"items": override_items, "user_approval": user_approval}
            state.append_decision(run, override_items, "accepted-tradeoff", f"user approved: {user_approval}")
        res = _record_roster(root, run, rnd)
        return {"reason": f"angle {entry['angle']} accepted - {res['reason']}", **evidence}
    reason = f"clean per review round {rnd['round']} ({len(parsed['nit_open'])} nit open)"
    if open_items:
        reason = f"open Warning(s) accepted by the user: {override_items}"
        evidence["override"] = {"items": override_items, "user_approval": user_approval}
        state.append_decision(run, override_items, "accepted-tradeoff", f"user approved: {user_approval}")
    run.setdefault("gates", {})["audit"] = {"state": "passed", "by": "script", "ts": util.now_iso(),
                                            "reason": reason, "evidence": evidence}
    state.save(root, run)
    return {"reason": reason, **evidence}


def _next_after_open(run: dict, rnd: dict, open_items: list[str]) -> str:
    """The next step after a report with open items: a fix, a discuss round, or the user."""
    items = "\n  " + "\n  ".join(open_items)
    # Only discuss rounds that a reviewer answered count; a failed child is not a round.
    discussed = sum(1 for r in run.get("review_rounds") or [] if r.get("discuss") and r.get("reviewer"))
    if discussed >= DISCUSS_ASK_AFTER:
        return (f"review has open blocking items after {discussed} discuss rounds - report them, and ask the "
                f"user how to continue:{items}")
    order = "the items of every angle, in packet order" if rnd.get("roster") else "in this order"
    discuss = (f"write one `fixed: <how>` or `disputed: <why>` line per open item ({order}) to a file under "
               ".atw/tmp/, then: atw review-packet --discuss <file>")
    check = ("check each one against the code and fix the correct ones. Do not change the code for an item that "
             "is wrong: dispute it")
    if rnd.get("discuss") or any("(repeat)" in i for i in open_items):
        return (f"review has open blocking items - discuss mode: {check}. Then {discuss} (discuss rounds so far: "
                f"{discussed} of {DISCUSS_ASK_AFTER}):{items}")
    return (f"review has open blocking items - {check}. With no dispute, make a new packet. With a dispute, "
            f"{discuss}:{items}")


def audit_next(run: dict) -> str | None:
    """For `status` and the Stop hook: the next step after the last answered round failed."""
    if ((run.get("gates") or {}).get("audit") or {}).get("state") != "failed":
        return None
    rounds = run.get("review_rounds") or []
    rnd = rounds[-1] if rounds else None
    items = _open_items(rnd) if rnd and rnd.get("reviewer") else []
    return _next_after_open(run, rnd, items) if items else None


def _angle_roster(root: Path, cfg: dict, run: dict, n: int, d: Path, patch_path: Path, sha: str,
                  angles: list[str]) -> dict:
    """Round 1 in parallel mode: one packet per angle on the same frozen patch."""
    roster = []
    for angle in angles:
        packet_id = uuid.uuid4().hex[:12]
        packet_path = d / f"review-{n}.{angle}.packet.md"
        report_path = d / f"review-{n}.{angle}.report.md"
        focus = ANGLE_FOCUS.get(angle, angle)
        body = f"""packet: {packet_id}
ticket: {run['ticket']}
run: {run['run_id']}
round: {n}
angle: {angle}
implementer: {run.get('actor')}
diff_sha256: {sha}
patch: {util.rel(root, patch_path)}
report: {util.rel(root, report_path)}

# Clean-room review packet - Angle: {angle}

You are one of {len(angles)} reviewers of a change you did not write; each reviews the same
patch from one angle. Yours: {focus}. Report only findings from this angle. Use only this
packet, the patch file, and the repository itself. Do not ask for, or read, the author's plan
or reasoning. Follow the ticket-audit skill for the checks and the report format.

## Requirements (ticket, verbatim)

{_ticket_text(root, run)}

## Settled decisions (do not re-raise)

The user made these decisions after the ticket was written. Where one changes the ticket's
wording, the decision is the requirement: a change that follows it is not a finding.

{_decisions_md(run)}

## Report

Write the report to `{util.rel(root, report_path)}`. Its first lines must be:

    packet: {packet_id}
    reviewer: <your reviewer id - not "{run.get('actor')}">

and it must contain `## Critical - blocks merge`, `## Warning - blocks merge`
and `## Nit` headings (keep a heading even when it has no items), with each
finding as a `- [ ]` checkbox.
"""
        packet_path.write_text(body, encoding="utf-8", newline="\n")
        roster.append({"angle": angle, "packet_id": packet_id, "packet": util.rel(root, packet_path),
                       "report": util.rel(root, report_path), "accepted": None, "missing": None})
    run.setdefault("review_rounds", []).append({
        "round": n, "packet_id": None, "diff_sha": sha, "created_at": util.now_iso(), "roster": roster,
        "packet": None, "report": None})
    state.save(root, run)
    return {"round": n, "angles": roster, "patch": util.rel(root, patch_path), "diff_sha": sha}


def _roster_entry(run: dict, packet_id: str | None) -> tuple[dict, dict] | None:
    for rnd in run.get("review_rounds") or []:
        for entry in rnd.get("roster") or []:
            if packet_id and entry["packet_id"] == packet_id:
                return rnd, entry
    return None


def _roster_complete(run: dict, rnd: dict) -> tuple[bool, str]:
    """Claude route: every angle accepted, or at least two accepted and the rest missing.
    Codex and other hosts: every angle accepted (adopted from the backend's two routes)."""
    roster = rnd["roster"]
    accepted = [e["angle"] for e in roster if e.get("accepted")]
    missing = [e["angle"] for e in roster if e.get("missing")]
    waiting = [e["angle"] for e in roster if not e.get("accepted") and not e.get("missing")]
    if not waiting and (not missing or (run.get("host") == "claude" and len(accepted) >= 2)):
        return True, (f"round {rnd['round']}: angles accepted: {', '.join(accepted)}"
                      + (f"; missing: {', '.join(missing)}" if missing else ""))
    return False, f"round {rnd['round']}: {len(accepted)}/{len(roster)} angles accepted; waiting for: " \
                  f"{', '.join(waiting) or '-'}"


def _record_roster(root: Path, run: dict, rnd: dict) -> dict:
    done, reason = _roster_complete(run, rnd)
    if done:
        run.setdefault("gates", {})["audit"] = {
            "state": "passed", "by": "script", "ts": util.now_iso(), "reason": f"clean per {reason}",
            "evidence": {"round": rnd["round"], "diff_sha": rnd["diff_sha"],
                         "angles": [{k: e[k] for k in ("angle", "packet_id", "accepted", "missing")}
                                    for e in rnd["roster"]]}}
    else:
        run.setdefault("gates", {})["audit"] = {"state": "pending", "by": "script", "ts": util.now_iso(),
                                                "reason": reason}
    state.save(root, run)
    return {"reason": reason, "done": done}


def accept_missing(root: Path, cfg: dict, run: dict, angle: str, why: str) -> dict:
    """An angle of the pending roster has no report (the child failed or timed out). Allowed
    only on the Claude route, only when its report is absent or has no open item."""
    rnd = _pending_roster(run)
    if rnd is None:
        raise state.RunError("no pending angle review round")
    entry = next((e for e in rnd["roster"] if e["angle"] == angle), None)
    if entry is None:
        raise state.RunError(f"angle '{angle}' is not in the roster ({', '.join(e['angle'] for e in rnd['roster'])})")
    if entry.get("accepted"):
        raise state.RunError(f"angle '{angle}' already has an accepted report")
    if run.get("host") != "claude":
        raise state.RunError("this host needs every angle accepted; for a failed angle, make one whole-diff "
                             "packet instead (atw review-packet --whole)")
    report = util.home_root(root) / entry["report"] if not Path(entry["report"]).is_absolute() else Path(entry["report"])
    if report.exists():
        try:
            parsed = parse_report(report.read_text(encoding="utf-8"))
        except Exception:
            raise state.RunError(f"cannot read {entry['report']} now - try again later; never edit a report")
        if parsed["critical_open"] or parsed["warning_open"] or parsed["nit_open"]:
            raise state.RunError(f"{entry['report']} has an open item: the reviewer found something, so the "
                                 "angle cannot be marked missing. Ask the user how to continue.")
    if not why:
        raise state.RunError("--missing needs --why")
    entry["missing"] = {"why": why, "ts": util.now_iso()}
    return _record_roster(root, run, rnd)


# --------------------------------------------------------------------------- simplify

def simplify_packet(root: Path, cfg: dict, run: dict) -> dict:
    if run.get("kind") != "code":
        raise state.RunError("simplify applies to code runs only")
    rounds = run.setdefault("simplify_rounds", [])
    n = len(rounds) + 1
    d = _dir(root, run, "simplify")
    patch = gates.diff_text(root, cfg, run)
    packet_id = uuid.uuid4().hex[:12]
    patch_path = d / f"simplify-{n}.diff.patch"
    packet_path = d / f"simplify-{n}.packet.md"
    report_path = d / f"simplify-{n}.report.md"
    patch_path.write_text(patch, encoding="utf-8", newline="\n")
    packet_path.write_text(f"""packet: {packet_id}
ticket: {run['ticket']}
run: {run['run_id']}
implementer: {run.get('actor')}
patch: {util.rel(root, patch_path)}
report: {util.rel(root, report_path)}

# Simplify packet

Read the patch and propose simplifications that keep behavior identical: less
code, fewer abstractions, clearer names, reuse of existing helpers. Do not
propose new features. Write `{util.rel(root, report_path)}` starting with

    packet: {packet_id}
    agent: <your id - not "{run.get('actor')}">

then `## Recommendations` with one `- [ ] R<n>: <location> - <proposal> - <why behavior is preserved>`
per item (or the line `- none`). The implementer then ticks each box and
appends `applied` or `declined: <reason>`.
""", encoding="utf-8", newline="\n")
    rounds.append({"round": n, "packet_id": packet_id, "report": util.rel(root, report_path)})
    state.save(root, run)
    return {"round": n, "packet_id": packet_id, "packet": util.rel(root, packet_path),
            "report": util.rel(root, report_path)}


def accept_simplify(root: Path, run: dict, report_path: Path) -> dict:
    if not report_path.is_file():
        raise state.RunError(f"report not found: {report_path}")
    text = report_path.read_text(encoding="utf-8", errors="replace")
    f = fields(text)
    rnd = next((r for r in run.get("simplify_rounds") or [] if r["packet_id"] == f.get("packet")), None)
    if not rnd:
        raise state.RunError("the report's `packet:` line does not match any simplify packet of this run")
    if not f.get("agent") or f["agent"] == run.get("actor"):
        raise state.RunError("the report needs an `agent:` line naming a simplifier other than the implementer")
    if not re.search(r"^#{2,6}\s+Recommendations", text, re.MULTILINE | re.IGNORECASE):
        raise state.RunError("the report needs a `## Recommendations` section")
    open_items = _OPEN.findall(text)
    if open_items:
        raise state.RunError("every recommendation needs a decision - tick it and add `applied` or "
                             "`declined: <reason>`:\n  " + "\n  ".join(open_items))
    run.setdefault("gates", {})["simplify"] = {
        "state": "passed", "by": "script", "ts": util.now_iso(),
        "reason": f"simplify round {rnd['round']} dispositioned",
        "evidence": {"report": util.rel(root, report_path), "packet_id": rnd["packet_id"], "agent": f["agent"]}}
    state.save(root, run)
    return run["gates"]["simplify"]


# --------------------------------------------------------------------------- verify

NO_CHECK = ("_No realistic check is configured for this project._ Look for one the repository already "
            "has (a skill, an e2e or integration script, a documented way to run the app) and use it. If "
            "there is none, or it cannot run here, put every criterion under `## Not run` with the reason. "
            "The user decides whether that is acceptable.")


def verify_packet(root: Path, cfg: dict, run: dict) -> dict:
    if run.get("kind") != "code":
        raise state.RunError("realistic verification applies to code runs only")
    _require_gates_before_review(root, cfg, run, "verification")
    rounds = run.setdefault("verify_rounds", [])
    n = len(rounds) + 1
    d = _dir(root, run, "verify")
    out_dir = util.rel(root, _dir(root, run, f"verify/verify-{n}"))
    sha = gates.diff_sha(root, cfg, run)
    packet_id = uuid.uuid4().hex[:12]
    packet_path = d / f"verify-{n}.packet.md"
    report_path = util.rel(root, d / f"verify-{n}.report.md")
    how = ((cfg.get("verify") or {}).get("how") or "").strip() or NO_CHECK
    packet_path.write_text(f"""packet: {packet_id}
ticket: {run['ticket']}
run: {run['run_id']}
round: {n}
implementer: {run.get('actor')}
diff_sha256: {sha}
artifacts: {out_dir}
report: {report_path}

# Realistic verification packet

Unit tests and a static review cover this change already. Your job is different: run the changed
behavior **for real**, the way a user or a calling system meets it (integration, browser,
end-to-end, whatever this project has), and report what you saw for each acceptance criterion.
You did not write this change. Do not read or ask for the author's plan or reasoning.

## How this project checks a change for real

{how}

## Rules

- You share the author's checkout. Do not edit, create or delete project files, and never change
  the code to make a check pass: report the failure instead.
- Write screenshots, traces, logs and any other output only under `{out_dir}/`. A file left
  anywhere else changes the diff and invalidates the code review that runs at the same time.
- Do not run `atw` or anything under `.atw/core/`. Do not start sub-agents.
- Stop every server and browser you start before you finish.
- Never copy secrets, tokens or credentials into the report.

## Requirements (ticket, verbatim)

{_ticket_text(root, run)}

## Settled decisions (they override the ticket's wording)

The user made these decisions after the ticket was written. Where one changes what the ticket
says (for example the ticket asks for a new page and a decision says a modal), check the
change against the decision, not the ticket's words. Behavior that follows a decision is
never a failure; name the decision in that line of the report.

{_decisions_md(run)}

## Report

Every acceptance criterion gets exactly one line, in one of the three sections below. Write
`{report_path}` as your last action. Its first lines must be:

    packet: {packet_id}
    verifier: <your id - not "{run.get('actor')}">

then these three headings, kept even when empty:

    ## Checked
    - [x] <criterion> - how: <what you ran and what you saw; name the artifact file>
    ## Failed - blocks close
    - [ ] <criterion> - <what happened instead>
    ## Not run
    - [ ] <criterion> - why: <why it could not be checked for real>
""", encoding="utf-8", newline="\n")
    rounds.append({"round": n, "packet_id": packet_id, "diff_sha": sha, "created_at": util.now_iso(),
                   "review_rounds": len(run.get("review_rounds") or []),
                   "packet": util.rel(root, packet_path), "report": report_path})
    state.save(root, run)
    return {"round": n, "packet_id": packet_id, "packet": util.rel(root, packet_path),
            "report": report_path, "artifacts": out_dir}


def accept_verify(root: Path, cfg: dict, run: dict, report_path: Path, user_approval: str | None = None) -> dict:
    if not report_path.is_file():
        raise state.RunError(f"report not found: {report_path}")
    text = report_path.read_text(encoding="utf-8", errors="replace")
    f = fields(text)
    rnd = next((r for r in run.get("verify_rounds") or [] if r["packet_id"] == f.get("packet")), None)
    if not rnd:
        raise state.RunError("the report's `packet:` line does not match any verification packet of this run")
    verifier = f.get("verifier")
    if not verifier or verifier == run.get("actor"):
        raise state.RunError("the report needs a `verifier:` line naming an agent other than the implementer")
    sections = _sections(text)

    def section(label):
        return next((body for title, body in sections.items() if title.startswith(label)), None)

    checked, failed, not_run = section("checked"), section("failed"), section("not run")
    if checked is None or failed is None or not_run is None:
        raise state.RunError("the report must keep the `## Checked`, `## Failed - blocks close` and `## Not run` "
                             "headings - an unreadable report is never treated as clean")
    if rnd["diff_sha"] != gates.diff_sha(root, cfg, run):
        raise state.RunError("the diff changed after this verification packet was made - "
                             "run `atw verify-packet` again")
    failed_open = [i.strip() for i in _OPEN.findall(failed)]
    not_run_open = [i.strip() for i in _OPEN.findall(not_run)]
    n_checked = len(_DONE.findall(checked))
    evidence = {"report": util.rel(root, report_path), "packet_id": rnd["packet_id"], "round": rnd["round"],
                "verifier": verifier, "diff_sha": rnd["diff_sha"], "review_rounds": rnd["review_rounds"],
                "checked": n_checked}
    unrun = bool(not_run_open) or not n_checked

    def refuse(reason: str, message: str):
        run.setdefault("gates", {})["verify"] = {"state": "failed", "by": "script", "ts": util.now_iso(),
                                                 "reason": reason, "evidence": evidence}
        state.save(root, run)
        raise state.RunError(message)

    if failed_open:
        refuse(f"{len(failed_open)} criterion line(s) failed",
               "the realistic check failed - fix it, then make a new packet:\n  " + "\n  ".join(failed_open))
    if unrun and not user_approval:
        refuse("not run for real", "nothing or not everything was run for real. Ask the user; if they accept "
               "it, re-run with --user-approved \"<their words>\":\n  "
               + "\n  ".join(not_run_open or ["(no line under ## Checked)"]))
    reason = f"realistic check round {rnd['round']}: {n_checked} criterion line(s) checked"
    if unrun:
        reason += f", {len(not_run_open)} not run (accepted by the user)"
        evidence.update(not_run=not_run_open, user_approval=user_approval)
        state.append_decision(run, "not run for real: " + "; ".join(not_run_open or ["(nothing checked)"]),
                              "accepted-tradeoff", f"user approved: {user_approval}")
    run.setdefault("gates", {})["verify"] = {"state": "passed", "by": "script", "ts": util.now_iso(),
                                             "reason": reason, "evidence": evidence}
    state.save(root, run)
    return {"reason": reason, **evidence}
