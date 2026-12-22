"""Review discuss mode: a finding that is disputed or comes back after a fix is discussed, not re-fixed blindly."""
from __future__ import annotations

import json
import re
import unittest

from _helpers import Project, python_config

CLEAN = "## Critical - blocks merge\n\n## Warning - blocks merge\n\n## Nit\n"
SUB_WRONG = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return b - a\n"


def open_report(*items: str) -> str:
    return "## Critical - blocks merge\n\n## Warning - blocks merge\n" + \
        "".join(f"- [ ] {i}\n" for i in items) + "\n## Nit\n"


class Discuss(Project):

    def ready(self) -> str:
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated"))
        self.write("plan.md", "x")
        self.ok("plan", "--run", ref, "--files", "src/calc.py", "--plan-file", "plan.md", "--approval", "yes")
        self.ok("red", "--run", ref, "--none", "--why", "test")
        self.write("src/calc.py", SUB_WRONG)
        return ref

    def packet(self, *args: str) -> str:
        return re.search(r"packet: (\S+)", self.ok("review-packet", *args)).group(1)

    def report(self, packet_path: str, body: str) -> str:
        packet = (self.root / packet_path).read_text(encoding="utf-8")
        pid = re.search(r"^packet: (\w+)", packet, re.M).group(1)
        report = re.search(r"^report: (\S+)", packet, re.M).group(1)
        self.write(report, f"packet: {pid}\nreviewer: r-{pid}\n\n{body}")
        return report

    def fail_round(self, ref: str, *items: str, packet_args: tuple = ()) -> str:
        packet = self.packet("--run", ref, *packet_args)
        return self.refused("accept-review", "--run", ref, "--report", self.report(packet, open_report(*items)),
                            contains="open blocking")

    def audit(self, ref: str) -> str:
        return json.loads(self.atw("status", "--run", ref, "--json").stdout)["gates"]["audit"]["state"]

    def test_delta_packet_asks_for_the_repeat_tag(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        delta = (self.root / self.packet("--run", ref)).read_text(encoding="utf-8")
        self.assertIn("(repeat)", delta)

    def test_a_plain_open_item_asks_for_a_fix_or_a_dispute(self):
        ref = self.ready()
        out = self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.assertIn("fix the correct ones", out)
        self.assertIn("`disputed: <why>`", out)
        self.assertIn("review-packet --discuss", out)
        self.assertNotIn("discuss rounds so far", out)

    def test_a_repeat_switches_to_discuss_mode(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        out = self.fail_round(ref, "`src/calc.py:5` (repeat) - wrong sign")
        self.assertIn("discuss mode", out)
        self.assertIn("review-packet --discuss", out)

    def test_status_and_stop_hook_keep_discuss_mode(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.assertIn("With no dispute, make a new packet", self.atw("status", "--run", ref).stdout)
        self.fail_round(ref, "`src/calc.py:5` (repeat) - wrong sign")
        self.assertIn("review-packet --discuss", self.atw("status", "--run", ref).stdout)
        from atwlib import gates  # the Stop hook's hint for the same run
        run = json.loads(next((self.root / ".atw/runs/T-1").glob("*/run.json")).read_text(encoding="utf-8"))
        self.assertIn("review-packet --discuss", gates.fix_hint("audit", run))

    def test_a_failed_discuss_child_neither_counts_nor_blocks_the_retry(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\n")
        self.packet("--run", ref, "--discuss", ".atw/tmp/answers.md")  # the child fails: no report
        out = self.ok("review-packet", "--run", ref, "--discuss", ".atw/tmp/answers.md")
        self.assertIn("disputed: the ticket asks for b - a", out)  # the pairs are printed to check
        packet = re.search(r"packet: (\S+)", out).group(1)
        self.assertIn("wrong sign", (self.root / packet).read_text(encoding="utf-8"))
        err = self.refused("accept-review", "--run", ref, "--report",
                           self.report(packet, open_report("D1 - `src/calc.py:5` - wrong sign - not resolved: no")),
                           contains="open blocking")
        self.assertIn("discuss rounds so far: 1 of 5", err)

    def test_discuss_needs_an_earlier_round_with_open_items(self):
        ref = self.ready()
        self.write(".atw/tmp/answers.md", "fixed: x\n")
        self.refused("review-packet", "--run", ref, "--discuss", ".atw/tmp/answers.md", contains="open item")

    def test_discuss_needs_one_answer_per_open_item(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign", "`src/calc.py:4` - no docstring")
        self.write(".atw/tmp/answers.md", "fixed: swapped the operands\n")
        out = self.refused("review-packet", "--run", ref, "--discuss", ".atw/tmp/answers.md",
                           contains="one `fixed:` or `disputed:` line per open item")
        self.assertIn("wrong sign", out)  # the refusal lists the items to answer

    def test_discuss_is_not_a_whole_diff_packet(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.write(".atw/tmp/answers.md", "fixed: x\n")
        self.refused("review-packet", "--run", ref, "--whole", "--discuss", ".atw/tmp/answers.md",
                     contains="--whole")

    def test_discuss_round_pairs_items_with_answers_and_a_resolved_reply_passes(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign", "`src/calc.py:4` - no docstring")
        self.write("src/calc.py", "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n")
        self.write(".atw/tmp/answers.md",
                   "- Warning: wrong sign\n  fixed: swapped the operands\n"
                   "- Warning: no docstring\n  disputed: the module has no docstrings anywhere\n"
                   "Some long story about how I wrote it.\n")
        packet = self.packet("--run", ref, "--discuss", ".atw/tmp/answers.md")
        text = (self.root / packet).read_text(encoding="utf-8")
        self.assertIn("## Discuss round", text)
        self.assertIn("not resolved", text)
        answers = re.search(r"`([^`]*review-2\.discuss\.md)`", text).group(1)
        frozen = (self.root / answers).read_text(encoding="utf-8")
        self.assertIn("wrong sign", frozen)
        self.assertIn("fixed: swapped the operands", frozen)
        self.assertIn("disputed: the module has no docstrings anywhere", frozen)
        self.assertNotIn("long story", frozen)  # only one answer line per item reaches the reviewer

        reply = ("## Critical - blocks merge\n\n## Warning - blocks merge\n"
                 "- [x] D1 - resolved: the ticket and the code agree\n"
                 "- [x] D2 - resolved: no docstrings in the module\n\n## Nit\n")
        self.ok("accept-review", "--run", ref, "--report", self.report(packet, reply))
        self.assertEqual(self.audit(ref), "passed")

    def test_a_dispute_after_round_1_needs_no_repeat_and_no_edit(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\n")
        packet = self.packet("--run", ref, "--discuss", ".atw/tmp/answers.md")  # src/calc.py is unchanged
        self.assertNotEqual(self.audit(ref), "passed")  # the author's answer closes nothing
        reply = ("## Critical - blocks merge\n\n## Warning - blocks merge\n"
                 "- [x] D1 - resolved: the ticket and the code agree\n\n## Nit\n")
        self.ok("accept-review", "--run", ref, "--report", self.report(packet, reply))
        self.assertEqual(self.audit(ref), "passed")

    def test_a_discuss_reply_must_answer_every_item(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign", "`src/calc.py:4` - no docstring")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\ndisputed: no docstrings here\n")
        packet = self.packet("--run", ref, "--discuss", ".atw/tmp/answers.md")
        head = "## Critical - blocks merge\n\n## Warning - blocks merge\n"
        first = "- [x] D1 - resolved: the ticket asks for it\n"
        for body in (CLEAN,                                                         # silence on both
                     head + first + "\n## Nit\n",                                   # silence on D2
                     head + first + "- [x] D2 - resolved\n\n## Nit\n",              # no reason
                     head + first + "- [x] D2 - not resolved: no\n\n## Nit\n",      # ticked, but not resolved
                     head + first + "- [x] D2 - not yet resolved: still fails\n\n## Nit\n",
                     head + first + "\n## Nit\n- [ ] D2 - not resolved: no\n"):     # open where it cannot block
            self.refused("accept-review", "--run", ref, "--report", self.report(packet, body), contains="D2")
            self.assertNotEqual(self.audit(ref), "passed")
        self.ok("accept-review", "--run", ref, "--report", self.report(
            packet, head + first + "- [x] D2 - resolved: no docstrings here\n\n## Nit\n"))
        self.assertEqual(self.audit(ref), "passed")

    def test_a_discuss_packet_without_numbered_items_is_made_again(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\n")
        packet = self.packet("--run", ref, "--discuss", ".atw/tmp/answers.md")
        path = next((self.root / ".atw/runs/T-1").glob("*/run.json"))
        run = json.loads(path.read_text(encoding="utf-8"))
        del run["review_rounds"][-1]["discuss_items"]  # as a packet from 0.6.0
        path.write_text(json.dumps(run), encoding="utf-8")
        self.refused("accept-review", "--run", ref, "--report", self.report(packet, CLEAN),
                     contains="review-packet --discuss")
        self.assertNotEqual(self.audit(ref), "passed")

    def test_after_five_discuss_rounds_ask_the_user(self):
        ref = self.ready()
        self.fail_round(ref, "`src/calc.py:5` - wrong sign")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\n")
        for n in range(1, 6):
            out = self.fail_round(ref, "D1 - `src/calc.py:5` - wrong sign - not resolved: no",
                                  packet_args=("--discuss", ".atw/tmp/answers.md"))
            if n < 5:
                self.assertIn("review-packet --discuss", out)
                self.assertNotIn("ask the user", out)
        self.assertIn("5 discuss rounds", out)
        self.assertIn("ask the user", out)
        self.assertIn("ask the user", self.atw("status", "--run", ref).stdout)


class AngleOpenItems(Project):
    config = python_config(parallel={"default": "on"})

    def angle_round(self, *failing: str) -> str:
        """Round 1 from three angles; the `failing` ones report one open item each."""
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", "other"))
        self.ok("plan-review-skip", "--run", ref, "--why", "test")
        self.write("plan.md", "x")
        self.ok("plan", "--run", ref, "--files", "src/calc.py", "--plan-file", "plan.md", "--approval", "yes")
        self.ok("red", "--run", ref, "--none", "--why", "test")
        self.write("src/calc.py", SUB_WRONG)
        out = self.ok("review-packet", "--run", ref)
        packets = dict(re.findall(r"^\s*(\w+) packet: (\S+)", out, re.M))

        def report(angle, body):
            packet = (self.root / packets[angle]).read_text(encoding="utf-8")
            pid = re.search(r"^packet: (\w+)", packet, re.M).group(1)
            path = re.search(r"^report: (\S+)", packet, re.M).group(1)
            self.write(path, f"packet: {pid}\nreviewer: r-{pid}\n\n{body}")
            return path

        for angle in ("correctness", "intent", "integration"):
            if angle in failing:
                self.refused("accept-review", "--run", ref, "--report",
                             report(angle, open_report(f"`src/calc.py:5` - wrong sign ({angle})")),
                             contains="open blocking")
            else:
                self.ok("accept-review", "--run", ref, "--report", report(angle, CLEAN))
        return ref

    def test_delta_after_an_angle_round_lists_every_angle_s_open_items(self):
        ref = self.angle_round("correctness")
        delta = re.search(r"packet: (\S+)", self.ok("review-packet", "--run", ref)).group(1)
        self.assertIn("wrong sign", (self.root / delta).read_text(encoding="utf-8"))

    def test_a_dispute_right_after_an_angle_round_answers_every_angle_s_items(self):
        ref = self.angle_round("correctness", "integration")
        self.write(".atw/tmp/answers.md", "disputed: the ticket asks for b - a\ndisputed: no caller uses sub\n")
        out = self.ok("review-packet", "--run", ref, "--discuss", ".atw/tmp/answers.md")
        self.assertRegex(out, r"\(correctness\)\s+disputed: the ticket asks for b - a\s+"
                              r".*\(integration\)\s+disputed: no caller uses sub")


if __name__ == "__main__":
    unittest.main()
