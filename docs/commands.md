# Commands

| Command | What it does |
| --- | --- |
| `/swarm` or `/swarm help` | List the commands |
| `/swarm <problem>` or `/swarm solve <problem>` | Agents discuss it and bring you a plan |
| `/swarm --in <folder> [problem]` | Work in another project from here on; also starts a request that was kept |
| `/swarm --repo <folder> --repo <folder> <problem>` | One solve across several repositories; name each one |
| `/swarm demo` | Watch a whole run on a throwaway project |
| `/swarm approve` | Build the plan |
| `/swarm change <what>` | Change the plan or the result |
| `/swarm say <remark>` | Tell working agents something; they read it on their next turn |
| `/swarm diff` | Look at the result |
| `/swarm apply` | Put the result in your files, uncommitted |
| `/swarm discard` | Drop the run, its worktree and its branch; type it twice |
| `/swarm cancel` | Stop working agents |
| `/swarm status` | Every solve in this repository |
| `/swarm answer <text>` | Say who should work on it, or answer what the agents asked |
| `/swarm worker <name> <job>` | Start a Claude worker that reports back on the board; `/swarm stop <name>` ends it after its current step, and its last report still arrives for 10 minutes |
| `/swarm-board [#\|topic]` | List the board, or read one topic |
| `/swarm-board diff`, `/swarm-board say <message>` | See a diff; post as you |
| `/swarm-board <topic> report` | One page about a run: disputes, evidence and gaps |
| `/swarm-team` or `/swarm-team compose` | Current team, presets and models; describe a team and Claude saves it |
| `/swarm-team use\|set\|save\|delete\|auto\|list` | Manage saved teams |
| `/swarm-team capabilities [agent]` | List the models each installed agent offers |
| `/swarm-team retro` | What the team has learned, and the lessons it suggests |
| `/swarm-team learn <topic> [your words]`, `/swarm-team dismiss <topic>` | Keep, edit or turn down a suggested lesson; every agent follows a kept one from then on |
| `/swarm-team stats [--here]` | How each agent has done so far: turns, time, failures, reviews |
| `/swarm-team doctor` | Check the setup |

With more than one unfinished solve, name the one you mean: `/swarm approve <name>`. Nothing is picked for you.

`solve` takes options, before the problem:

| Option | What it does |
| --- | --- |
| `--team claude:haiku,pi,agy` | Who leads, builds and reviews, for this run only |
| `--check "npm test"` | The test command, when the one it finds is not the right one |
| `--no-check` | Run no tests, for a question rather than a change |
| `--topic <name>` | Name the run yourself |
| `--sign-proof` | Sign the proof ledger with your board key |
| `--omnigent` | Experimental: keep agent sessions on a local [Omnigent](https://github.com/omnigent-ai/omnigent) server |

Every solve keeps a [proof ledger](proof-ledger.md).

Only you can run the commands that start agents or change files. When Claude itself tries `/swarm solve`, `approve` or
`apply`, it is told to ask you. Claude may still read status, plans and discussions, save a team you described, and
suggest `/swarm` when it fits.
