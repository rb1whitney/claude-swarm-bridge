#!/usr/bin/env python3
"""Zero-token shared eval harness & telemetry for agy-, claude-, and pi-swarm-bridge.

Lives in shared `core/` (byte-for-byte identical across all three repos). Runs:
1. Core manifest parity (`core/verify.py`)
2. Proof ledger falsification (clean append + verify -> 1-byte tamper rejected -> empty ledger rejected)
3. Comm board falsification (single-lead O_EXCL conflict + cursor-safe wait/read)
4. Auto-detected harness plugin contract invariants (agy / claude / pi)
5. Skill-routing & out-of-scope abstain check across `skills/*/SKILL.md`

Logs zero-token telemetry (core_hash, plugin_hash, passed/total, latency_ms) to SQLite + JSONL
under `env.state_dir()` (off-repo, never dirties working trees).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import comm  # noqa: E402
import env  # noqa: E402
import proof  # noqa: E402
import verify  # noqa: E402

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.S)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by for from in into is it of on or that the to use when with".split()
)

_TELEMETRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS bridge_eval_telemetry (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc          TEXT NOT NULL,
    harness         TEXT NOT NULL,
    core_hash       TEXT NOT NULL,
    plugin_hash     TEXT NOT NULL,
    latency_ms      TEXT NOT NULL,
    exit_status     INTEGER NOT NULL,
    passed          INTEGER NOT NULL,
    skipped         INTEGER NOT NULL,
    total           INTEGER NOT NULL,
    error_summary   TEXT
);
CREATE INDEX IF NOT EXISTS idx_bridge_eval_ts ON bridge_eval_telemetry(ts_utc DESC);
"""


def detect_harness(repo_root: Path) -> str:
    """Identify which swarm-bridge plugin repo owns `repo_root`."""
    if (repo_root / ".claude-plugin" / "plugin.json").is_file():
        return "claude"
    if (repo_root / "plugin.json").is_file():
        return "agy"
    if (repo_root / "package.json").is_file():
        return "pi"
    return "unknown"


def _hash_paths(root: Path, paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode("utf-8"))
            h.update(b"\x00")
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def compute_fingerprints(repo_root: Path) -> dict[str, str]:
    """Deterministic 16-hex SHA-256 fingerprints for core/ and harness plugin files."""
    core_dir = repo_root / "core"
    core_files = [
        p for p in sorted(core_dir.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
    ] if core_dir.is_dir() else []
    plugin_files: list[Path] = []
    for rel in ("plugin.json", ".claude-plugin/plugin.json", "package.json", "hooks/inbox.py", "hooks/register.tsx"):
        p = repo_root / rel
        if p.is_file():
            plugin_files.append(p)
    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        plugin_files.extend(sorted(skills_dir.rglob("SKILL.md")))
    return {
        "harness": detect_harness(repo_root),
        "core_hash": _hash_paths(repo_root, core_files),
        "plugin_hash": _hash_paths(repo_root, plugin_files),
    }


def parse_frontmatter(text: str) -> dict[str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("-"):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def _case_core_manifest(repo_root: Path) -> tuple[str, str]:
    diff = verify.check(repo_root / "core")
    return ("PASS" if not diff else "FAIL"), (f"diff={', '.join(diff)}" if diff else "manifest matches")


def _case_proof_falsification() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="bridge_eval_proof_") as tmp:
        root = Path(tmp)
        ledger = root / "eval.proof.jsonl"
        # 1. Empty ledger must fail verify when allow_empty=False
        empty = root / "empty.proof.jsonl"
        empty.write_text("", encoding="utf-8")
        ok_empty, _, _ = proof.verify(empty, allow_empty=False, topic="eval-t")
        if ok_empty:
            return "FAIL", "empty ledger unexpectedly verified ok"
        # 2. Clean append must verify ok with non-empty root
        proof.append(
            ledger,
            {"phase": "check", "actor": "eval", "repo": "bridge", "cmd": "true", "exit": 0},
            topic="eval-t",
        )
        ok_clean, clean_root, clean_errs = proof.verify(ledger, allow_empty=False, topic="eval-t")
        if not ok_clean or not clean_root:
            return "FAIL", f"clean ledger failed verify: {clean_errs}"
        # 3. 1-byte tamper must fail verify with root=None
        raw = ledger.read_text(encoding="utf-8")
        mutated = raw.replace('"true"', '"fals"')
        if mutated == raw:
            return "FAIL", "tamper mutation did not change bytes"
        ledger.write_text(mutated, encoding="utf-8")
        ok_bad, bad_root, bad_errs = proof.verify(ledger, allow_empty=False, topic="eval-t")
        if ok_bad or bad_root is not None or not bad_errs:
            return "FAIL", "tampered ledger unexpectedly verified ok"
        return "PASS", "empty=rejected clean=ok tamper=rejected"


def _case_comm_falsification() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="bridge_eval_comm_") as tmp:
        board = Path(tmp) / "board"
        tdir = comm._topic_dir(board, "t1")
        comm._init_topic(tdir)
        # 1. Single-lead O_EXCL: first claim succeeds (rc=0), second claim must return non-zero
        rc1, _ = comm.lead(tdir, "claim", "lead-a")
        rc2, _ = comm.lead(tdir, "claim", "lead-b")
        if rc1 != 0 or rc2 == 0:
            return "FAIL", f"lead O_EXCL failed: first_rc={rc1} second_rc={rc2}"
        # 2. Post + read + skip_ids cursor suppression
        msg_id = comm.post(board, "t1", "lead-a", ["worker-1"], "handoff", "hello eval")
        first = [m for m in comm.messages(tdir) if comm.addressed(m, "worker-1")]
        second = [m for m in comm.messages(tdir, skip_ids={msg_id}) if comm.addressed(m, "worker-1")]
        if len(first) != 1 or first[0]["id"] != msg_id or len(second) != 0:
            return "FAIL", f"message/skip mismatch first={len(first)} second={len(second)}"
        return "PASS", "lead_conflict=caught cursor_once=ok"


def _case_harness_contract(repo_root: Path) -> tuple[str, str]:
    harness = detect_harness(repo_root)
    if harness == "agy":
        if (repo_root / "AGENTS.md").exists():
            return "FAIL", "root AGENTS.md forbidden in agy-swarm-bridge (fails agy plugin validate --strict)"
        pj = json.loads((repo_root / "plugin.json").read_text(encoding="utf-8"))
        if not pj.get("name"):
            return "FAIL", "plugin.json missing name"
        for sk in ("swarm", "team"):
            fm = parse_frontmatter((repo_root / "skills" / sk / "SKILL.md").read_text(encoding="utf-8"))
            if fm.get("disable-model-invocation", "").lower() != "true":
                return "FAIL", f"skills/{sk}/SKILL.md missing disable-model-invocation: true"
        if not (repo_root / "skills" / "agent-board" / "SKILL.md").is_file():
            return "FAIL", "missing skills/agent-board/SKILL.md"
        return "PASS", f"agy plugin.json={pj['name']} no-root-AGENTS.md disable-model-invocation=ok"

    if harness == "claude":
        if (repo_root / "CLAUDE.md").exists():
            return "FAIL", "root CLAUDE.md forbidden in claude-swarm-bridge (fails claude plugin validate --strict)"
        pj = json.loads((repo_root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        if not pj.get("name"):
            return "FAIL", ".claude-plugin/plugin.json missing name"
        if not (repo_root / "skills" / "agent-board" / "SKILL.md").is_file():
            return "FAIL", "missing skills/agent-board/SKILL.md"
        return "PASS", f"claude plugin.json={pj['name']} no-root-CLAUDE.md"

    if harness == "pi":
        pkg = json.loads((repo_root / "package.json").read_text(encoding="utf-8"))
        files = {str(f).removeprefix("./") for f in (pkg.get("files") or [])}
        pi_cfg = pkg.get("pi") or {}
        if not pi_cfg.get("extensions") or not pi_cfg.get("skills"):
            return "FAIL", "package.json missing pi.extensions or pi.skills"
        missing_files = [req for req in ("skills", "extensions") if req not in files]
        if missing_files:
            return "FAIL", f"package.json files[] missing {', '.join(missing_files)}"
        bench_py = repo_root / "bench" / "run.py"
        if not bench_py.is_file():
            return "FAIL", "missing bench/run.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(bench_py), "--check"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            return "FAIL", f"bench/run.py --check exit={proc.returncode}"
        return "PASS", f"pi package={pkg.get('name')} files+bench=ok"

    return "FAIL", "unrecognized swarm-bridge harness layout"


def _case_skill_routing_and_abstain(repo_root: Path) -> tuple[str, str]:
    skills_dir = repo_root / "skills"
    skill_mds = sorted(skills_dir.rglob("SKILL.md")) if skills_dir.is_dir() else []
    if not skill_mds:
        return "FAIL", "no skills/*/SKILL.md found"

    entries: list[tuple[str, set[str]]] = []
    for md in skill_mds:
        fm = parse_frontmatter(md.read_text(encoding="utf-8"))
        name = fm.get("name") or md.parent.name
        desc = fm.get("description", "")
        if not desc:
            return "FAIL", f"{md.relative_to(repo_root)} missing frontmatter description"
        toks = {t for t in _TOKEN_RE.findall(f"{name} {desc}".lower()) if t not in _STOPWORDS and len(t) > 1}
        entries.append((name, toks))

    def _score(prompt: str, toks: set[str]) -> float:
        q = {t for t in _TOKEN_RE.findall(prompt.lower()) if t not in _STOPWORDS and len(t) > 1}
        return (len(q & toks) / len(q)) if q else 0.0

    # Positive check: board/proof prompt must route to agent-board
    pos_scores = sorted(
        ((n, _score("shared board lead join proof ledger verify", t)) for n, t in entries),
        key=lambda x: (-x[1], x[0]),
    )
    if pos_scores[0][0] != "agent-board" or pos_scores[0][1] < 0.35:
        return "FAIL", f"positive prompt misrouted: top={pos_scores[0]}"

    # Negative check: out-of-scope cooking prompt must abstain (< 0.35 across all skills)
    neg_scores = sorted(
        ((n, _score("bake sourdough bread temperature oven", t)) for n, t in entries),
        key=lambda x: (-x[1], x[0]),
    )
    if neg_scores[0][1] >= 0.35:
        return "FAIL", f"out-of-scope prompt false-routed to {neg_scores[0]}"

    pos_name, pos_val = pos_scores[0]
    neg_val = neg_scores[0][1]
    return "PASS", f"skills={len(entries)} pos_top={pos_name}({pos_val:.2f}) neg_max={neg_val:.2f}"


def record_telemetry(
    db_path: Path,
    *,
    fps: dict[str, str],
    latency_ms: float,
    exit_status: int,
    passed: int,
    skipped: int,
    total: int,
    error_summary: str | None,
    jsonl_path: Path | None = None,
) -> dict[str, Any]:
    ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lat = f"{Decimal(str(latency_ms)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(_TELEMETRY_SCHEMA)
        cur = conn.execute(
            """
            INSERT INTO bridge_eval_telemetry
                (ts_utc, harness, core_hash, plugin_hash, latency_ms,
                 exit_status, passed, skipped, total, error_summary)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                fps["harness"],
                fps["core_hash"],
                fps["plugin_hash"],
                lat,
                int(exit_status),
                passed,
                skipped,
                total,
                error_summary,
            ),
        )
        eid = cur.lastrowid
        conn.commit()
    rec = {
        "event_id": eid,
        "ts_utc": ts,
        **fps,
        "latency_ms": lat,
        "exit_status": int(exit_status),
        "passed": passed,
        "skipped": skipped,
        "total": total,
        "error_summary": error_summary,
    }
    if jsonl_path is not None:
        jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def run_evals(
    repo_root: Path | str | None = None,
    *,
    record_tel: bool = True,
    db_path: Path | None = None,
    jsonl_path: Path | None = None,
) -> dict[str, Any]:
    root = Path(repo_root).resolve() if repo_root else HERE.parent
    fps = compute_fingerprints(root)
    cases = [
        ("core-manifest-parity", lambda: _case_core_manifest(root)),
        ("proof-ledger-falsification", _case_proof_falsification),
        ("comm-board-falsification", _case_comm_falsification),
        ("harness-plugin-contract", lambda: _case_harness_contract(root)),
        ("skill-routing-and-abstain", lambda: _case_skill_routing_and_abstain(root)),
    ]
    results: list[dict[str, Any]] = []
    t0_all = time.perf_counter()
    passed = 0
    skipped = 0
    for cid, fn in cases:
        t0 = time.perf_counter()
        try:
            status, detail = fn()
        except Exception as exc:
            status, detail = "FAIL", f"exception: {type(exc).__name__}: {exc}"
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if status == "PASS":
            passed += 1
        elif status == "SKIP":
            skipped += 1
        results.append({"id": cid, "status": status, "latency_ms": ms, "detail": detail})

    total_ms = round((time.perf_counter() - t0_all) * 1000.0, 2)
    total = len(results)
    failed_ids = [r["id"] for r in results if r["status"] == "FAIL"]
    ok = (total - skipped) > 0 and not failed_ids

    tel_rec = None
    tel_err = None
    if record_tel:
        try:
            st_dir = env.state_dir() if (db_path is None or jsonl_path is None) else None
            resolved_db = db_path if db_path is not None else (st_dir / "eval-telemetry.db")  # type: ignore[operator]
            resolved_jsonl = jsonl_path if jsonl_path is not None else (st_dir / "eval-telemetry.jsonl")  # type: ignore[operator]
            tel_rec = record_telemetry(
                resolved_db,
                fps=fps,
                latency_ms=total_ms,
                exit_status=0 if ok else 1,
                passed=passed,
                skipped=skipped,
                total=total,
                error_summary=(f"failed: {', '.join(failed_ids)}" if failed_ids else None),
                jsonl_path=resolved_jsonl,
            )
        except Exception as exc:
            tel_err = f"telemetry_write_failed: {type(exc).__name__}: {exc}"

    return {
        "ok": ok,
        **fps,
        "passed": passed,
        "skipped": skipped,
        "total": total,
        "total_latency_ms": total_ms,
        "failed_ids": failed_ids,
        "results": results,
        "telemetry": tel_rec,
        "telemetry_error": tel_err,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Run zero-token shared swarm-bridge evals + telemetry for this checkout (trusted checkouts only)."
    )
    ap.add_argument(
        "--no-telemetry",
        action="store_true",
        help="Skip writing SQLite and JSONL telemetry under state_dir()",
    )
    ap.add_argument("--json", action="store_true", help="Emit full machine-readable JSON report")
    args = ap.parse_args(argv)

    res = run_evals(HERE.parent, record_tel=not args.no_telemetry)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        status = "PASS" if res["ok"] else "FAIL"
        print(
            f"Swarm Bridge Evals [{res['harness']}]: {status} "
            f"({res['passed']}/{res['total']} in {res['total_latency_ms']} ms, "
            f"core={res['core_hash']} plugin={res['plugin_hash']})"
        )
        for r in res["results"]:
            print(f"  [{r['status']:4s}] {r['id']} ({r['latency_ms']} ms): {r['detail']}")
        if res.get("telemetry_error"):
            print(f"warning: {res['telemetry_error']}", file=sys.stderr)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
