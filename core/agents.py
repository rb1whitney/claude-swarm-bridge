"""How one agent takes one turn: a one-shot command by default, or a session on a local Omnigent server."""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import comm

TURN_SECONDS = int(os.environ.get("SWARM_TURN_SECONDS", "900"))
PROBE_SECONDS = int(os.environ.get("SWARM_PROBE_SECONDS", "90"))
LIVE_CACHE_TTL = 24 * 3600
DEFAULT_URL = "http://127.0.0.1:6767"

CAPABILITIES = {
    "claude": {
        "headless_read": True,
        "headless_write": True,
        "headless_shell": False,
        "enforces_allowlist": True,
        "denied_write_paths": [],
        "interactive_protocols": ["bg-attach"],
        "default_models": ["sonnet", "opus", "haiku"],
    },
    "pi": {
        "headless_read": True,
        "headless_write": True,
        "headless_shell": False,
        "enforces_allowlist": False,
        "denied_write_paths": [],
        "interactive_protocols": [],
        "default_models": [],
    },
    "agy": {
        "headless_read": True,
        "headless_write": True,
        "headless_shell": False,
        "enforces_allowlist": False,
        "denied_write_paths": [],
        "interactive_protocols": ["acp", "hub"],
        "default_models": [],
    },
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_AGY_MODEL_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{2,})(?:\t|\s{2,}).+$")
_WRITE_TOOL_RE = re.compile(
    r"^\s*(write_file|edit_file|write_to_file|replace_file_content|multi_replace_file_content|"
    r"apply_patch|write|edit|multiedit)\s*(?:\(\s*(.*?)\s*\))?\s*$",
    re.IGNORECASE,
)
_GLOBAL_WILDCARDS = frozenset({"", "*", "**", "/**", "./**", "./*"})
_GLOBAL_MCP_DENY = frozenset({"mcp", "mcp(*)", "mcp(**)", "mcp__*"})


def _settings_tiers(kind, repo_top=None):
    """Ordered (tier, path) list from lowest to highest precedence: user < project < local < managed."""
    tiers = []
    repo = Path(repo_top).expanduser() if repo_top else None
    if kind == "agy":
        user_path = os.environ.get("AGY_SETTINGS_PATH") or "~/.gemini/antigravity-cli/settings.json"
        tiers.append(("user", Path(user_path).expanduser()))
        if repo:
            tiers.append(("project", repo / ".agents" / "settings.json"))
            tiers.append(("local", repo / ".agents" / "settings.local.json"))
        managed_override = os.environ.get("AGY_MANAGED_SETTINGS_PATH")
        if managed_override:
            tiers.append(("managed", Path(managed_override).expanduser()))
        else:
            tiers.append(("managed", Path("/Library/Application Support/Antigravity/managed-settings.json")))
            tiers.append(("managed", Path("/etc/antigravity/managed-settings.json")))
    elif kind == "claude":
        cfg_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()
        user_path = os.environ.get("CLAUDE_SETTINGS_PATH") or str(cfg_dir / "settings.json")
        tiers.append(("user", Path(user_path).expanduser()))
        if repo:
            tiers.append(("project", repo / ".claude" / "settings.json"))
            tiers.append(("local", repo / ".claude" / "settings.local.json"))
        managed_override = os.environ.get("CLAUDE_MANAGED_SETTINGS_PATH")
        if managed_override:
            tiers.append(("managed", Path(managed_override).expanduser()))
        else:
            tiers.append(("managed", Path("/Library/Application Support/ClaudeCode/managed-settings.json")))
            tiers.append(("managed", Path("/etc/claude-code/managed-settings.json")))
    return tiers


def _read_policy_settings(tier_paths):
    """Extract only non-secret policy & model fields in precedence order (lowest -> highest tier)."""
    sources = []
    fingerprint = {}
    merged = {
        "model": None,
        "agent_mode": None,
        "tool_permission": None,
        "allow_non_workspace_access": None,
        "allow": [],
        "ask": [],
        "deny": [],
    }
    for entry in tier_paths:
        raw = entry[1] if isinstance(entry, tuple) else entry
        path = Path(raw).expanduser()
        if not path.is_file():
            continue
        try:
            st = path.stat()
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sources.append(str(path))
        fingerprint[str(path)] = [st.st_mtime_ns, st.st_size]
        if isinstance(data.get("model"), str) and data["model"].strip():
            merged["model"] = data["model"].strip()
        if isinstance(data.get("agentMode"), str):
            merged["agent_mode"] = data["agentMode"]
        if isinstance(data.get("toolPermission"), str):
            merged["tool_permission"] = data["toolPermission"]
        if isinstance(data.get("allowNonWorkspaceAccess"), bool):
            merged["allow_non_workspace_access"] = data["allowNonWorkspaceAccess"]
        perms = data.get("permissions")
        if isinstance(perms, dict):
            if isinstance(perms.get("defaultMode"), str):
                merged["agent_mode"] = perms["defaultMode"]
            for bucket in ("allow", "ask", "deny"):
                vals = perms.get(bucket)
                if isinstance(vals, list):
                    merged[bucket].extend(str(v) for v in vals if isinstance(v, str))
    for bucket in ("allow", "ask", "deny"):
        merged[bucket] = list(dict.fromkeys(merged[bucket]))
    return sources, fingerprint, merged


def _parse_agy_models(text):
    """Extract model IDs from `agy models` output after stripping ANSI codes and spinner frames."""
    cleaned = _ANSI_RE.sub("", text).replace("\r", "\n")
    found = []
    for line in cleaned.splitlines():
        match = _AGY_MODEL_RE.match(line.strip())
        if not match:
            continue
        mid = match.group(1)
        if ("-" in mid or "." in mid) and mid.lower() not in ("model", "models", "id", "name"):
            found.append(mid)
    return list(dict.fromkeys(found))


def _discover_models(kind, configured_model=None):
    """Return (models_list, source) where source is 'live' or 'default'."""
    base = list(CAPABILITIES.get(kind, {}).get("default_models", []))
    if kind == "agy" and shutil.which("agy"):
        env = {**os.environ, "AGENT_COMM_HOOKS": "0", "SWARM_TURN": "1"}
        try:
            with tempfile.TemporaryDirectory(prefix="swarm-models-") as tmp:
                r = subprocess.run(["agy", "models"], cwd=tmp, env=env, capture_output=True,
                                   text=True, timeout=15, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                parsed = _parse_agy_models(r.stdout + "\n" + r.stderr)
                if parsed:
                    return parsed, "live"
        except (OSError, subprocess.SubprocessError):
            pass
    if configured_model and kind == "claude" and configured_model not in base:
        base.append(configured_model)
    return base, "default"


def _analyze_write_rules(policy):
    """Return (global_blocker_reason, denied_write_paths) from permissions.deny and permissions.ask."""
    blocker = None
    denied_paths = []
    for bucket in ("deny", "ask"):
        for rule in policy.get(bucket, []):
            match = _WRITE_TOOL_RE.match(rule)
            if not match:
                continue
            spec = (match.group(2) or "").strip()
            if spec in _GLOBAL_WILDCARDS:
                if blocker is None:
                    why = "headless mode auto-denies ask rules" if bucket == "ask" else "denied by policy"
                    blocker = f"{rule} is in permissions.{bucket} ({why})"
            elif spec not in denied_paths:
                denied_paths.append(spec)
    return blocker, denied_paths


def _mcp_allowed(policy):
    """False only when MCP is globally denied (bare mcp, mcp(*), mcp(**), or mcp__*)."""
    return not any(r.strip().lower() in _GLOBAL_MCP_DENY for r in policy.get("deny", []))


def compact_cache_entry(manifest):
    """Privacy-safe subset of a manifest suitable for persisting in swarm.json (no raw rule text or paths)."""
    return {
        "models": list(manifest.get("models") or []),
        "models_source": manifest.get("models_source", "default"),
        "fingerprint": dict(manifest.get("fingerprint") or {}),
        "live": dict(manifest["live"]) if isinstance(manifest.get("live"), dict) else None,
    }


def inspect(kind, live=False, settings_paths=None, repo_top=None, include_models=True, cached=None, backend=None):
    """Build a normalized v1 Agent Capability Manifest from native config, model catalog, and optional live probe."""
    base = CAPABILITIES.get(kind, {
        "headless_read": True,
        "headless_write": True,
        "headless_shell": False,
        "enforces_allowlist": False,
        "denied_write_paths": [],
        "interactive_protocols": [],
        "default_models": [],
    })
    tier_paths = _settings_tiers(kind, repo_top=repo_top) if settings_paths is None else settings_paths
    sources, fingerprint, policy = _read_policy_settings(tier_paths)
    if include_models:
        models, models_source = _discover_models(kind, policy["model"])
    else:
        models = list(base.get("default_models", []))
        if kind == "claude" and policy["model"] and policy["model"] not in models:
            models.append(policy["model"])
        models_source = "default"

    write_blocker, policy_denied_paths = _analyze_write_rules(policy)
    headless_read = base["headless_read"]
    headless_write = base["headless_write"] and write_blocker is None
    denied_paths = list(dict.fromkeys([*base.get("denied_write_paths", []), *policy_denied_paths]))

    manifest = {
        "schema_version": 1,
        "kind": kind,
        "installed": shutil.which(kind) is not None,
        "default_model": policy["model"],
        "models": models,
        "models_source": models_source,
        "fingerprint": fingerprint,
        "config": {
            "sources": sources,
            "agent_mode": policy["agent_mode"],
            "tool_permission": policy["tool_permission"],
            "allow_non_workspace_access": policy["allow_non_workspace_access"],
        },
        "permissions": {
            "allow_count": len(policy["allow"]),
            "ask_count": len(policy["ask"]),
            "deny_count": len(policy["deny"]),
            "ask": policy["ask"],
            "deny": policy["deny"],
            "mcp_allowed": _mcp_allowed(policy),
        },
        "tools": {
            "enforces_allowlist": base["enforces_allowlist"],
            "headless_read": headless_read,
            "headless_write": headless_write,
            "headless_shell": base["headless_shell"],
            "write_blocked_reason": write_blocker,
            "denied_write_paths": denied_paths,
        },
        "approval": {
            "headless_mode": "auto-deny",
            "interactive_protocols": list(base.get("interactive_protocols", [])),
        },
        "live": None,
    }

    # Replay cached catalog & live probe results ONLY when settings fingerprint still matches and TTL is fresh.
    if isinstance(cached, dict):
        if not manifest["models"] and isinstance(cached.get("models"), list) and cached["models"]:
            manifest["models"] = list(cached["models"])
            manifest["models_source"] = "cache"
        cached_live = cached.get("live")
        same_fp = cached.get("fingerprint") == fingerprint
        fresh_ttl = (
            isinstance(cached_live, dict)
            and isinstance(cached_live.get("probed_at"), (int, float))
            and (time.time() - cached_live["probed_at"]) <= LIVE_CACHE_TTL
        )
        if same_fp and fresh_ttl:
            manifest["live"] = dict(cached_live)
            if cached_live.get("headless_read") is False:
                manifest["tools"]["headless_read"] = False
            if cached_live.get("headless_write") is False:
                manifest["tools"]["headless_write"] = False
                manifest["tools"]["write_blocked_reason"] = (
                    manifest["tools"]["write_blocked_reason"] or cached_live.get("write_error")
                )

    if live:
        probed = probe(kind, backend=backend)
        manifest["live"] = {
            "headless_read": probed["headless_read"],
            "headless_write": probed["headless_write"],
            "read_error": probed["read_error"],
            "write_error": probed["write_error"],
            "probed_at": probed["probed_at"],
        }
        if not probed["headless_read"]:
            manifest["tools"]["headless_read"] = False
        if not probed["headless_write"]:
            manifest["tools"]["headless_write"] = False
            manifest["tools"]["write_blocked_reason"] = (
                manifest["tools"]["write_blocked_reason"] or probed["write_error"]
            )
    return manifest


def capabilities(kind, overrides=None):
    """Return normalized tools/capability view for an agent kind from defaults and optional manifest overrides."""
    base = CAPABILITIES.get(kind, {
        "headless_read": True,
        "headless_write": True,
        "headless_shell": False,
        "enforces_allowlist": False,
        "denied_write_paths": [],
    })
    tools = {
        "headless_read": base["headless_read"],
        "headless_write": base["headless_write"],
        "headless_shell": base["headless_shell"],
        "enforces_allowlist": base["enforces_allowlist"],
        "denied_write_paths": list(base.get("denied_write_paths", [])),
        "write_blocked_reason": None,
    }
    extra = (overrides or {}).get(kind)
    if isinstance(extra, dict):
        src = extra.get("tools") if isinstance(extra.get("tools"), dict) else extra
        for key in ("headless_read", "headless_write", "headless_shell", "enforces_allowlist", "write_blocked_reason"):
            if key in src:
                tools[key] = src[key]
        if isinstance(src.get("denied_write_paths"), list):
            tools["denied_write_paths"] = list(src["denied_write_paths"])
    return tools


def prompt_rules(kind, write, caps=None, builder_caps=None):
    """Return extra prompt constraints derived from the agent's headless capability profile."""
    caps = capabilities(kind) if caps is None else (caps.get("tools") if isinstance(caps.get("tools"), dict) else caps)
    b_caps = (builder_caps.get("tools") if isinstance(builder_caps, dict) and isinstance(builder_caps.get("tools"), dict)
              else builder_caps)
    rules = []
    if not caps.get("enforces_allowlist", False) and not caps.get("headless_shell", False):
        allowed = "file-read and file-edit tools" if write else "file-read tools"
        rules.append(
            f"Headless mode: do not call shell or command tools; use {allowed} only (the workflow runs checks for you)."
        )
    denied = list(caps.get("denied_write_paths") or []) if write else []
    if isinstance(b_caps, dict) and b_caps.get("denied_write_paths"):
        denied = list(dict.fromkeys([*denied, *b_caps["denied_write_paths"]]))
    if denied:
        rules.append(f"Policy-denied write paths (do not plan or attempt edits here): {', '.join(denied)}.")
    return " ".join(rules)


def probe(kind, model=None, backend=None):
    """Empirically verify headless read and write capabilities for an agent kind in a throwaway folder."""
    runner = backend or CliBackend(timeout=PROBE_SECONDS)
    member = {"name": kind, "kind": kind, "model": model}
    result = {
        "headless_read": False,
        "headless_write": False,
        "read_error": None,
        "write_error": None,
        "probed_at": round(time.time(), 3),
    }
    with tempfile.TemporaryDirectory(prefix=f"swarm-probe-{kind}-") as tmp:
        try:
            runner.turn(member, "Reply with the single word ready. Do not call any tools or shell commands.", tmp, False)
            result["headless_read"] = True
        except comm.CommError as exc:
            result["read_error"] = comm._printable(str(exc), 200)
            result["write_error"] = "skipped because read probe failed"
            return result
        target = Path(tmp) / "probe.txt"
        target.write_text("before\n", encoding="utf-8")
        try:
            runner.turn(
                member,
                "Edit probe.txt so its contents change from before to after. "
                "Use file-edit/write tools only; do not call shell or command tools.",
                tmp,
                True,
            )
            if "after" in target.read_text(encoding="utf-8"):
                result["headless_write"] = True
            else:
                result["write_error"] = f"{kind} did not modify probe.txt in headless write mode"
        except comm.CommError as exc:
            result["write_error"] = comm._printable(str(exc), 200)
    return result

_running, _guard = set(), threading.Lock()
_stopping = False


def run(cmd, cwd, timeout, stdin=None, env=None, shell=False):
    """Run in its own process group so a timeout or a cancel also ends whatever the command started."""
    with _guard:
        if _stopping:
            raise comm.CommError("cancelled")
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, shell=shell, text=True, errors="replace", start_new_session=True,
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        _running.add(proc)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        return proc.returncode, out, err
    except BaseException as exc:
        _kill(proc)
        out, err = proc.communicate()
        if isinstance(exc, subprocess.TimeoutExpired):
            return 124, out, f"{err}\ntimed out after {timeout} seconds"
        raise
    finally:
        with _guard:
            _running.discard(proc)


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def stop_all():
    """For a signal handler: end every turn in progress and let none start."""
    global _stopping
    _stopping = True
    for proc in list(_running):
        _kill(proc)


class CliBackend:
    """One command per turn. The thread is in the prompt, so no session has to stay alive."""

    def __init__(self, timeout=None):
        self.timeout = TURN_SECONDS if timeout is None else timeout

    def check(self, team):
        missing = sorted({m["kind"] for m in team if shutil.which(m["kind"]) is None})
        if missing:
            raise comm.CommError(f"Not on PATH: {', '.join(missing)}. Install it, or choose others with --team.")

    @staticmethod
    def command(member, prompt, write, timeout=None):
        """(argv, stdin). Nobody is offered a shell: the builder edits files and the workflow runs the checks."""
        kind, model = member["kind"], member.get("model")
        secs = TURN_SECONDS if timeout is None else timeout
        if kind == "claude":
            cmd = ["claude", "-p", "--no-session-persistence", "--strict-mcp-config",
                   "--tools", "Read,Grep,Glob,Edit,Write" if write else "Read,Grep,Glob"]
            cmd += ["--permission-mode", "acceptEdits"] if write else []
        elif kind == "pi":
            # The user's own extensions stay on, since they may hold the login. --tools limits
            # pi's own tools, but a provider that brings its own (pi-antigravity does) ignores it: flow.tidy and the
            # check for edits during review are what cover that.
            cmd = ["pi", "-p", "--no-session", "--no-approve", "--no-mcp",
                   "--tools", "read,grep,find,ls,edit,write" if write else "read,grep,find,ls"]
        else:
            cmd = ["agy", "--mode", "accept-edits" if write else "plan", "--print-timeout", f"{secs}s"]
        if model:
            cmd += ["--model", model]
        if kind == "claude":
            return cmd, prompt
        return (cmd + [prompt] if kind == "pi" else cmd + ["-p", prompt]), None

    def turn(self, member, prompt, cwd, write):
        cmd, stdin = self.command(member, prompt, write, timeout=self.timeout)
        # SWARM_TURN keeps this project's own plugins quiet inside the agents they start.
        env = {**os.environ, "AGENT_COMM_HOOKS": "0", "SWARM_TURN": "1"}
        code, out, err = run(cmd, cwd, self.timeout + 15, stdin, env)
        if code != 0 or not out.strip():
            detail = (err.strip() or out.strip() or "no output").splitlines()[-1]
            raise comm.CommError(
                f"{member['name']} failed (exit {code}): {comm._printable(detail)}. "
                f"Does `{member['kind']}` answer when you run it yourself?")
        return out.strip()

    def where(self, member):
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


# The server is on this machine: prompts must not go through a proxy, or follow a redirect elsewhere.
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class OmnigentBackend:
    """One session per agent on an already running local Omnigent server; each turn wakes it."""

    def __init__(self, url=None, sessions=None, poll=2.0, direct=None):
        self.direct = direct or CliBackend()
        self.url = (url or os.environ.get("SWARM_OMNIGENT_URL") or DEFAULT_URL).rstrip("/")
        self.sessions = {} if sessions is None else sessions
        self.poll = poll
        parsed = urllib.parse.urlparse(self.url)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise comm.CommError(f"Omnigent must be a local http server, not {comm._printable(self.url)}")

    def _req(self, path, data=None):
        req = urllib.request.Request(
            f"{self.url}{path}", None if data is None else json.dumps(data).encode(),
            {"Content-Type": "application/json"},
        )
        try:
            with LOCAL.open(req, timeout=60) as resp:
                raw = resp.read()
        except (urllib.error.URLError, OSError) as exc:
            raise comm.CommError(f"Omnigent request to {self.url} failed: {exc}") from exc
        return json.loads(raw) if raw.strip() else {}

    def check(self, team):
        if shutil.which("omnigent") is None:
            raise comm.CommError("omnigent is not on PATH. Install it, or leave out --omnigent.")
        try:
            self._req("/v1/sessions?limit=1")
        except comm.CommError as exc:
            raise comm.CommError(f"{exc}. Start it with: omnigent start --no-open") from exc

    def _answers(self, sid):
        page = self._req(f"/v1/sessions/{sid}/items?limit=100&order=desc")
        return [
            (i.get("id"), "".join(c.get("text", "") for c in i.get("content") or [] if isinstance(c, dict)))
            for i in page.get("data", []) if i.get("type") == "message" and i.get("role") == "assistant"
        ]

    def turn(self, member, prompt, cwd, write):
        # In a new worktree agy's terminal first asks whether to trust the folder, which fails the Omnigent turn.
        # That answer is the user's, so agy runs as a one-shot command here too.
        if member["kind"] == "agy":
            return self.direct.turn(member, prompt, cwd, write)
        sid, before = self.sessions.get(member["name"]), set()
        if sid is None:
            cmd = ["omnigent", "session", "create", "--server", self.url,
                   "--agent", member["kind"], "--workspace", str(cwd), "--title", member["name"],
                   "--message-file", "-", "--json"]
            if member.get("model"):
                cmd += ["--model", member["model"]]
            if member["kind"] == "claude":
                cmd += ["--permission-mode", "auto"]
            code, out, err = run(cmd, cwd, 180, prompt)
            match = re.search(r"\b(?:conv_)?[0-9a-f]{32}\b", out)
            if code != 0 or not match:
                detail = (err.strip() or out.strip() or "no session id").splitlines()[-1]
                raise comm.CommError(f"Omnigent could not start {member['name']}: {comm._printable(detail)}")
            sid = self.sessions[member["name"]] = match.group(0)
        else:
            before = {i for i, _ in self._answers(sid)}
            self._req(f"/v1/sessions/{sid}/events", {
                "type": "message",
                "data": {"role": "user", "content": [{"type": "input_text", "text": prompt}]},
            })
        deadline, last, steady = time.time() + TURN_SECONDS, None, 0
        while time.time() < deadline:
            time.sleep(self.poll)
            status = self._req(f"/v1/sessions/{sid}").get("status")
            fresh = [(i, t) for i, t in self._answers(sid) if i not in before and t.strip()]
            if status == "failed":
                raise comm.CommError(f"{member['name']} failed in Omnigent. Open {self.where(member)}")
            # A session can look idle between steps, so the same answer must hold for two polls.
            steady = steady + 1 if status == "idle" and fresh and fresh[0] == last else 0
            last = fresh[0] if fresh else None
            if steady >= 2:
                return last[1].strip()
        raise comm.CommError(
            f"{member['name']} did not answer in {TURN_SECONDS} seconds. "
            f"It may be waiting for you: {self.where(member)}"
        )

    def where(self, member):
        sid = self.sessions.get(member["name"])
        return f"{self.url}/c/{sid}" if sid else None


def backend(name, sessions=None):
    return OmnigentBackend(sessions=sessions) if name == "omnigent" else CliBackend()
