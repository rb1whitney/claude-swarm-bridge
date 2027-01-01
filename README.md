# Swarm Bridge for Claude Code

**Give one problem to Claude, pi, Antigravity and Codex together.** They agree on a plan, you approve it, one builds it in a
separate worktree, another reviews it, and you apply the tested diff. All of it happens inline in your chat: no side
panes, no fullscreen screens, no other windows.

[![ci](https://github.com/rb1whitney/claude-swarm-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/rb1whitney/claude-swarm-bridge/actions/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

## Why

One model has blind spots. Three that look at the same code from different vendors catch more, and a plan you approve
before any code is written costs less than a diff you throw away. Your files stay as they are until you say otherwise.

## Install

```text
/plugin install swarm-bridge --marketplace rb1whitney/claude-swarm-bridge
```

You need Claude Code 2.1.353 or newer, Python 3.11 or newer, git, and at least one more agent:
[pi](https://github.com/earendil-works/pi), [Antigravity](https://antigravity.google) (`agy`) or
[Codex](https://developers.openai.com/codex/cli) (`codex`). With Claude alone it still works; Claude then plays every role.

It is tested on Linux with every change. macOS likely works too: it ran on a MacBook, and the tests run there weekly.

## First run in 60 seconds

```text
/swarm demo
```

This makes a throwaway project with one bug and asks which of your agents should fix it. Type `/swarm answer 1` to use
only Claude, or pick another team. The agents use your own accounts. `/swarm status` shows who is working. After about
a minute a toast says the plan is ready; read it with `/swarm-board`, then `/swarm approve`. A minute later
`/swarm diff` shows the result. Nothing in your own repository is involved.

Then, on your own code:

```text
/swarm the 10% discount comes out wrong in checkout
```

The first solve shows your agents and asks who should work on it. Type a number, or `none` for no swarm.

To choose for every solve, type `/swarm-team`. It shows your team, the presets and the installed models. Pick a preset or
describe a team in plain English, and Claude saves it. `/swarm-team claude:opus,pi,agy` sets the lead, the builder and
the reviewer directly.

Next, fix a real bug: **[the usage guide](docs/usage.md)** walks through eight workflows on a small practice project, from a
bug fix to several runs at once.

## What you see

| Where | What |
| --- | --- |
| Your scrollback | What each command prints: status, the board, the diff. |
| A toast | When it is your turn. It costs no model turn. |

## Commands

These are enough for most work:

| Command | What it does |
| --- | --- |
| `/swarm <problem>` | Agents discuss it and bring you a plan |
| `/swarm approve` | Build the plan |
| `/swarm change <what>` | Change the plan or the result |
| `/swarm diff` | Look at the result |
| `/swarm apply` | Put the result in your files, uncommitted |
| `/swarm discard` | Drop the run; type it twice |
| `/swarm status` | Every solve in this repository |
| `/swarm-board` | Read what the agents said to each other |
| `/swarm-team` | See and choose who works |
| `/swarm-bridge:agent-board` (skill, also used by Claude) | Open-board cross-harness coordination (`lead`/`join`/`peer` via `core/comm.py`), rich board reports, and hash-chained proof ledger (`core/proof.py`) |

[docs/commands.md](docs/commands.md) has all of them, with the options.

Only you can start agents, approve a plan or change files. The model cannot do it for you.

## How it works

The lead proposes a fix, the others agree or object, the lead writes the plan, and you approve or change it. The builder
then works in a git worktree at your last commit, the project's tests run, and the reviewer checks the diff. Failing
tests or review findings go back to the builder up to twice. [docs/how-it-works.md](docs/how-it-works.md) has the details
and a diagram.

The agents talk on a board: one Markdown file per message in `.agent/comm/` of your repository. Any agent that can read
files can take part, and you can read every word. The same board works from
[Antigravity](https://github.com/rb1whitney/agy-swarm-bridge) and [pi](https://github.com/rb1whitney/pi-swarm-bridge).

## Configuration

| Setting | Default | What it does |
| --- | --- | --- |
| Team (plugin option) | Picked from what is installed | Lead, builder and reviewer, as `agent[:model]` |
| Most workers at once (plugin option) | 3 | Limit for `/swarm worker` |
| `SWARM_TEAM` | | Same as Team, for one shell |
| `SWARM_TURN_SECONDS` | 900 | Longest time one agent turn may take |
| `SWARM_CHECK_SECONDS` | 1800 | Longest time the test command may take |
| `AGENT_COMM_ROOT` | `.agent/comm` of the repository | Where the board lives |
| `AGENT_COMM_STATE` | `~/.cache/agent-comm/state` | Run state and patches |

Claude gets the `sonnet` model unless you name one. The other agents use their own defaults. Choose cheaper models for
long sessions, for example `claude:haiku,pi,agy:gemini-helium-medium`.

## Troubleshooting

`/swarm-team doctor` checks everything and says what to fix. `/swarm-team doctor --live` also gives each agent of
your team one tiny turn, to see that it is logged in and that the builder may edit files.
More in [docs/troubleshooting.md](docs/troubleshooting.md).

## Update

```sh
claude plugin marketplace update claude-swarm-bridge
claude plugin update swarm-bridge@claude-swarm-bridge
```

Then restart Claude Code.

## Uninstall

```text
/plugin uninstall swarm-bridge
```

Boards stay in `.agent/comm/` of each repository, and run state in `~/.cache/agent-comm/`. Delete them if you like.

## Security

Agents run as you, with your logins, in a worktree next to your repository. Your checkout changes only when you apply.
[SECURITY.md](SECURITY.md) says what is and is not protected, including how pi providers that bring their own tools are
handled.

## Development

```sh
python3 -B -m unittest discover -s core/tests
python3 -B -m unittest discover -s tests
claude plugin validate .
claude plugin test .
claude --plugin-dir .
```

`core/` is the same in all three plugins and works on its own: `python3 core/swarm.py --help`. See
[CONTRIBUTING.md](CONTRIBUTING.md), and [AGENTS.md](AGENTS.md) for coding agents.

## Proof ledger

Every run records what was observed, such as each test run and its exit code, in a file that shows later edits.
[docs/proof-ledger.md](docs/proof-ledger.md) says how to read it and what it does not prove.

## Credit

The idea comes from the swarm in Google Antigravity. Geneviève Huskens, Staff DevRel Engineer at Google DeepMind, talks
about it in [How Google DeepMind Engineers Work With Coding Agents](https://www.youtube.com/watch?v=GAsBsy2cXGk) on Beyond
Coding. This project is independent: it is not made or endorsed by Google, Anthropic or the pi project.

## License

[Apache-2.0](LICENSE)
