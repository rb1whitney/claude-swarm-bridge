# AGENTS.md — claude-swarm-bridge

Guidance for coding agents working in `claude-swarm-bridge`.

## 1. Shared Core vs Plugin Boundary

`core/` is **100% unified** across `claude-swarm-bridge`, `agy-swarm-bridge`, and `pi-swarm-bridge`, enforced byte-for-byte by `core/verify.py`, `core/manifest.json`, and `.github/workflows/core-sync.yml`.

- When changing `core/`, run `python3 -B core/verify.py --write` here, then sync sibling repos with `python3 -B core/verify.py --from <path-to-this-repo>`.
- Keep plugin-specific behavior out of `core/`. `core/` uses Python 3.11+ stdlib only.
- Every `cmd_*` function and every function >= 15 lines in `core/` must have a docstring (`core/tests/test_documented.py`).

## 2. Three-Plugin Architecture Matrix

| Dimension | `claude-swarm-bridge` (this repo) | `agy-swarm-bridge` | `pi-swarm-bridge` |
| --- | --- | --- | --- |
| Runtime | TypeScript/TSX hooks module (`hooks/register.tsx`, `actions.ts`, `core.ts`, `state.ts`, `workers.ts`) | Python hooks + Markdown skills (no Node/TS) | TypeScript pi extension (`extensions/index.ts`, `core.ts`, `print.ts`) |
| Manifest | `.claude-plugin/plugin.json` + `hooks/hooks.json` | `plugin.json` (`antigravity.google/schemas/v1/plugin.json`) | `package.json` (`pi.extensions` + `pi.skills`, `"files"` array) |
| User Commands | `/swarm`, `/swarm-board`, `/swarm-team`, `/swarm-bridge:agent-board` | `/swarm-bridge:swarm`, `/swarm-bridge:board`, `/swarm-bridge:team`, `/swarm-bridge:agent-board` | `/swarm`, `/swarm-board`, `/swarm-team` |
| Installed Skills | `skills/agent-board` | `skills/swarm`, `skills/board`, `skills/team`, `skills/agent-board` | `skills/agent-board` |
| Model Surface | `agent-board` skill + the read-only command forms and `/swarm-team save`; the rest is refused by origin | `board` (read-only) + `agent-board` skill; `swarm`/`team` user-only | `swarm_read`, `swarm_post`, `swarm_wait` tools + `agent-board` skill |
| Wake / Inbox | `$.clock.every` poll (after first command) + toast; wakes sessions for `crew` workers only; other topics: background `comm.py wait` or `Monitor` | `hooks/inbox.py` + background `comm.py wait` + `bridge-native` | `setInterval` poll + status line + `swarm_wait` |
| Validation | `claude plugin validate .`, `claude plugin test .`, `unittest` (`tests/` + `core/tests/`) | `unittest` (`tests/` + `core/tests/`), `agy plugin validate --strict .` | `npm run typecheck`, `npm run test:extension`, `npm pack --dry-run`, `bench/run.py --check` |

## 3. `claude-swarm-bridge` Specific Invariants

- **User-vs-model boundary:** Every `command.run` handler in `hooks/register.tsx` checks `e.origin.kind` (`composer` or `bridge` is the user) before it does anything else. Allowlist what the model may do (`isBoardRead`, `isOpenTeam`, the read-only `/swarm` words); never list what it may not. A new subcommand is user-only until a test in `tests/swarm.test.tsx` says otherwise.
- **Display-only output:** Commands return `isTextDisplayOnly: true`. Only a bare `/swarm-team` and `/swarm-team compose` hand text to the model.
- **Inline only:** No panes, overlays or fullscreen views. Output goes to the scrollback and a finished run shows a toast. Strip control and bidi characters (`clean` in `hooks/core.ts`) before showing agent text.
- **Quiet until used:** No process and no timer starts before the first command (`activate`); a module reload keeps what was switched on. A nested `claude` turn started by `core/agents.py` therefore stays idle; the module does not read `SWARM_TURN`, so keep it that way or add the guard.
- **No shell, text over stdin:** `hooks/core.ts` runs `python3` with an argument list. Problem, change, say, answer and worker brief text goes over stdin. `/swarm-board say` and `/swarm-team learn` text travels as one argument, never through a shell.
- **Workers:** `/swarm worker` is capped by `maxWorkers`, posts the brief on topic `crew` first, and is told to stop rather than killed. Wake-up prompts carry message ids, never message bodies.
- **State:** What must survive a module reload lives in `hooks/state.ts`. Change the `shape` tag when a stored value changes shape.
- **Agent guide filename:** Keep this guide in `AGENTS.md`. `claude plugin validate` warns about a root `CLAUDE.md`, and `--strict` fails on it.
- **Skill references:** `../../core/*.py` paths in `skills/*/SKILL.md` must resolve (`tests/test_package.py`). `claude plugin test` cannot read files, so checks on shipped text belong in that Python test.
- **No approval-bypass flags:** Never add approval-skipping or hook-bypassing flags in code, skills, or docs.

## 4. Verification Commands

Run before committing or opening a PR:

```sh
python3 -B core/verify.py
python3 -B -m unittest discover -s core/tests -v
python3 -B -m unittest discover -s tests -v
claude plugin validate .
claude plugin test .
ruff check .
markdownlint-cli2 "**/*.md"
```
