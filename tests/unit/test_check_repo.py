"""tools/check_repo.py: every release has its entry in the README's What's new
section, so a VERSION bump without a README update fails CI."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_repo", ROOT / "tools" / "check_repo.py")
check_repo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_repo)

README = "# x\n\n## What's new\n\n### 1.2.0\n\n- thing\n\n### 1.1.0\n\n- older\n\n## License\n"


class ReadmeVersion(unittest.TestCase):
    def test_current_version_with_an_entry_passes(self):
        self.assertEqual(check_repo.readme_problems(README, "1.2.0"), [])

    def test_a_version_bump_without_an_entry_fails(self):
        errs = check_repo.readme_problems(README, "1.3.0")
        self.assertEqual(len(errs), 1)
        self.assertIn("### 1.3.0", errs[0])

    def test_an_entry_outside_whats_new_does_not_count(self):
        text = "# x\n\n### 1.3.0\n\n## What's new\n\n### 1.2.0\n"
        self.assertEqual(len(check_repo.readme_problems(text, "1.3.0")), 1)

    def test_an_entry_with_no_text_does_not_count(self):
        text = "# x\n\n## What's new\n\n### 1.3.0\n\n### 1.2.0\n\n- thing\n"
        self.assertEqual(len(check_repo.readme_problems(text, "1.3.0")), 1)

    def test_a_prefix_of_another_version_does_not_count(self):
        self.assertEqual(len(check_repo.readme_problems(README, "1.2")), 1)

    def test_no_whats_new_section_fails(self):
        self.assertEqual(len(check_repo.readme_problems("# x\n\n### 1.2.0\n", "1.2.0")), 1)

    def test_this_repository_passes(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(check_repo.readme_problems((ROOT / "README.md").read_text(encoding="utf-8"), version), [])


if __name__ == "__main__":
    unittest.main()
