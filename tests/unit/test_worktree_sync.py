"""A local install reaches every linked worktree without links: hooks are
registered once at user level and dispatch only to registered homes; a
worktree gets copies of the installer-owned instruction files and a
launcher stub; workflow cleanup goes through `atw worktree remove`."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from _helpers import git
from test_install import InstallBase


class WorktreeSync(InstallBase):

    def setUp(self):
        super().setUp()
        self.user = self.tmp / "user-home"
        self.user.mkdir()
        self.home = self.root

    def env(self):
        e = super().env()
        e.pop("ATW_PROJECT_DIR", None)
        e["ATW_USER_HOME"] = str(self.user)
        return e

    def install_local(self, **overrides):
        self.root = self.home
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.apply(self.plan(git_mode="local", claude_settings="user", **overrides))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def add_worktree(self, name="wt", *extra) -> Path:
        wt = self.tmp / name
        git(self.home, "worktree", "add", "-q", *extra, "-b", f"feature/{name}", str(wt))
        return wt

    def atw_in(self, where: Path, *args, stdin=None):
        return subprocess.run([sys.executable, str(where / ".atw/core/atw.py"), *args], cwd=where, env=self.env(),
                              input=stdin, capture_output=True, text=True, encoding="utf-8")

    def shim(self, name: str, payload: dict, cwd: Path):
        return subprocess.run([sys.executable, str(self.user / ".atw/atw-hook.py"), name], cwd=cwd,
                              env=self.env(), input=json.dumps(payload), capture_output=True, text=True,
                              encoding="utf-8")

    # --- registration

    def test_user_mode_registers_hooks_once_at_user_level(self):
        self.install_local()
        settings = json.loads((self.user / ".claude/settings.json").read_text(encoding="utf-8"))
        text = json.dumps(settings)
        self.assertIn("atw-hook.py", text)
        self.assertIn("SessionStart", settings["hooks"])
        homes = json.loads((self.user / ".atw/homes.json").read_text(encoding="utf-8"))["homes"]
        self.assertEqual([Path(h).resolve() for h in homes], [self.home.resolve()])
        local = self.home / ".claude/settings.local.json"
        self.assertFalse(local.is_file() and ".atw/core/atw.py" in local.read_text(encoding="utf-8"))
        # A second install does not register twice.
        self.apply(self.plan(git_mode="local", claude_settings="user"))
        again = json.loads((self.user / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(json.dumps(again).count("atw-hook.py"), text.count("atw-hook.py"))

    def test_user_settings_of_theirs_are_kept(self):
        (self.user / ".claude").mkdir()
        theirs = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo theirs"}]}]}}
        (self.user / ".claude/settings.json").write_text(json.dumps(theirs), encoding="utf-8")
        self.install_local()
        settings = json.loads((self.user / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["model"], "x")
        self.assertIn("echo theirs", json.dumps(settings["hooks"]["Stop"]))

    # --- worktree content

    def test_new_worktree_gets_copies_and_a_launcher(self):
        self.install_local()
        wt = self.add_worktree()
        self.assertTrue((wt / ".claude/skills/ticket/SKILL.md").is_file())
        self.assertTrue((wt / ".atw/atw.config.json").is_file())
        self.assertTrue((wt / ".atw/core/atw.py").is_file())
        self.assertFalse((wt / ".atw/core/atwlib").exists(), "the core runs from home, not from a copy")
        for p in wt.rglob("*"):
            self.assertFalse(p.is_symlink(), f"a link in the worktree: {p}")
        self.assertEqual(git(wt, "status", "--porcelain", "-uall").strip(), "")
        # The launcher runs the home core: the ticket lives only in home.
        self.write("tickets/T-9.md", "# T-9\nOnly in home.\n")
        r = self.atw_in(wt, "start", "T-9", "--kind", "comms")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(list((self.home / ".atw/runs/T-9").glob("*/run.json")))

    def test_install_reconciles_existing_worktrees(self):
        wt = self.add_worktree()
        self.install_local()
        self.assertTrue((wt / ".claude/skills/ticket/SKILL.md").is_file())

    def test_doctor_reports_user_hooks_and_a_stale_worktree(self):
        self.install_local()
        wt = self.add_worktree()
        doc = self.atw_in(wt, "doctor")
        self.assertIn("Claude hooks registered at user level", doc.stdout)
        self.assertIn("have the workflow files", doc.stdout)
        (wt / ".claude/skills/ticket/SKILL.md").unlink()
        doc = self.atw_in(self.home, "doctor")
        self.assertIn("miss workflow files", doc.stdout)

    def test_sync_never_touches_a_tracked_file_or_a_local_edit(self):
        self.install_local()
        wt = self.add_worktree()
        skill = wt / ".claude/skills/ticket/SKILL.md"
        skill.write_text("my own edit\n", encoding="utf-8")
        r = self.atw_in(self.home, "worktree", "sync", str(wt))
        self.assertIn("kept", r.stdout + r.stderr)
        self.assertEqual(skill.read_text(encoding="utf-8"), "my own edit\n")

    def test_foreign_post_checkout_hook_still_runs(self):
        hooks = self.home / ".git/hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        marker = self.tmp / "theirs-ran.txt"
        (hooks / "post-checkout").write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n", encoding="utf-8",
                                             newline="\n")
        self.install_local()
        wt = self.add_worktree()
        self.assertTrue(marker.is_file())
        self.assertTrue((wt / ".claude/skills/ticket/SKILL.md").is_file())

    # --- user-level hook dispatch

    def test_shim_dispatches_to_a_registered_home_from_a_worktree(self):
        self.install_local()
        wt = self.add_worktree()
        r = self.atw_in(wt, "start", "T-1", "--kind", "comms")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = self.shim("stop", {"session_id": "s1", "cwd": str(wt)}, wt)
        self.assertEqual(json.loads(out.stdout)["decision"], "block", out.stdout + out.stderr)

    def test_shim_runs_nothing_in_an_unregistered_checkout(self):
        self.install_local()
        other = self.tmp / "other"
        other.mkdir()
        git(other, "init", "-q")
        planted = other / ".atw/core/atw.py"
        planted.parent.mkdir(parents=True)
        marker = self.tmp / "planted-ran.txt"
        planted.write_text(f"open(r'{marker}', 'w').write('x')\n", encoding="utf-8")
        r = self.shim("guard", {"session_id": "s1", "cwd": str(other), "tool_name": "Bash",
                                "tool_input": {"command": "ls"}}, other)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))
        self.assertFalse(marker.exists(), "code of an unregistered checkout ran")

    def test_session_start_repairs_a_worktree_and_says_so(self):
        self.install_local()
        wt = self.add_worktree()
        (wt / ".claude/skills/ticket/SKILL.md").unlink()
        out = self.shim("sessionstart", {"session_id": "s1", "cwd": str(wt), "hook_event_name": "SessionStart"}, wt)
        self.assertTrue((wt / ".claude/skills/ticket/SKILL.md").is_file(), out.stdout + out.stderr)
        context = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("restart", context)

    # --- cleanup

    def test_remove_refuses_an_open_run_and_unsaved_work(self):
        self.install_local()
        wt = self.add_worktree()
        self.atw_in(wt, "start", "T-1", "--kind", "comms")
        r = self.atw_in(self.home, "worktree", "remove", str(wt))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("open run", r.stdout + r.stderr)
        self.atw_in(wt, "abort", "--why", "test")
        (wt / "src/new.py").write_text("x = 1\n", encoding="utf-8")
        r = self.atw_in(self.home, "worktree", "remove", str(wt))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("src/new.py", r.stdout + r.stderr)
        self.assertTrue(wt.is_dir())

    def test_remove_refuses_unpushed_commits(self):
        self.install_local()
        wt = self.add_worktree()
        (wt / "src/calc.py").write_text("def add(a, b):\n    return b + a\n", encoding="utf-8")
        git(wt, "commit", "-qam", "local only")
        r = self.atw_in(self.home, "worktree", "remove", str(wt))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not on any other branch", r.stdout + r.stderr)

    def test_remove_keeps_notes_and_leaves_home_intact(self):
        self.install_local()
        wt = self.add_worktree()
        notes = wt / ".atw/tmp/notes.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("keep me\n", encoding="utf-8")
        r = self.atw_in(self.home, "worktree", "remove", str(wt))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(wt.exists())
        kept = list((self.home / ".atw/runs/worktree-notes").rglob("notes.md"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in kept], ["keep me\n"])
        self.assertTrue((self.home / ".atw/core/atwlib/state.py").is_file())
        self.assertTrue((self.home / ".claude/skills/ticket/SKILL.md").is_file())
