"""What the workflow finds out about this machine: repository, board, installed agents, test command."""

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import agents
import comm

KINDS = ("claude", "pi", "agy")
# Only Claude gets a model by default, to keep a person's most expensive default out of a three-agent run.
DEFAULT_MODELS = {"claude": "sonnet"}
ROLES = ("lead", "builder", "reviewer", "advisor", "advisor2")
CONFIG = "~/.config/agent-comm/swarm.json"


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise comm.CommError(f"git {args[0]} failed: {comm._printable(r.stderr.strip())}")
    return r.stdout


def repo_top(cwd):
    try:
        return Path(git(cwd, "rev-parse", "--show-toplevel").strip())
    except (comm.CommError, OSError):
        return None


def board_root(cwd):
    """One board per repository: subfolders and linked worktrees share the main checkout's board."""
    named = os.environ.get("AGENT_COMM_ROOT")
    if named:
        path = Path(named).expanduser()
        return path if path.is_absolute() else Path(cwd) / path
    base = repo_top(cwd) or Path(cwd)
    try:
        common = Path(cwd, git(cwd, "rev-parse", "--git-common-dir").strip()).resolve()
        if common.name == ".git":
            base = common.parent
    except (comm.CommError, OSError):
        pass
    return base / ".agent" / "comm"


def state_dir():
    base = Path(os.environ.get("AGENT_COMM_STATE", comm.DEFAULT_STATE_DIR)).expanduser()
    path = base / "swarm" / "solve"
    comm._mkdir(path)
    return path


# --- team ---------------------------------------------------------------------------------------

def config_path():
    return Path(os.environ.get("SWARM_CONFIG", CONFIG)).expanduser()


def _load_config():
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise comm.CommError(f"Cannot read {config_path()}: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _save_config(data):
    path = config_path()
    if not data:
        path.unlink(missing_ok=True)
    else:
        comm._atomic_write(path, json.dumps(data, indent=2) + "\n")


def saved_team():
    if os.environ.get("SWARM_TEAM"):
        return os.environ["SWARM_TEAM"]
    team = _load_config().get("team")
    return team if isinstance(team, str) and team.strip() else None


def save_team(text):
    data = _load_config()
    if text is None:
        data.pop("team", None)
    else:
        data["team"] = text
    _save_config(data)


def saved_capabilities():
    caps = _load_config().get("capabilities")
    return caps if isinstance(caps, dict) else {}


def save_capabilities(caps):
    data = _load_config()
    compact = {
        kind: (agents.compact_cache_entry(val) if isinstance(val, dict) and "schema_version" in val else val)
        for kind, val in caps.items()
    }
    data["capabilities"] = compact
    _save_config(data)


def installed():
    return [k for k in KINDS if shutil.which(k)]


def _tools_of(kind, caps):
    entry = (caps or {}).get(kind)
    if not isinstance(entry, dict):
        return {}
    return entry.get("tools") if isinstance(entry.get("tools"), dict) else entry


def _can_read(kind, caps):
    return _tools_of(kind, caps).get("headless_read", True) is not False


def _can_write(kind, caps):
    return _tools_of(kind, caps).get("headless_write", True) is not False


def effective_capabilities(have=None, repo_top=None, include_models=False, live=False):
    """Inspect native agent settings/models (in parallel when live) and merge with cached capabilities."""
    have = installed() if have is None else have
    cached = saved_capabilities()
    if live and len(have) > 1:
        out = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(have)) as pool:
            jobs = {
                pool.submit(agents.inspect, kind, live=True, repo_top=repo_top,
                            include_models=include_models, cached=cached.get(kind)): kind
                for kind in have
            }
            for job in concurrent.futures.as_completed(jobs):
                out[jobs[job]] = job.result()
        return {k: out[k] for k in have if k in out}
    return {
        kind: agents.inspect(kind, live=live, repo_top=repo_top,
                             include_models=include_models, cached=cached.get(kind))
        for kind in have
    }


def parse_team(text):
    """First agent leads, second builds, third reviews (with two, the lead reviews). Others only advise."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not 2 <= len(parts) <= len(ROLES):
        raise comm.CommError("A team is 2 to 5 agents, for example: claude,pi,agy")
    team = []
    for part, role in zip(parts, ROLES, strict=False):
        kind, _, model = part.partition(":")
        if kind not in KINDS:
            raise comm.CommError(f"Unknown agent '{comm._printable(kind)}'. Choose from {', '.join(KINDS)}.")
        model = model or DEFAULT_MODELS.get(kind)
        if model and (model.startswith("-") or any(c.isspace() for c in model)):
            raise comm.CommError(f"Invalid model '{comm._printable(model)}'")
        team.append({"name": f"{kind}-{role}", "kind": kind, "model": model, "role": role})
    return team


def auto_team(host=None, have=None, caps=None):
    """The agent you are in leads; pick a writable builder and a distinct reviewer when capabilities allow."""
    have = installed() if have is None else have
    if not have:
        raise comm.CommError("None of claude, pi or agy is on PATH, so there is nobody to ask.")
    caps = effective_capabilities(have, include_models=False) if caps is None else caps
    order = [k for k in have if k == host] + [k for k in have if k != host]
    if len(order) == 1:
        return ",".join(order * 3)
    readable = [k for k in order if _can_read(k, caps)] or order
    lead = readable[0]
    others = [k for k in readable if k != lead]
    writable_others = [k for k in others if _can_write(k, caps)]
    if writable_others:
        builder = writable_others[0]
    elif _can_write(lead, caps):
        builder = lead
    else:
        builder = others[0] if others else lead
    remaining = [k for k in readable if k not in (lead, builder)]
    if remaining:
        reviewer = remaining[0]
    elif builder != lead:
        reviewer = lead
    else:
        reviewer = others[0] if others else lead
    return ",".join([lead, builder, reviewer])


def validate_team_capabilities(team, caps=None, repo_top=None):
    """Fail fast before spending tokens if an assigned role or live-catalog model violates known capabilities."""
    all_have = installed()
    caps = effective_capabilities(list(dict.fromkeys([*(m["kind"] for m in team), *all_have])),
                                  repo_top=repo_top, include_models=False) if caps is None else caps
    for member in team:
        entry = caps.get(member["kind"])
        if not isinstance(entry, dict):
            continue
        tools = _tools_of(member["kind"], caps)
        if tools.get("headless_read") is False:
            live_err = (entry.get("live") or {}).get("read_error") if isinstance(entry.get("live"), dict) else None
            reason = live_err or entry.get("read_error") or "headless read failed"
            raise comm.CommError(f"{member['name']} cannot run in headless mode: {reason}")
        # Only hard-fail model validation against an authoritative live catalog (never default/cache/Claude IDs).
        models = entry.get("models")
        if (member.get("model") and entry.get("models_source") == "live"
                and isinstance(models, list) and models and member["model"] not in models):
            raise comm.CommError(
                f"{member['name']} requested unknown model '{member['model']}'. "
                f"Available for {member['kind']}: {', '.join(models[:8])}"
            )
    if len(team) >= 2:
        builder = team[1]
        tools = _tools_of(builder["kind"], caps)
        if tools.get("headless_write") is False:
            entry = caps.get(builder["kind"], {})
            live_err = (entry.get("live") or {}).get("write_error") if isinstance(entry.get("live"), dict) else None
            reason = tools.get("write_blocked_reason") or live_err or "headless write is denied by policy"
            full_caps = effective_capabilities(all_have, repo_top=repo_top, include_models=False) if all_have else caps
            for k, v in caps.items():
                full_caps[k] = v
            suggestion = auto_team(host=team[0]["kind"], have=all_have, caps=full_caps) if all_have else None
            hint = f" Try --team {suggestion}" if suggestion and suggestion.split(",")[1] != builder["kind"] else ""
            raise comm.CommError(
                f"{builder['name']} cannot edit files in headless mode ({reason}).{hint}"
            )


def choose_team(text=None, host=None):
    return parse_team(text or saved_team() or auto_team(host))


def describe(team):
    return ", ".join(f"{m['name']}{' [' + m['model'] + ']' if m['model'] else ''}" for m in team)


# --- test command and dependencies ---------------------------------------------------------------

def find_check(top):
    """The project's own test command, or None. The plan shows it, so the user approves it too."""
    top = Path(top)
    try:
        scripts = json.loads((top / "package.json").read_text(encoding="utf-8")).get("scripts", {})
        test = scripts.get("test", "")
    except (OSError, ValueError, AttributeError):
        test = ""
    if test and "no test specified" not in test:
        for lock, tool in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun run")):
            if (top / lock).exists():
                return f"{tool} test"
        return "npm test"
    if (top / "Cargo.toml").exists():
        return "cargo test"
    if (top / "go.mod").exists():
        return "go test ./..."
    if any((top / f).exists() for f in ("pyproject.toml", "setup.py", "pytest.ini", "tox.ini", "tests", "test")):
        # This runs before the user approves anything, so never start a python that came with the repository.
        python = next((f"{v}/bin/python" for v in (".venv", "venv")
                       if os.access(top / v / "bin/python", os.X_OK) and not git(top, "ls-files", "--", v).strip()),
                      "python3")
        has_pytest = subprocess.run([top / python if "/" in python else python, "-c", "import pytest"],
                                    capture_output=True, cwd="/").returncode == 0
        uses_pytest = any((top / f).exists() for f in ("pytest.ini", "conftest.py", "tests/conftest.py"))
        if has_pytest:
            return f"{python} -m pytest -q"
        if not uses_pytest and any(top.glob("test*/test_*.py")):
            return f"{python} -m unittest discover -s {next(top.glob('test*/test_*.py')).parent.name}"
        return None
    try:
        makefile = (top / "Makefile").read_text(encoding="utf-8", errors="replace")
    except OSError:
        makefile = ""
    return "make test" if any(line.startswith("test:") for line in makefile.splitlines()) else None


def link_dependencies(top, worktree):
    """A fresh worktree has no installed packages, so most test commands would fail before testing anything."""
    for name in ("node_modules", ".venv", "venv"):
        source, target = Path(top) / name, Path(worktree) / name
        if source.is_dir() and not target.exists() and not git(top, "ls-files", "--", name).strip():
            target.symlink_to(source, target_is_directory=True)


# --- doctor -------------------------------------------------------------------------------------

def _version(kind):
    try:
        r = subprocess.run([kind, "--version"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        return (r.stdout.strip() or r.stderr.strip()).splitlines()[0][:60]
    except (OSError, subprocess.SubprocessError, IndexError):
        return "installed, but --version gave no answer"


def doctor(cwd, host=None):
    """List of {level: ok|warn|fail, name, text}. Reads only; nothing is created or changed."""
    out = []

    def add(level, name, text):
        out.append({"level": level, "name": name, "text": text})

    ok = sys.version_info >= (3, 11)
    add("ok" if ok else "fail", "python", f"{sys.version.split()[0]}{'' if ok else ', but 3.11 or newer is needed'}")
    have = installed()
    for kind in KINDS:
        if kind in have:
            add("ok", kind, _version(kind))
        else:
            add("warn", kind, "not on PATH; the others do its part")
    if not have:
        add("fail", "agents", "install at least one of Claude Code, pi or Antigravity CLI")
    top = repo_top(cwd)
    if top is None:
        add("fail", "repository", "this folder is not in a git repository; solve works in one (git init, then commit)")
    else:
        try:
            git(top, "rev-parse", "HEAD")
            dirty = bool(git(top, "status", "--porcelain").strip())
            add("ok", "repository", f"{top}{' (uncommitted changes are left out of a solve)' if dirty else ''}")
        except comm.CommError:
            add("fail", "repository", f"{top} has no commit yet; make one first")
        check = find_check(top)
        add("ok" if check else "warn", "tests",
            f"will run: {check}" if check else "no test command found; add one with --check \"your command\"")
    if have:
        try:
            add("ok", "team", describe(choose_team(host=host)))
        except comm.CommError as exc:
            add("fail", "team", str(exc))
    root = board_root(cwd)
    if comm._is_synced(root):
        add("warn", "board", f"{root} is in a synced folder; set AGENT_COMM_ROOT to a local one")
    else:
        add("ok", "board", str(root))
    try:
        key = comm.load_key()
        add("ok", "signing", "on" if key else "off; optional, for boards that others can write to (swarm.py sign)")
    except comm.CommError as exc:
        add("fail", "signing", str(exc))
    return out
