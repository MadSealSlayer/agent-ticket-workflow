"""Parallel mode (on by default, `parallel.default` in config): a switch for
all work or one run, a plan review before a code plan is approved, and a
three-angle first review round. Mode off is the 0.3.x flow."""
from __future__ import annotations

import json
import re

from _helpers import Project, python_config

from atwlib import config, state

PROOF = "tests/test_sub.py::test_sub"
TEST_SUB = ("import sys, pathlib\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))\n\n"
            "def test_sub():\n    from calc import sub\n    assert sub(5, 3) == 2\n")
CLEAN = "## Critical - blocks merge\n\n## Warning - blocks merge\n\n## Nit\n"
OPEN = "## Critical - blocks merge\n\n## Warning - blocks merge\n- [ ] off by one\n\n## Nit\n"
T3 = {"T3CODE_THREAD_ID": "thread-1"}


def on_config() -> dict:
    cfg = python_config()
    cfg["parallel"] = {"default": "on"}
    return cfg


class Switch(Project):
    config = on_config()

    def status(self, *extra) -> str:
        return self.ok("parallel", "status", *extra).strip()

    def test_default_on_global_off_and_back(self):
        self.assertEqual(self.status(), "on")
        self.ok("parallel", "off")
        self.assertEqual(self.status(), "off")
        self.ok("parallel", "on")
        self.assertEqual(self.status(), "on")

    def test_one_run_off_leaves_the_rest_on_and_a_new_run_is_on_again(self):
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated"))
        self.ok("parallel", "off", "--run", ref)
        self.assertEqual(self.status("--run", ref), "off")
        self.assertEqual(self.status(), "on")
        ref2 = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--force"))
        self.assertEqual(self.status("--run", ref2), "on")

    def test_config_default_off(self):
        cfg = on_config()
        cfg["parallel"]["default"] = "off"
        self.write_config(cfg)
        self.assertEqual(self.status(), "off")
        self.ok("parallel", "on")
        self.assertEqual(self.status(), "on")


class ModelTiers(Project):
    """Claude children get a model by tier (light, standard, critical), set
    explicitly at each dispatch, never inherited from the main session."""
    config = on_config()

    def test_tiers_prints_each_tier_its_models_and_the_critical_areas(self):
        out = self.ok("parallel", "tiers")
        lines = out.strip().splitlines()
        self.assertTrue(lines[0].startswith("light"), out)
        self.assertIn("haiku", lines[0])
        self.assertIn("claude-haiku-*", lines[0])
        self.assertTrue(lines[1].startswith("standard") and "sonnet" in lines[1], out)
        self.assertTrue(lines[2].startswith("critical") and "claude-opus-*" in lines[2], out)
        self.assertIn("orchestrator_capabilities", lines[3])  # a pattern comes with how to resolve it
        self.assertIn("highest version number", lines[3])
        self.assertIn("critical areas: auth and permissions", out)

    def test_a_project_can_change_one_tier_and_the_critical_areas(self):
        cfg = on_config()
        cfg["parallel"]["tiers"] = {"standard": {"agent": "opus", "delegate": "claude-opus-5-5"}}
        cfg["parallel"]["critical_areas"] = ["ranking"]
        self.write_config(cfg)
        lines = self.ok("parallel", "tiers").strip().splitlines()
        self.assertIn("claude-opus-5-5", lines[1])
        self.assertIn("claude-haiku-*", lines[0])
        self.assertEqual(lines[-1], "critical areas: ranking")

    def test_a_config_with_full_ids_stays_valid_and_gets_no_pattern_hint(self):
        cfg = on_config()
        cfg["parallel"]["tiers"] = {t: {"delegate": f"claude-{m}-5-5"} for t, m in
                                    (("light", "haiku"), ("standard", "sonnet"), ("critical", "opus"))}
        self.write_config(cfg)
        self.assertEqual(config.validate(config.load(self.root)), [])
        out = self.ok("parallel", "tiers")
        self.assertIn("claude-opus-5-5", out)
        self.assertNotIn("orchestrator_capabilities", out)

    def test_the_plan_review_packet_says_how_to_resolve_a_pattern(self):
        self.write("plan.md", "# Plan\nAdd sub.\n")
        for host, resolves in (("codex", True), ("claude", False)):  # Codex authors get a Claude reviewer
            ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", host,
                                       "--force"))
            out = self.ok("plan-review-packet", "--run", ref, "--plan-file", "plan.md")
            self.assertEqual("orchestrator_capabilities" in out, resolves, out)

    def test_the_plan_review_packet_works_without_a_named_reviewer(self):
        cfg = on_config()
        cfg["parallel"]["reviewers"] = {"codex": None}
        self.write_config(cfg)
        self.write("plan.md", "# Plan\nAdd sub.\n")
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", "codex"))
        self.assertIn("an agent of the other provider",
                      self.ok("plan-review-packet", "--run", ref, "--plan-file", "plan.md"))

    def test_tiers_are_validated(self):
        base = config.load(self.root)
        self.assertEqual(config.validate(base), [])
        par = base["parallel"]
        for bad in ({**par, "tiers": {**par["tiers"], "light": {"agent": "", "delegate": "x"}}},
                    {**par, "tiers": {k: v for k, v in par["tiers"].items() if k != "critical"}},
                    {**par, "tiers": "haiku"},
                    {**par, "critical_areas": "auth"}):
            errs = config.validate({**base, "parallel": bad})
            self.assertTrue(any(e.startswith("parallel.") for e in errs), (bad, errs))


class PlanReview(Project):
    config = on_config()

    def setUp(self):
        super().setUp()
        self.ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated"))
        self.write("plan.md", "# Plan\nAdd sub.\n")

    def plan(self, **kw):
        return self.atw("plan", "--run", self.ref, "--files", "src/calc.py", "--plan-file", "plan.md",
                        "--approval", "yes", **kw)

    def review(self, verdict: str = "VERDICT: CLEAN") -> str:
        out = self.ok("plan-review-packet", "--run", self.ref, "--plan-file", "plan.md")
        report = re.search(r"report: (\S+)", out).group(1)
        self.write(report, f"## Critical\n\n## Important\n\n## Minor\n\n{verdict}\n")
        return report

    def test_plan_needs_a_review_or_a_recorded_skip(self):
        r = self.plan()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("plan review", r.stdout + r.stderr)
        self.review()
        self.assertEqual(self.plan().returncode, 0)

    def test_report_without_a_verdict_does_not_count(self):
        self.review(verdict="looks fine")
        self.assertNotEqual(self.plan().returncode, 0)

    def test_findings_verdict_counts(self):
        self.review(verdict="VERDICT: FINDINGS")
        self.assertEqual(self.plan().returncode, 0)

    def test_skip_with_reason(self):
        self.ok("plan-review-skip", "--run", self.ref, "--why", "no other provider outside T3 Code")
        self.assertEqual(self.plan().returncode, 0)

    def test_mode_off_needs_no_review(self):
        self.ok("parallel", "off", "--run", self.ref)
        self.assertEqual(self.plan().returncode, 0)

    def test_t3_plan_question_is_denied_until_the_review_is_done(self):
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", "claude",
                                   "--force", env=T3))
        self.ref = ref
        q = {"questions": [{"question": "Ship?", "header": "Plan", "options": []}]}
        payload = json.dumps({"session_id": "s1", "cwd": str(self.root), "tool_use_id": "t1",
                              "tool_name": "AskUserQuestion", "tool_input": q})
        out = self.ok("hook", "planproposed", stdin=payload, env=T3)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(state.proposed_path(self.root, state.checkout_key(self.root)).exists())
        self.review()
        self.assertEqual(self.ok("hook", "planproposed", stdin=payload, env=T3).strip(), "")
        self.assertTrue(state.proposed_path(self.root, state.checkout_key(self.root)).exists())


class AngleReview(Project):
    config = on_config()

    def ready(self, host: str = "other") -> str:
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", host))
        self.ok("plan-review-skip", "--run", ref, "--why", "test")
        if host == "claude":
            self.ok("parallel", "off", "--run", ref)  # plan via --no-plan-mode below needs no review
            self.ok("plan", "--run", ref, "--files", "src/calc.py,tests/test_sub.py", "--no-plan-mode",
                    "--why", "test")
            self.ok("parallel", "on", "--run", ref)
        else:
            self.write("plan.md", "x")
            self.ok("plan", "--run", ref, "--files", "src/calc.py,tests/test_sub.py", "--plan-file", "plan.md",
                    "--approval", "yes")
        self.write("src/calc.py", "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return None\n")
        self.write("tests/test_sub.py", TEST_SUB)
        self.ok("red", "--run", ref, "--test", PROOF)
        self.write("src/calc.py", "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n")
        return ref

    def packets(self, out: str) -> dict:
        return dict(re.findall(r"^\s*(\w+) packet: (\S+)", out, re.M))

    def report(self, packet_path: str, body: str) -> str:
        packet = (self.root / packet_path).read_text(encoding="utf-8")
        pid = re.search(r"^packet: (\w+)", packet, re.M).group(1)
        report = re.search(r"^report: (\S+)", packet, re.M).group(1)
        self.write(report, f"packet: {pid}\nreviewer: r-{pid}\n\n{body}")
        return report

    def audit(self, ref: str) -> str:
        return json.loads(self.atw("status", "--run", ref, "--json").stdout)["gates"]["audit"]["state"]

    def test_round_one_is_three_angles_and_all_accepted_passes(self):
        ref = self.ready()
        packets = self.packets(self.ok("review-packet", "--run", ref))
        self.assertEqual(sorted(packets), ["correctness", "integration", "intent"])
        self.assertIn("Angle: intent", (self.root / packets["intent"]).read_text(encoding="utf-8"))
        for angle in ("correctness", "intent"):
            self.ok("accept-review", "--run", ref, "--report", self.report(packets[angle], CLEAN))
            self.assertEqual(self.audit(ref), "pending")
        self.ok("accept-review", "--run", ref, "--report", self.report(packets["integration"], CLEAN))
        self.assertEqual(self.audit(ref), "passed")

    def test_claude_route_two_angles_and_a_missing_one_passes(self):
        ref = self.ready(host="claude")
        packets = self.packets(self.ok("review-packet", "--run", ref))
        for angle in ("correctness", "intent"):
            self.ok("accept-review", "--run", ref, "--report", self.report(packets[angle], CLEAN))
        self.ok("accept-review", "--run", ref, "--missing", "integration", "--why", "child timed out")
        self.assertEqual(self.audit(ref), "passed")

    def test_codex_route_needs_every_angle(self):
        ref = self.ready(host="codex")
        packets = self.packets(self.ok("review-packet", "--run", ref))
        for angle in ("correctness", "intent"):
            self.ok("accept-review", "--run", ref, "--report", self.report(packets[angle], CLEAN))
        self.refused("accept-review", "--run", ref, "--missing", "integration", "--why", "x",
                     contains="every angle")
        self.assertEqual(self.audit(ref), "pending")

    def test_missing_is_refused_for_a_report_with_an_open_item(self):
        ref = self.ready(host="claude")
        packets = self.packets(self.ok("review-packet", "--run", ref))
        self.report(packets["integration"], OPEN)
        self.refused("accept-review", "--run", ref, "--missing", "integration", "--why", "x",
                     contains="open item")

    def test_whole_diff_packet_retires_the_roster(self):
        ref = self.ready()
        packets = self.packets(self.ok("review-packet", "--run", ref))
        late = self.report(packets["correctness"], CLEAN)
        out = self.ok("review-packet", "--run", ref, "--whole")
        self.assertNotIn("correctness packet", out)
        self.refused("accept-review", "--run", ref, "--report", late, contains="replaced")

    def test_mode_off_makes_one_whole_diff_packet(self):
        ref = self.ready()
        self.ok("parallel", "off", "--run", ref)
        out = self.ok("review-packet", "--run", ref)
        self.assertEqual(self.packets(out), {})
        packet = re.search(r"packet: (\S+)", out).group(1)
        self.ok("accept-review", "--run", ref, "--report", self.report(packet, CLEAN))
        self.assertEqual(self.audit(ref), "passed")
