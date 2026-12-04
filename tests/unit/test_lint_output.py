"""A JSON-format lint gate never passes on output it cannot read, and
non-ASCII tool output never breaks a gate (Windows code pages)."""
from __future__ import annotations

import json

from _helpers import PY, Project, python_config


def lint_cfg(script: str, fmt: str = "ruff-json") -> dict:
    cfg = python_config()
    cfg["commands"]["lint"] = {"run": f'"{PY}" -c "{script}" {{files}}', "output": fmt,
                               "file_globs": ["*.py"], "changed_lines_only": False}
    return cfg


class LintOutput(Project):

    def gate(self, script: str) -> str:
        self.write_config(lint_cfg(script))
        ref = self.run_ref(self.ok("start", "T-1", "--kind", "code", "--scope", "isolated", "--force"))
        self.write("src/calc.py", "def add(a, b):\n    return a + b  # é ✔\n")
        r = self.atw("gate", "lint", "--run", ref)
        return r.stdout + r.stderr

    def test_unreadable_output_with_exit_0_fails(self):
        out = self.gate("print('ruff crashed before writing json')")
        self.assertIn("[FAIL", out)
        self.assertIn("was not ruff-json", out)

    def test_empty_output_with_exit_0_fails(self):
        self.assertIn("[FAIL", self.gate("pass"))

    def test_tool_error_exit_fails_even_with_json(self):
        out = self.gate("import sys; print('[]'); sys.exit(2)")
        self.assertIn("[FAIL", out)
        self.assertIn("exit 2", out)

    def test_clean_json_passes_and_non_ascii_findings_are_read(self):
        self.assertIn("[PASS] lint", self.gate("print('[]')"))
        finding = json.dumps([{"filename": "src/calc.py", "location": {"row": 2}, "code": "X1",
                               "message": "é ✔ niet"}]).replace('"', '\\"')
        out = self.gate(f"import sys; sys.stdout.reconfigure(encoding='utf-8'); print('{finding}'); sys.exit(1)")
        self.assertIn("[FAIL", out)
        self.assertIn("é ✔ niet", out)
