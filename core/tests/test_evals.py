"""Unit tests for shared core/evals.py across agy-, claude-, and pi-swarm-bridge."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

import evals  # noqa: E402


class TestCoreEvals(unittest.TestCase):
    def test_current_repo_evals_pass(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_bridge_evals_") as tmp:
            db = Path(tmp) / "eval.db"
            jsonl = Path(tmp) / "eval.jsonl"
            res = evals.run_evals(CORE.parent, record_tel=True, db_path=db, jsonl_path=jsonl)
            self.assertTrue(res["ok"], f"Failed: {[r for r in res['results'] if r['status'] == 'FAIL']}")
            self.assertEqual(res["passed"], res["total"])
            self.assertIn(res["harness"], ("agy", "claude", "pi"))
            self.assertTrue(db.is_file())
            self.assertTrue(jsonl.is_file())

    def test_agy_root_agents_md_fails_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_agy_bad_") as tmp:
            root = Path(tmp)
            (root / "plugin.json").write_text(json.dumps({"name": "swarm-bridge"}), encoding="utf-8")
            (root / "AGENTS.md").write_text("# forbidden\n", encoding="utf-8")
            st, detail = evals._case_harness_contract(root)
            self.assertEqual(st, "FAIL")
            self.assertIn("AGENTS.md", detail)

    def test_claude_root_claude_md_fails_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_claude_bad_") as tmp:
            root = Path(tmp)
            (root / ".claude-plugin").mkdir()
            (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "swarm-bridge"}), encoding="utf-8")
            (root / "CLAUDE.md").write_text("# forbidden\n", encoding="utf-8")
            st, detail = evals._case_harness_contract(root)
            self.assertEqual(st, "FAIL")
            self.assertIn("CLAUDE.md", detail)

    def test_pi_missing_skills_or_extensions_or_bench_fails_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_pi_bad_") as tmp:
            root = Path(tmp)
            # Missing skills in files[]
            (root / "package.json").write_text(
                json.dumps({"name": "pi-swarm-bridge", "pi": {"extensions": ["./extensions"], "skills": ["./skills"]}, "files": ["extensions"]}),
                encoding="utf-8",
            )
            st, detail = evals._case_harness_contract(root)
            self.assertEqual(st, "FAIL")
            self.assertIn("skills", detail)

            # Missing extensions in files[]
            (root / "package.json").write_text(
                json.dumps({"name": "pi-swarm-bridge", "pi": {"extensions": ["./extensions"], "skills": ["./skills"]}, "files": ["skills"]}),
                encoding="utf-8",
            )
            st2, detail2 = evals._case_harness_contract(root)
            self.assertEqual(st2, "FAIL")
            self.assertIn("extensions", detail2)

            # Both in files[] but missing bench/run.py -> must FAIL (never report files+bench=ok)
            (root / "package.json").write_text(
                json.dumps({"name": "pi-swarm-bridge", "pi": {"extensions": ["./extensions"], "skills": ["./skills"]}, "files": ["skills", "extensions"]}),
                encoding="utf-8",
            )
            st3, detail3 = evals._case_harness_contract(root)
            self.assertEqual(st3, "FAIL")
            self.assertIn("bench/run.py", detail3)

    def test_fingerprints_deterministic(self) -> None:
        fp1 = evals.compute_fingerprints(CORE.parent)
        fp2 = evals.compute_fingerprints(CORE.parent)
        self.assertEqual(fp1, fp2)
        self.assertEqual(len(fp1["core_hash"]), 16)
        self.assertEqual(len(fp1["plugin_hash"]), 16)


if __name__ == "__main__":
    unittest.main()
