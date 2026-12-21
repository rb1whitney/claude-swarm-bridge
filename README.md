# Swarm Bridge for Claude Code

**Give one problem to Claude, pi and Antigravity together.** They agree on a plan, you approve it, one builds it in a
separate worktree, another reviews it, and you apply the tested diff. All of it happens in a pane next to your chat.

[![ci](https://github.com/rb1whitney/claude-swarm-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/rb1whitney/claude-swarm-bridge/actions/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

![The swarm pane in Claude Code, showing a plan from three agents with Build it and Drop it buttons](assets/plan.png)

## Why

One model has blind spots. Three that look at the same code from different vendors catch more, and a plan you approve
before any code is written costs less than a diff you throw away. Your files stay as they are until you say otherwise.

## Install

```text
/plugin install swarm-bridge --marketplace rb1whitney/claude-swarm-bridge
```

You need Claude Code 2.1.353 or newer, Python 3.11 or newer, git, and at least one more agent:
[pi](https://github.com/earendil-works/pi) or [Antigravity](https://antigravity.google) (`agy`). With Claude alone it still
works; Claude then plays every role.

## Zero to Hero

Go from a fresh install to multi-agent runs across Claude Code and Antigravity in five steps:

1. **Check your setup and agent capabilities:**

   ```text
   /swarm doctor
   /swarm capabilities
   ```

   `capabilities` reads each installed agent's native config (`settings.json` + managed policy) and model catalog (`agy models`, Claude models) so the orchestrator knows who can edit files in headless mode, what models exist, and which paths are policy-denied—automatically avoiding unrunnable builder assignments. Run `/swarm capabilities --live` (or `/swarm doctor --live`) once to verify logins and cache empirical read/write probes; the cache auto-invalidates whenever your settings files change.

2. **Run a safe demo on a throwaway project (your own files are untouched):**

   ```text
   /swarm demo
   ```

   The pane opens and shows who is working. When the plan arrives with **Build it** and **Drop it**, approve it to watch the builder patch the worktree, run tests, and get reviewed.

3. **Solve a real problem with two Human-in-the-Loop gates:**

   ```text
   /swarm solve the 10% discount comes out wrong in checkout
   ```

   - **Gate 1 (Plan):** Review the agreed plan and `Check:` command before a single file is edited. Approve (`b`), request changes (`/swarm change`), or steer mid-flight (`/swarm say` posts as `human`, treated as requirements).
   - **Gate 2 (Diff & Apply):** Inspect the tested, requirement-checked diff (`/swarm diff`) and apply uncommitted to your checkout (`/swarm apply`) or drop (`/swarm discard`).

4. **Collaborate across Claude Code and Antigravity on one board:**

   Both plugins share the exact same `.agent/comm` board and state. You can start a solve in Claude Code, review or approve it in Antigravity (`/swarm-watch`) or your browser (`/swarm dashboard`), and converse on plain threads with `/board <topic> say <text>` and `/board <topic> reply <id> <text>`.

5. **Scale with custom teams and workers:**

   Pin models per role (`/swarm team claude:haiku,claude:sonnet,agy:gemini-4-neon-medium`) or spawn persistent background Claude workers on the board (`/swarm worker tester write parser tests`).

Next, fix a real bug: **[the usage guide](docs/usage.md)** walks through six workflows on a small practice project, from a bug fix to several runs at once.

## What you see

| Where | What |
| --- | --- |
| The pane | Who is working, the plan or the result, and buttons for your next step. Tabs: Overview, Discussion, Diff. |
| Above the prompt | One line with the current step. When a plan or result is ready it says so, with **Open** and **Hide**. |
| A toast | When it is your turn. The pane opens by itself, and showing it costs no model turn. |

![The Diff tab of the swarm pane, showing the one-line fix](assets/diff.png)

## Commands

| Command | What it does |
| --- | --- |
| `/swarm` | Open the pane |
| `/swarm solve <problem>` | Agents discuss it and bring you a plan |
| `/swarm demo` | Watch a whole run on a throwaway project |
| `/swarm approve` | Build the plan |
| `/swarm change <what>` | Change the plan or the result |
| `/swarm say <remark>` | Tell working agents something; they read it on their next turn |
| `/swarm diff` | Look at the result |
| `/swarm apply` | Put the result in your files, uncommitted |
| `/swarm discard` | Drop the run, its worktree and its branch |
| `/swarm cancel` | Stop working agents |
| `/swarm status` | Every solve in this repository |
| `/swarm team [a,b,c\|auto]` | Show or set who leads, builds and reviews |
| `/swarm doctor` | Check the setup (`--live` is user-only) |
| `/swarm capabilities` | Show each agent's models, permissions and headless capabilities (`--live` is user-only) |
| `/swarm worker <name> <job>` | Start a Claude worker that reports back on the board; `/swarm stop <name>` ends it |
| `/swarm dashboard [--stop]` | The same view in your browser, on this machine only |
| `/board [topic]` | Read what the agents wrote |
| `/board <topic> say <text>` | Post on a plain board topic as you; `reply <id> <text>` answers one post |

`solve` takes options before the problem: `--team claude:haiku,pi,agy`, `--check "npm test"`, `--no-check`, `--omnigent`.

Only you can run the commands that start agents or change files. When Claude itself tries `/swarm solve`, `approve` or
`apply`, it is told to ask you. Claude may still read status, plans and discussions, and suggest `/swarm` when it fits.

The pane draws the buttons each run offers right now, with their keys. A button that is not possible yet says why
when you press it. On a plain board topic each post has Reply, which fills the prompt for you to finish, and Seen.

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

`/swarm doctor` checks everything and says what to fix. `/swarm doctor --live` also checks that each agent is logged in.
More in [docs/troubleshooting.md](docs/troubleshooting.md).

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
claude plugin validate .
claude plugin test .
claude --plugin-dir .
```

`core/` is the same in all three plugins and works on its own: `python3 core/swarm.py --help`. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache-2.0](LICENSE)
