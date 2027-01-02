# AGENTS.md — claude-swarm-bridge

Claude Code plugin `swarm-bridge`: one problem goes to several agents, the user approves the plan and applies the diff.

**IMPORTANT: Prefer retrieval-led reasoning over pre-training-led reasoning** for the plugin API, the board protocol and
`core/`. Find the file in an index below and read it before you answer or edit. Code and `--help` win over this guide.

## Skills Index

```text
[Skills Index]|root: .
|skills/agent-board:{SKILL.md}
|agent-board = /swarm-bridge:agent-board, user or model: open board (lead, join, peer), receive loop, sig_status, proof ledger
|../../core/*.py paths in a SKILL.md start at the skill's folder and must stay inside this repo
```

## Repo Index

```text
[Repo Index]|root: .|every file in a listed folder is named here; tests/test_package.py checks it
|.claude-plugin:{plugin.json,marketplace.json}
|hooks:{hooks.json,register.tsx,actions.ts,core.ts,state.ts,workers.ts}
|types:{index.d.ts}
|core:{PROTOCOL.md,README.md,agents.py,comm.py,env.py,evals.py,flow.py,manifest.json,message.schema.json,proof.py,record.py,render.py,report.py,retro.py,swarm.py,verify.py}
|tests:{swarm.test.tsx,test_package.py}
|docs:{commands.md,how-it-works.md,proof-ledger.md,troubleshooting.md,usage.md}
|.github/workflows:{ci.yml,core-sync.yml,macos.yml}
```

| Question | Read |
| --- | --- |
| Who may run a command, what it prints | `hooks/register.tsx` (`isBoardRead`, `isOpenTeam`, `command.run` handlers) |
| How a command reaches Python, text cleaning | `hooks/core.ts` (`python`, `clean`), `hooks/actions.ts` (`ARGS`, `perform`) |
| Workers and wake-ups; what survives a reload | `hooks/workers.ts`; `hooks/state.ts` |
| Claude Code plugin API | `.claude-plugin/types/` (local, ignored by git), then the use in `hooks/` and `tests/swarm.test.tsx` |
| Board format, signatures, trust | `core/PROTOCOL.md`, `core/comm.py` (`trusted`, `sig_status`, `wait`) |
| Solve workflow, agent turns, worktrees | `core/README.md` (tour), then `core/flow.py`, `core/agents.py`, `core/swarm.py` |
| Proof ledger and what it does not prove | `docs/proof-ledger.md`, `core/proof.py` |
| User-facing behavior | `docs/commands.md`, `docs/usage.md`, `docs/how-it-works.md` |

## Invariants

- **User or model:** every `command.run` handler checks `e.origin.kind` first (`composer` and `bridge` are the user).
  Allowlist what the model may do, never list what it may not. A new subcommand is user-only until a test in
  `tests/swarm.test.tsx` says otherwise.
- **Display only:** commands return `isTextDisplayOnly: true`. Only a bare `/swarm-team` and `/swarm-team compose` hand
  text to the model.
- **Inline only:** no panes, overlays or fullscreen views. Pass agent text through `clean` before showing it.
- **Quiet until used:** no process and no timer before the first command (`activate`). The module does not read
  `SWARM_TURN`: a nested `claude` turn stays idle because of this rule. Keep it, or add the guard.
- **No shell:** `python3` runs with an argument list. Problem, change, say, answer and brief text goes over stdin.
  `/swarm-board say` and `/swarm-team learn` text travels as one argument.
- **Workers:** capped by `maxWorkers`, briefed on topic `crew` first, told to stop and never killed. Wake-ups carry message
  ids, never bodies.
- **State:** what must survive a reload lives in `hooks/state.ts`. Change the `shape` tag when a value changes shape.
- **Approvals:** no flag that skips an approval or a hook in code, skills, docs or CI, and no symlinks.
  `tests/test_package.py` scans every file git tracks or would track.
- **This file is `AGENTS.md`:** `claude plugin validate --strict .` fails on a root `CLAUDE.md`.

## Shared Core

`core/` is the same, byte for byte, in all three plugins (`core/manifest.json`, `.github/workflows/core-sync.yml`).
Python 3.11+ standard library only, nothing plugin-specific, and a docstring on every `cmd_*` and every function of 15
lines or more. After a change run `python3 -B core/verify.py --write` here, then
`python3 -B core/verify.py --from <this repo>` in each of the others.

| | `claude-swarm-bridge` | `agy-swarm-bridge` | `pi-swarm-bridge` |
| --- | --- | --- | --- |
| Runtime | TypeScript hooks module, `hooks/register.tsx` | Python hook and Markdown skills | TypeScript extension, `extensions/index.ts` |
| Manifest | `.claude-plugin/plugin.json`, `hooks/hooks.json` | `plugin.json` | `package.json` (`pi.extensions`, `pi.skills`, `files`) |
| User commands | `/swarm`, `/swarm-board`, `/swarm-team` | `/swarm-bridge:swarm`, `:board`, `:team` | `/swarm`, `/swarm-board`, `/swarm-team` |
| Model surface | `agent-board`, read-only command forms, `/swarm-team save` | `agent-board`, `board` | `agent-board`, `swarm_read`, `swarm_post`, `swarm_wait` |
| Wake-up | poll for topic `crew`; else `comm.py wait` or `Monitor` | `hooks/inbox.py`, `comm.py wait` | status poll, `swarm_wait` |
| Agent guide | `AGENTS.md` | `docs/agents.md` (strict validation refuses a root one) | `AGENTS.md` |

## Verify

Run all of it before a commit or a pull request. The core tests take about two minutes; the others take seconds.

```sh
python3 -B core/verify.py
python3 -B -m unittest discover -s core/tests
python3 -B -m unittest discover -s tests
claude plugin validate --strict .
claude plugin test .
ruff check .
git ls-files -z '*.md' | xargs -0 markdownlint-cli2
```
