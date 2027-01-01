"""Checks for what ships as text: the agent-board skill and the guide for agents.

`claude plugin test` cannot read files, so these run with unittest.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "agent-board" / "SKILL.md"
GUIDE = ROOT / "AGENTS.md"
BYPASS_RE = re.compile(r"--(?:no-verify|yes|auto-approve)\b|--dangerously-")
SCRIPT_RE = re.compile(r"\.\./[^\s`'\"{}]+\.py")


def missing_scripts(text: str) -> list[str]:
    """Scripts named relative to the skill's folder that do not exist there."""
    return [ref for ref in SCRIPT_RE.findall(text) if not (SKILL.parent / ref).resolve().is_file()]


class PackageTest(unittest.TestCase):
    def test_skill_says_how_this_plugin_works(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        self.assertRegex(text, r"\A---\nname: agent-board\ndescription: .+\n---\n")
        self.assertIn("## Key Usage and Implementation (Claude Code)", text)
        for part in ("../../core/comm.py", "../../core/proof.py", "../../core/render.py", "../../core/swarm.py",
                     "hooks/register.tsx", ".claude-plugin/plugin.json", "/swarm-board", "/swarm-team",
                     "/swarm worker", "Monitor", "untrusted input"):
            self.assertIn(part, text)

    def test_scripts_in_the_skill_exist(self) -> None:
        self.assertEqual(missing_scripts(SKILL.read_text(encoding="utf-8")), [])
        self.assertEqual(missing_scripts("run ../../core/gone.py"), ["../../core/gone.py"])

    def test_guide_is_agents_md(self) -> None:
        # `claude plugin validate --strict` fails on a CLAUDE.md at the root of a plugin.
        self.assertFalse((ROOT / "CLAUDE.md").exists())
        text = GUIDE.read_text(encoding="utf-8")
        for part in ("core/verify.py", "agy-swarm-bridge", "pi-swarm-bridge", "hooks/register.tsx"):
            self.assertIn(part, text)

    def test_no_text_offers_to_skip_an_approval(self) -> None:
        for path in (SKILL, GUIDE, ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))):
            with self.subTest(path=path.name):
                self.assertIsNone(BYPASS_RE.search(path.read_text(encoding="utf-8")))
        self.assertIsNotNone(BYPASS_RE.search("git commit --no-verify"))


if __name__ == "__main__":
    unittest.main()
