"""Instruction text that no gate can check: fan-out is a permission, discuss mode, one simplify pass."""
from __future__ import annotations

import re
import unittest

from _helpers import REPO, Project, python_config


def read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


def section(text: str, heading: str) -> str:
    start = text.index(heading)
    level = len(heading) - len(heading.lstrip("#"))
    nxt = re.compile(rf"^#{{1,{level}}} ", re.M).search(text, start + len(heading))
    return text[start:nxt.start() if nxt else len(text)]


TICKET = read("skills/ticket/SKILL.md")
AUDIT = read("skills/ticket-audit/SKILL.md")
AGENTS = read("adapters/agents-md/agents-md-block.md")


class FanOutIsConditional(unittest.TestCase):

    def test_no_fixed_explorer_or_investigator_count(self):
        for name, text in (("ticket skill", TICKET), ("AGENTS block", AGENTS), ("start hint", read("core/atw.py"))):
            self.assertNotIn("2 to 3", text, name)
            self.assertNotIn("dispatch the read-only explorers", text, name)

    def test_explorers_and_investigators_say_zero_is_valid(self):
        plan = flat(section(TICKET, "### 1. Plan and get approval")).lower()
        noncode = flat(section(TICKET, "## Non-code path")).lower()
        for name, text in (("code path 1", plan), ("non-code path", noncode)):
            self.assertIn("zero is a valid number", text, name)
            self.assertIn("a few direct reads", text, name)

    def test_agents_block_softens_only_the_questions(self):
        block = flat(AGENTS).lower()
        self.assertIn("dispatch these agents without asking first", block)  # reviews stay required
        self.assertIn("only when you have two or more independent read-only questions that a few direct "
                      "reads cannot answer", block)
        self.assertIn("zero is a valid number", block)

    def test_parallel_steps_are_a_permission(self):
        intro = flat(section(TICKET, "## Parallel mode")).lower()
        self.assertIn("permission", intro)
        self.assertNotIn("are instructions", intro)


class StartHint(Project):
    config = python_config(parallel={"default": "on"})

    def test_parallel_start_hint_does_not_mandate_explorers(self):
        out = self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--host", "other")
        self.assertIn("PARALLEL MODE is on", out)
        self.assertIn("plan-review-packet", out)
        self.assertIn("explorers only when", out)
        self.assertIn("zero is a valid number", out)


class DiscussModeContract(unittest.TestCase):

    def test_audit_skill(self):
        text = flat(AUDIT)
        self.assertIn("(repeat)", text)
        for needle in ("**Discuss round:**", "`resolved: <reason>`", "`not resolved: <reason>`", "changed since"):
            self.assertIn(needle, text, needle)

    def test_ticket_skill_review_step(self):
        review = flat(section(TICKET, "### 5. Clean-room review")).lower()
        for needle in ("discuss mode", "review-packet --discuss", "5 discuss rounds", "ask the user",
                       "false-positive", "without asking"):
            self.assertIn(needle, review, needle)


    def test_a_wrong_finding_is_disputed_from_round_1_and_a_reviewer_closes_it(self):
        review = flat(section(TICKET, "### 5. Clean-room review"))
        self.assertIn("when you dispute an item of any round", review)
        self.assertIn("When any returned report has one, do not use `--whole`", review)
        self.assertIn("Only after the reviewer marked a disputed item `resolved`, record", review)
        for name, text in (("review step", review), ("AGENTS block", flat(AGENTS))):
            self.assertIn("do not change the code for it", text, name)
            self.assertRegex(text, r"until a reviewer marks the item `resolved`", name)


class NoPinnedClaudeVersion(unittest.TestCase):

    def test_shipped_files_name_a_family_and_not_a_version(self):
        shipped = [p for d in ("core", "skills", "adapters", "templates", "experimental")
                   for p in (REPO / d).rglob("*") if p.suffix in (".py", ".md", ".json")]
        pinned = [p.relative_to(REPO).as_posix() for p in shipped
                  if re.search(r"claude-(opus|sonnet|haiku|fable)-\d", p.read_text(encoding="utf-8"))]
        self.assertEqual(pinned, [])

    def test_the_skills_say_how_to_resolve_a_pattern(self):
        for name, text in (("ticket", section(TICKET, "## Parallel mode")),
                           ("plan-review", read("skills/plan-review/SKILL.md"))):
            for needle in ("orchestrator_capabilities", "highest version number", "canRunChildTask: true",
                           "from memory"):
                self.assertIn(needle, flat(text), (name, needle))


class OneSimplifyPass(unittest.TestCase):

    def test_simplify_runs_once_and_never_before_the_commit(self):
        step = flat(section(TICKET, "### 4. Simplify"))
        self.assertIn("before review round 1", step)
        rules = flat(section(TICKET, "## Rules that apply on every step"))
        for name, text in (("ticket rules", rules), ("AGENTS block", flat(AGENTS))):
            self.assertIn("/simplify", text, name)
            self.assertIn("before the commit", text, name)


class NoDuplicatedStepText(unittest.TestCase):

    def test_t3_host_check_lives_in_one_place(self):
        self.assertEqual(TICKET.count('echo "$T3CODE_THREAD_ID"'), 1)


if __name__ == "__main__":
    unittest.main()
