"""Tests for Agent Capability Manifest introspection, model discovery, policy-aware routing, and probing."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

CORE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE))

import agents  # noqa: E402
import comm  # noqa: E402
import env  # noqa: E402


class FakeProbeBackend:
    """Deterministic backend for testing agents.probe()."""

    def __init__(self, read_ok=True, write_ok=True, write_edits_file=True):
        self.read_ok = read_ok
        self.write_ok = write_ok
        self.write_edits_file = write_edits_file
        self.calls = []

    def turn(self, member, prompt, cwd, write):
        self.calls.append((member["kind"], write, prompt))
        if not write:
            if not self.read_ok:
                raise comm.CommError(f"{member['kind']} failed: read denied")
            return "ready"
        if not self.write_ok:
            raise comm.CommError(f"{member['kind']} failed: write_file permission auto-denied")
        if self.write_edits_file:
            (Path(cwd) / "probe.txt").write_text("after\n", encoding="utf-8")
        return "updated probe.txt"


class SettingsIntrospectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write_json(self, name, data):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_agy_settings_with_write_file_in_ask_blocks_headless_write(self):
        cfg = self._write_json("agy.json", {
            "model": "Gemini 4 Neon (Medium)",
            "toolPermission": "request-review",
            "allowNonWorkspaceAccess": False,
            "permissions": {
                "allow": ["read_file(*)"],
                "ask": ["command(python3)", "execute_url(*)", "write_file(*)"],
                "deny": ["mcp(*)", "command(sudo)"],
            },
        })
        manifest = agents.inspect("agy", settings_paths=[cfg], include_models=False)
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["default_model"], "Gemini 4 Neon (Medium)")
        self.assertFalse(manifest["tools"]["headless_write"])
        self.assertIn("write_file(*)", manifest["tools"]["write_blocked_reason"])
        self.assertFalse(manifest["permissions"]["mcp_allowed"])
        self.assertEqual(manifest["approval"]["headless_mode"], "auto-deny")
        self.assertIn("acp", manifest["approval"]["interactive_protocols"])

    def test_agy_settings_after_pr53_enables_headless_write(self):
        cfg = self._write_json("agy-pr53.json", {
            "agentMode": "accept-edits",
            "toolPermission": "request-review",
            "allowNonWorkspaceAccess": False,
            "permissions": {
                "allow": ["read_file(*)"],
                "ask": ["command(python3)", "execute_url(*)"],
                "deny": ["mcp(*)", "command(sudo)"],
            },
        })
        manifest = agents.inspect("agy", settings_paths=[cfg], include_models=False)
        self.assertTrue(manifest["tools"]["headless_write"])
        self.assertIsNone(manifest["tools"]["write_blocked_reason"])
        self.assertEqual(manifest["config"]["agent_mode"], "accept-edits")

    def test_claude_settings_introspection_never_exposes_env_secrets(self):
        cfg = self._write_json("claude.json", {
            "model": "opus",
            "env": {"ANTHROPIC_API_KEY": "sk-secret-do-not-leak"},
            "permissions": {
                "defaultMode": "default",
                "allow": ["Read", "Grep"],
                "ask": ["Bash(rm -rf *)"],
                "deny": ["mcp__github__delete_repo"],
            },
        })
        manifest = agents.inspect("claude", settings_paths=[cfg], include_models=False)
        self.assertTrue(manifest["tools"]["headless_write"])
        self.assertTrue(manifest["tools"]["enforces_allowlist"])
        # Single-tool MCP deny must NOT flip global mcp_allowed to False (M7).
        self.assertTrue(manifest["permissions"]["mcp_allowed"])
        self.assertNotIn("sk-secret-do-not-leak", json.dumps(manifest))

    def test_write_rule_parsing_handles_wildcards_and_path_scoped_denies(self):
        # H3: Edit(**) is a total block.
        cfg_block = self._write_json("block.json", {"permissions": {"deny": ["Edit(**)"]}})
        m_block = agents.inspect("claude", settings_paths=[cfg_block], include_models=False)
        self.assertFalse(m_block["tools"]["headless_write"])
        self.assertIn("Edit(**)", m_block["tools"]["write_blocked_reason"])

        # H3: path-scoped rules populate denied_write_paths without blocking all writes.
        cfg_scoped = self._write_json("scoped.json", {
            "permissions": {
                "deny": ["Edit(src/**)", "Write(./secrets/**)"],
                "ask": ["write_file(docs/*)"],
            }
        })
        m_scoped = agents.inspect("claude", settings_paths=[cfg_scoped], include_models=False)
        self.assertTrue(m_scoped["tools"]["headless_write"])
        self.assertEqual(m_scoped["tools"]["denied_write_paths"], ["src/**", "./secrets/**", "docs/*"])

    def test_managed_settings_beat_user_and_repo_settings_are_read(self):
        # H4: user < project < local < managed
        user = self._write_json("user.json", {"model": "user-model", "permissions": {"ask": []}})
        repo = self.dir / "repo"
        self._write_json("repo/.claude/settings.json", {"model": "proj-model", "permissions": {"deny": ["Write(.env*)"]}})
        managed = self._write_json("managed.json", {"model": "managed-model", "permissions": {"deny": ["mcp(*)"]}})
        with mock.patch.dict(os.environ, {
            "CLAUDE_SETTINGS_PATH": str(user),
            "CLAUDE_MANAGED_SETTINGS_PATH": str(managed),
        }, clear=False):
            m = agents.inspect("claude", repo_top=repo, include_models=False)
        self.assertEqual(m["default_model"], "managed-model")
        self.assertIn(".env*", m["tools"]["denied_write_paths"])
        self.assertFalse(m["permissions"]["mcp_allowed"])

    def test_cached_live_denial_downgrades_tools_until_settings_fingerprint_changes(self):
        # C1: cached live denial MUST downgrade tools.headless_write when fingerprint & TTL match.
        cfg = self._write_json("agy-live.json", {"agentMode": "accept-edits", "permissions": {"ask": []}})
        first = agents.inspect("agy", settings_paths=[cfg], include_models=False)
        cached = {
            "models": [],
            "models_source": "default",
            "fingerprint": first["fingerprint"],
            "live": {
                "headless_read": True,
                "headless_write": False,
                "read_error": None,
                "write_error": "runtime PreToolUse hook denied write_file",
                "probed_at": time.time(),
            },
        }
        replayed = agents.inspect("agy", settings_paths=[cfg], include_models=False, cached=cached)
        self.assertFalse(replayed["tools"]["headless_write"])
        self.assertIn("PreToolUse", replayed["tools"]["write_blocked_reason"])

        # Changing the settings file invalidates the stale live denial automatically!
        cfg.write_text(json.dumps({"agentMode": "accept-edits", "permissions": {"ask": [], "allow": ["read_file(*)"]}}), encoding="utf-8")
        refreshed = agents.inspect("agy", settings_paths=[cfg], include_models=False, cached=cached)
        self.assertTrue(refreshed["tools"]["headless_write"])

    def test_parse_agy_models_strips_spinner_and_headers(self):
        raw = (
            "\r\x1b[2K⠋ Fetching available models...\r"
            "MODEL    DESCRIPTION\n"
            "gemini-4-carbon-medium\tGemini Carbon (Medium)\n"
            "gemini-4-neon-medium      Gemini Neon (Medium)\n"
            "claude-sonnet-5-5-medium\tClaude Sonnet 5.5 (Medium)\n"
        )
        models = agents._parse_agy_models(raw)
        self.assertEqual(models, ["gemini-4-carbon-medium", "gemini-4-neon-medium", "claude-sonnet-5-5-medium"])


class CapabilityConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.dict(os.environ, {"SWARM_CONFIG": str(Path(self.tmp.name) / "swarm.json")}, clear=False)
        self.patch.start()
        os.environ.pop("SWARM_TEAM", None)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_save_capabilities_is_privacy_safe_and_preserves_team(self):
        env.save_team("claude,claude,agy")
        manifest = {
            "schema_version": 1,
            "kind": "agy",
            "models": ["gemini-4-neon-medium"],
            "models_source": "live",
            "fingerprint": {"/tmp/x": [1, 2]},
            "permissions": {"ask": ["Bash(curl https://internal-secret.corp/)"]},
            "live": {"headless_read": True, "headless_write": False, "probed_at": 123.0},
        }
        env.save_capabilities({"agy": manifest})
        self.assertEqual(env.saved_team(), "claude,claude,agy")
        raw = Path(os.environ["SWARM_CONFIG"]).read_text(encoding="utf-8")
        # M2: raw permission rules must NOT be persisted in swarm.json.
        self.assertNotIn("internal-secret.corp", raw)
        self.assertEqual(env.saved_capabilities()["agy"]["live"]["headless_write"], False)

        env.save_team(None)
        self.assertIsNone(env.saved_team())
        self.assertEqual(env.saved_capabilities()["agy"]["live"]["headless_write"], False)


class AutoTeamCapabilityTests(unittest.TestCase):
    def test_default_behavior_unchanged_when_all_can_write(self):
        self.assertEqual(env.auto_team(host="claude", have=["claude", "agy"], caps={}), "claude,agy,claude")
        self.assertEqual(env.auto_team(host="agy", have=["claude", "agy"], caps={}), "agy,claude,agy")

    def test_avoids_non_writing_agy_as_builder_from_claude_host(self):
        caps = {"agy": {"tools": {"headless_read": True, "headless_write": False}}}
        self.assertEqual(env.auto_team(host="claude", have=["claude", "agy"], caps=caps), "claude,claude,agy")

    def test_avoids_non_writing_agy_as_builder_from_agy_host(self):
        caps = {"agy": {"tools": {"headless_read": True, "headless_write": False}}}
        self.assertEqual(env.auto_team(host="agy", have=["claude", "agy"], caps=caps), "agy,claude,agy")

    def test_three_agents_picks_writable_builder(self):
        caps = {"agy": {"tools": {"headless_read": True, "headless_write": False}}}
        self.assertEqual(env.auto_team(host="claude", have=["claude", "agy", "pi"], caps=caps), "claude,pi,agy")

    def test_validate_team_rejects_unwritable_builder(self):
        caps = {
            "agy": {
                "tools": {
                    "headless_read": True,
                    "headless_write": False,
                    "write_blocked_reason": "write_file(*) is in permissions.ask",
                }
            }
        }
        team = env.parse_team("claude,agy,claude")
        with self.assertRaises(comm.CommError) as ctx:
            env.validate_team_capabilities(team, caps=caps)
        self.assertIn("agy-builder", str(ctx.exception))
        self.assertIn("write_file(*)", str(ctx.exception))

    def test_validate_team_allows_valid_claude_model_ids_and_only_rejects_live_catalog_mismatch(self):
        # H2: default/cached catalogs must NEVER reject valid Claude model IDs, ARNs, or [1m] variants.
        default_caps = {
            "claude": {"models": ["sonnet", "opus", "haiku"], "models_source": "default", "tools": {"headless_read": True, "headless_write": True}},
            "agy": {"models": ["gemini-4-neon-medium"], "models_source": "live", "tools": {"headless_read": True, "headless_write": True}},
        }
        for model in ("claude-opus-5-5", "opus[1m]", "arn:aws:bedrock:us-east-1:123:inference-profile/us.anthropic.claude"):
            env.validate_team_capabilities(env.parse_team(f"claude:{model},claude,agy:gemini-4-neon-medium"), caps=default_caps)

        # Live catalog mismatch for agy IS rejected.
        with self.assertRaises(comm.CommError) as ctx:
            env.validate_team_capabilities(env.parse_team("claude,claude,agy:nonexistent-model"), caps=default_caps)
        self.assertIn("nonexistent-model", str(ctx.exception))

    def test_validate_team_allows_unwritable_agent_as_lead_or_reviewer(self):
        caps = {"agy": {"tools": {"headless_read": True, "headless_write": False}}}
        env.validate_team_capabilities(env.parse_team("claude,claude,agy"), caps=caps)
        env.validate_team_capabilities(env.parse_team("agy,claude,agy"), caps=caps)


class PromptRuleTests(unittest.TestCase):
    def test_agy_gets_no_shell_rule_while_claude_does_not(self):
        agy_rule = agents.prompt_rules("agy", write=False)
        claude_rule = agents.prompt_rules("claude", write=False)
        self.assertIn("shell", agy_rule.lower())
        self.assertEqual(claude_rule, "")

    def test_denied_write_paths_are_exposed_to_lead_and_builder(self):
        agy_caps = agents.capabilities("agy", {"agy": {"tools": {"denied_write_paths": [".git/**", "**/.env*"]}}})
        claude_caps = agents.capabilities("claude", {})
        rule_builder = agents.prompt_rules("agy", write=True, caps=agy_caps)
        rule_lead = agents.prompt_rules("claude", write=False, caps=claude_caps, builder_caps=agy_caps)
        self.assertIn(".git/**", rule_builder)
        self.assertIn("**/.env*", rule_lead)


class ProbeTests(unittest.TestCase):
    def test_probe_detects_write_denial(self):
        res = agents.probe("agy", backend=FakeProbeBackend(read_ok=True, write_ok=False))
        self.assertTrue(res["headless_read"])
        self.assertFalse(res["headless_write"])
        self.assertIn("write_file", res["write_error"])

    def test_probe_detects_silent_no_edit(self):
        res = agents.probe("agy", backend=FakeProbeBackend(read_ok=True, write_ok=True, write_edits_file=False))
        self.assertTrue(res["headless_read"])
        self.assertFalse(res["headless_write"])
        self.assertIn("did not modify", res["write_error"])

    def test_probe_succeeds_when_file_updated(self):
        res = agents.probe("claude", backend=FakeProbeBackend(read_ok=True, write_ok=True, write_edits_file=True))
        self.assertTrue(res["headless_read"])
        self.assertTrue(res["headless_write"])
        self.assertIsNone(res["write_error"])


if __name__ == "__main__":
    unittest.main()
