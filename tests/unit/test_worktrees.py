"""Linked git worktrees: the main checkout is the ATW home (config, tickets,
runs, stamps); the worktree a command or hook runs in is the code root."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from _helpers import ATW, Project, git

from atwlib import state, util


class Worktrees(Project):

    def setUp(self):
        super().setUp()
        self.wt = self.tmp / "wt-feature"
        git(self.root, "worktree", "add", "-q", "-b", "feature/x", str(self.wt))

    def in_wt(self, *args: str, stdin: str | None = None, cwd: Path | None = None,
              env: dict | None = None) -> subprocess.CompletedProcess:
        where = cwd or self.wt
        e = {k: v for k, v in os.environ.items()
             if k not in ("ATW_RUN", "CLAUDE_PROJECT_DIR", "CLAUDECODE", "T3CODE_THREAD_ID", "ATW_PROJECT_DIR")}
        e.update({"ATW_HOST": "other", "PYTHONIOENCODING": "utf-8", **(env or {})})
        return subprocess.run([sys.executable, str(ATW), *args], cwd=where, env=e, input=stdin,
                              capture_output=True, text=True, encoding="utf-8")

    def wt_ok(self, *args: str, **kw) -> str:
        r = self.in_wt(*args, **kw)
        self.assertEqual(r.returncode, 0, f"atw {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
        return r.stdout

    def test_home_is_the_main_checkout_from_a_worktree(self):
        self.assertEqual(util.home_root(self.wt).resolve(), self.root.resolve())
        self.assertEqual(util.home_root(self.root).resolve(), self.root.resolve())

    def test_home_is_found_from_a_detached_head_worktree(self):
        detached = self.tmp / "wt-detached"
        git(self.root, "worktree", "add", "-q", "--detach", str(detached))
        self.assertEqual(util.home_root(detached).resolve(), self.root.resolve())

    def test_start_in_a_worktree_finds_a_ticket_that_lives_only_in_home(self):
        # Tickets are local files: a ticket written after the worktree was made is only in home.
        self.write("tickets/T-7.md", "# T-7\n\nOnly in the main checkout.\n")
        out = self.wt_ok("start", "T-7", "--kind", "comms")
        ref = self.run_ref(out)
        ticket, run_id = ref.split("/")
        run_file = self.root / ".atw/runs" / ticket / run_id / "run.json"
        self.assertTrue(run_file.is_file(), "run state must live in home")
        self.assertFalse((self.wt / ".atw/runs").exists(), "no run state in the worktree")
        run = json.loads(run_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(run["worktree"]).resolve(), self.wt.resolve())
        self.assertEqual(run["branch"], "feature/x")
        self.assertEqual(run["ticket_path"], "tickets/T-7.md")

    def test_default_run_is_chosen_per_checkout(self):
        self.wt_ok("start", "T-1", "--kind", "comms")
        # Home has no run of its own: no default there, even though the run file is in home.
        r = self.atw("status")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no open run in this checkout", r.stdout + r.stderr)
        # The worktree resolves it.
        self.assertIn("T-1/", self.in_wt("status").stdout)

    def test_gates_run_in_the_runs_worktree_even_from_home(self):
        ref = self.run_ref(self.wt_ok("start", "T-1", "--kind", "code", "--scope", "isolated"))
        (self.wt / "src/calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n"
                                             "    return a - b\n", encoding="utf-8", newline="\n")
        ticket, run_id = ref.split("/")
        run = state.load(self.root, ticket, run_id)
        root = state.code_root(run, self.root)
        self.assertEqual(root.resolve(), self.wt.resolve())
        self.assertEqual(util.changed_files(root, run["baseline_ref"], run["baseline_untracked"]),
                         ["src/calc.py"])
        self.assertIn("def sub", util.unified_diff(root, run["baseline_ref"], run["baseline_untracked"]))
        # The CLI in home, given the run, works on the worktree too.
        self.ok("plan", "--run", ref, "--files", "src/calc.py", "--no-plan-mode", "--why", "test")
        out = self.atw("status", "--run", ref).stdout
        self.assertIn("planned files: src/calc.py", out)

    def test_unbound_hook_in_another_checkout_never_takes_the_worktrees_run(self):
        self.wt_ok("start", "T-1", "--kind", "comms")
        home_payload = json.dumps({"session_id": "sess-home", "cwd": str(self.root)})
        self.assertEqual(self.ok("hook", "stop", stdin=home_payload).strip(), "")
        wt_payload = json.dumps({"session_id": "sess-wt", "cwd": str(self.wt)})
        out = json.loads(self.wt_ok("hook", "stop", stdin=wt_payload))
        self.assertEqual(out["decision"], "block")

    def test_hook_payload_cwd_wins_over_claude_project_dir(self):
        self.wt_ok("start", "T-1", "--kind", "comms")
        payload = json.dumps({"session_id": "sess-wt", "cwd": str(self.wt)})
        out = self.wt_ok("hook", "stop", stdin=payload, cwd=self.root,
                         env={"CLAUDE_PROJECT_DIR": str(self.root)})
        self.assertEqual(json.loads(out)["decision"], "block")

    def test_cli_cwd_wins_over_claude_project_dir(self):
        self.wt_ok("start", "T-1", "--kind", "comms")
        out = self.in_wt("status", env={"CLAUDE_PROJECT_DIR": str(self.root)}).stdout
        self.assertIn("T-1/", out)

    def test_new_ticket_from_a_worktree_writes_to_home_and_counts_home_tickets(self):
        cfg = json.loads((self.root / ".atw/atw.config.json").read_text(encoding="utf-8"))
        cfg["tickets"] = {"globs": ["tickets/{id}.md"],
                          "new": {"path": "tickets/{id}.md", "id_format": "{n:03d}", "range_size": 100}}
        self.write_config(cfg)
        self.write("tickets/004.md", "# 004\n")
        body = self.tmp / "body.md"
        body.write_text("## Problem / goal\nx\n## Settled decisions\n(none)\n## Acceptance criteria\n- y\n"
                        "## Out of scope\n(none)\n## Open questions\n(none)\n", encoding="utf-8")
        out = self.wt_ok("new-ticket", "--title", "From a worktree", "--body-file", str(body))
        self.assertIn("created 005", out)
        self.assertTrue((self.root / "tickets/005.md").is_file())
        self.assertFalse((self.wt / "tickets/005.md").exists())

    def test_new_ticket_takes_the_next_number_when_it_loses_a_race(self):
        from unittest import mock
        from atwlib import tickets
        cfg = json.loads((self.root / ".atw/atw.config.json").read_text(encoding="utf-8"))
        cfg["tickets"] = {"globs": ["tickets/{id}.md"],
                          "new": {"path": "tickets/{id}.md", "id_format": "{n:03d}", "range_size": 100}}
        body = ("## Problem / goal\nx\n## Settled decisions\n(none)\n## Acceptance criteria\n- y\n"
                "## Out of scope\n(none)\n## Open questions\n(none)\n")
        self.write("tickets/001.md", "# 001\n")  # another session took 001 after our count
        real = tickets.existing_numbers
        calls = []

        def stale(root, globs):
            calls.append(1)
            return set() if len(calls) == 1 else real(root, globs)

        with mock.patch.object(tickets, "existing_numbers", stale):
            ticket_id, rel_path = tickets.create(self.wt, cfg, "Race", body)
        self.assertEqual((ticket_id, rel_path), ("002", "tickets/002.md"))
        self.assertEqual((self.root / "tickets/001.md").read_text(encoding="utf-8"), "# 001\n")

    def test_resume_binds_a_restarted_session_to_the_run(self):
        ref = self.run_ref(self.wt_ok("start", "T-1", "--kind", "comms"))
        payload = {"session_id": "sess-new", "cwd": str(self.wt), "tool_name": "Bash",
                   "tool_input": {"command": f"python .atw/core/atw.py resume --run {ref}"}}
        self.wt_ok("hook", "guard", stdin=json.dumps(payload))
        self.assertEqual(state.session_ticket(self.root, "sess-new"), "T-1")
        self.assertIn(ref, self.in_wt("resume", "--run", ref).stdout)

    def test_run_whose_worktree_is_gone_is_reported(self):
        self.wt_ok("start", "T-1", "--kind", "comms")
        git(self.root, "worktree", "remove", "--force", str(self.wt))
        out = self.ok("runs")
        self.assertIn("worktree gone", out)


if __name__ == "__main__":
    unittest.main()
