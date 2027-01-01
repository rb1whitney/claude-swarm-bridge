"""Checks for what ships as text: the agent-board skill, the guide for agents, and every file around them.

`claude plugin test` cannot read files, so these run with unittest.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "agent-board" / "SKILL.md"
GUIDE = ROOT / "AGENTS.md"
# Written so that the pattern does not match its own source, and this file is scanned like any other.
BYPASS_RE = re.compile(
    r"(?<![\w-])--?(?:no-verify|no-gpg-sign|yes|auto-approve|yolo|(?:allow-)?dangerously-[a-z-]+)\b|bypass[P]ermissions"
)
SCRIPT_RE = re.compile(r"\.\./[^\s`'\"{}]+\.py")
INDEX_RE = re.compile(r"^\|([^\s:|]+):\{([^}]*)\}", re.M)
# Folders whose every file must be in the guide's index, so that the index cannot fall behind the code.
INDEXED = ("hooks", "core", "skills/agent-board", "tests", "docs", "types", ".github/workflows")


def bad_scripts(text: str, folder: Path = SKILL.parent, root: Path = ROOT) -> list[str]:
    """Scripts named relative to `folder` that are missing, or that only exist outside the repository."""
    found = {ref: (folder / ref).resolve() for ref in SCRIPT_RE.findall(text)}
    return [ref for ref, path in found.items() if not (path.is_relative_to(root.resolve()) and path.is_file())]


def repo_files(root: Path) -> list[Path]:
    """What git tracks or would track. Ignored files, such as a local board, are not part of the plugin."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True, check=True).stdout
    paths = (root / name for name in sorted(set(out.split("\0"))) if name)
    return [p for p in paths if p.is_symlink() or p.is_file()]


def problems(root: Path) -> list[str]:
    """Symlinks, and text that offers to skip an approval, in any file of the repository."""
    found = []
    for path in repo_files(root):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            found.append(f"{name}: symlink")
        elif m := BYPASS_RE.search(path.read_text(encoding="utf-8", errors="replace")):
            found.append(f"{name}: {m.group()}")
    return found


def indexed(text: str) -> dict[str, set[str]]:
    """The guide's index: each folder with the files listed for it."""
    return {folder: set(names.split(",")) for folder, names in INDEX_RE.findall(text)}


class PackageTest(unittest.TestCase):
    def test_skill_says_how_this_plugin_works(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        self.assertRegex(text, r"\A---\nname: agent-board\ndescription: .+\n---\n")
        self.assertIn("## Key Usage and Implementation (Claude Code)", text)
        for part in ("../../core/comm.py", "../../core/proof.py", "../../core/render.py", "../../core/swarm.py",
                     "hooks/register.tsx", ".claude-plugin/plugin.json", "/swarm-board", "/swarm-team",
                     "/swarm worker", "Monitor", "untrusted input"):
            self.assertIn(part, text)

    def test_skill_says_when_to_believe_a_sender(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        for part in ("sig_status", "`valid`", "`nokey`", "`unsigned`", "`invalid`", "board.key"):
            self.assertIn(part, text)
        # `lead show` prints a record with a bad signature and still exits 0, so the reader has to look.
        self.assertRegex(text, r"`lead show`[^\n]*exits `0`")

    def test_skill_releases_the_lead_after_the_acks(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        cleanup = text[text.index("### Stop and Cleanup"):text.index("## 4.")]
        # Members ignore a shutdown from anyone but the active lead.
        order = ("--type shutdown", "comm.py wait", "lead release", "--state stopped --owned")
        steps = [cleanup.index(s) for s in order]
        self.assertEqual(steps, sorted(steps))

    def test_skill_checks_signatures_with_a_key(self) -> None:
        lines = SKILL.read_text(encoding="utf-8").splitlines()
        commands = [c for c in lines if c.startswith("python3") and "proof.py" in c]
        signed = [c for c in commands if "--require-sig" in c]
        self.assertTrue(signed)
        for command in signed:
            self.assertIn("--sign-root", command)
            self.assertIn("--topic", command)
        self.assertFalse([c for c in commands if "--sign-proof" in c])

    def test_scripts_in_the_skill_exist_inside_the_repository(self) -> None:
        self.assertEqual(bad_scripts(SKILL.read_text(encoding="utf-8")), [])
        self.assertEqual(bad_scripts("run ../../core/gone.py"), ["../../core/gone.py"])

    def test_a_script_outside_the_repository_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            folder = root / "skills" / "x"
            folder.mkdir(parents=True)
            (root / "in.py").touch()
            (Path(tmp) / "out.py").touch()
            (root / "link.py").symlink_to(Path(tmp) / "out.py")
            # Both exist, so only the check on where they are can refuse them.
            self.assertTrue((folder / "../../../out.py").is_file())
            self.assertEqual(bad_scripts("../../in.py ../../../out.py ../../link.py", folder, root),
                             ["../../../out.py", "../../link.py"])

    def test_guide_is_agents_md(self) -> None:
        # `claude plugin validate --strict` fails on a CLAUDE.md at the root of a plugin.
        self.assertFalse((ROOT / "CLAUDE.md").exists())
        text = GUIDE.read_text(encoding="utf-8")
        for part in ("core/verify.py", "agy-swarm-bridge", "pi-swarm-bridge", "hooks/register.tsx",
                     "retrieval-led reasoning", "[Skills Index]", "[Repo Index]"):
            self.assertIn(part, text)
        self.assertIn("claude plugin validate --strict .", text)
        self.assertNotIn("claude plugin validate .", text)

    def test_guide_index_matches_the_files(self) -> None:
        listed = indexed(GUIDE.read_text(encoding="utf-8"))
        for folder in INDEXED:
            with self.subTest(folder=folder):
                there = {p.name for p in repo_files(ROOT) if p.parent == ROOT / folder}
                self.assertEqual(listed.get(folder), there)
        self.assertEqual({f for f in listed if f.startswith("skills/")},
                         {p.parent.relative_to(ROOT).as_posix() for p in ROOT.glob("skills/*/SKILL.md")})
        for folder, names in listed.items():
            self.assertEqual([n for n in names if not (ROOT / folder / n).is_file()], [], folder)

    def test_no_symlinks_and_no_offer_to_skip_an_approval(self) -> None:
        names = {p.relative_to(ROOT).as_posix() for p in repo_files(ROOT)}
        # A scan that sees nothing would pass too.
        self.assertLessEqual({"hooks/register.tsx", "hooks/core.ts", ".claude-plugin/plugin.json", "CHANGELOG.md",
                              ".github/workflows/ci.yml", "core/swarm.py", "tests/test_package.py",
                              "skills/agent-board/SKILL.md", "AGENTS.md"}, names)
        self.assertEqual(problems(ROOT), [])

    def test_the_scan_finds_what_it_looks_for(self) -> None:
        planted = {"hooks/a.ts": "no-verify", "ci.yml": "dangerously-skip-permissions", "CHANGELOG.md": "yes",
                   "core/b.py": "no-gpg-sign", "c.json": "yolo"}
        # The folder above is called core: where a checkout lives must not switch the scan off.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "core" / "repo"
            root.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            for name, flag in planted.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(f"run --{flag} now\n", encoding="utf-8")
            (root / "main.tf.md").write_text("terraform apply -" + "auto-approve\n", encoding="utf-8")
            (root / "fine.md").write_text("say yes, or --yesterday, or a-yes; no approval-skipping\n", encoding="utf-8")
            (root / "file-link").symlink_to("fine.md")
            (root / "folder-link").symlink_to(tmp)
            found = problems(root)
        self.assertEqual({f.split(":")[0] for f in found}, {*planted, "main.tf.md", "file-link", "folder-link"})


if __name__ == "__main__":
    unittest.main()
