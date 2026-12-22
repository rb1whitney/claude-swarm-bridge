// Everything the plugin knows about the world outside Claude Code goes through core/swarm.py and core/comm.py.
import type { EngineInterface } from 'claude-code'

import { getRuns, getView, setDiff, setError, setPosts, setRuns, setStart, setTopics, setView } from './state'
import type { Action, Post, Run, Tab, Topic } from '../types'

export type $ = EngineInterface

export const PANE = 'swarm'
export const CREW = 'crew' // the board topic that Claude workers report on
export const NAME_RE = /^[a-z][a-z0-9_-]{0,31}$/
export const TOPIC_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/
const CONTROL_RE = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g

// Module variables start over on reload; what must survive one lives in state.ts.
export const ctx = { cwd: '', root: '', team: '', maxWorkers: 3 }

/** Agent text, safe to draw: line breaks stay, escape sequences go. */
export function clean(text: string, limit = 20_000): string {
  const safe = text.replace(CONTROL_RE, '')
  return safe.length > limit ? `${safe.slice(0, limit)}\n[cut]` : safe
}

export function oneLine(text: string, limit: number): string {
  const line = clean(text).split('\n').find(l => l.trim() !== '')?.trim() ?? ''
  return line.length > limit ? `${line.slice(0, limit - 3)}...` : line
}

export function since(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  return seconds < 3600 ? `${Math.floor(seconds / 60)}m` : `${Math.floor(seconds / 3600)}h`
}

type Ran = { ok: boolean; out: string; err: string }

async function python($: $, script: string, args: string[], stdin?: string): Promise<Ran> {
  try {
    const r = await $.process.run(['python3', '-B', `${$.plugin.root}/core/${script}`, ...args],
      { cwd: ctx.cwd, stdin, timeoutMs: args.includes('--live') ? 180_000 : 60_000 })
    // The last line is the reason; anything before it is notes.
    const err = r.stderr.trim().split('\n').pop() ?? ''
    return { ok: r.exitCode === 0, out: r.stdout, err: clean(err.replace(/^(swarm|comm\.py): /, ''), 400) }
  } catch {
    return { ok: false, out: '', err: 'python3 did not answer. Swarm needs Python 3.11 or newer on PATH.' }
  }
}

export function swarm($: $, args: string[], stdin?: string): Promise<Ran> {
  return python($, 'swarm.py', args, stdin)
}

export async function comm($: $, args: string[], stdin?: string): Promise<Ran> {
  if (!ctx.root) await refresh($)
  return python($, 'comm.py', ['--root', ctx.root, ...args], stdin)
}

export function quote(s: string): string {
  return /^[A-Za-z0-9_./~:@%+=-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`
}

/** The command a worker runs itself, with full paths so it works from any folder. */
export function commCommand($: $): string {
  return `python3 -B ${quote(`${$.plugin.root}/core/comm.py`)} --root ${quote(ctx.root)}`
}

export async function refresh($: $): Promise<void> {
  const r = await swarm($, ['status', '--json'])
  if (!r.ok) return setError($, r.err)
  const found = JSON.parse(r.out) as { root: string; runs: Run[]; start?: Action[] }
  ctx.root = found.root
  await setError($, '')
  await setStart($, found.start ?? [])
  const listed = await swarm($, ['board', '--json'])
  if (listed.ok) await setTopics($, (JSON.parse(listed.out) as Topic[]).slice(0, 30))
  const before = await getRuns($)
  await setRuns($, found.runs)
  for (const run of found.runs) {
    if (!run.is_running && before.find(b => b.topic === run.topic)?.is_running) await announce($, run)
  }
  const { topic } = await getView($)
  if (topic) await loadPosts($, topic)
}

/** Agents finished their part and it is the user's turn: say so, and have the answer in front of them. */
async function announce($: $, run: Run): Promise<void> {
  $.ui.toast(`${run.label}: ${oneLine(run.title, 60)}`)
  // Never swap the run under the user's fingers: a key meant for one must not reach another. "Also here" lists it.
  const { topic } = await getView($)
  const shown = (await getRuns($)).find(r => r.topic === topic)
  if (shown && shown.topic !== run.topic && !['applied', 'discarded'].includes(shown.phase)) return
  // Its keys should work at once, as pi's screen does. The surface grants focus only over an empty prompt,
  // so nothing the user is typing is taken from them.
  await show($, run.topic, 'overview', !run.is_running)
}

async function loadPosts($: $, topic: string): Promise<void> {
  const r = await swarm($, ['board', topic, '--json'])
  if (r.ok) await setPosts($, (JSON.parse(r.out) as Post[]).slice(-200))
}

export async function show($: $, topic: string, tab: Tab = 'overview', focus = false): Promise<void> {
  await setView($, { topic, tab })
  if (topic) await loadPosts($, topic)
  if (tab === 'diff') {
    const r = await swarm($, ['diff', topic])
    await setDiff($, clean(r.ok ? r.out : r.err, 90_000))
  }
  await $.ui.open({ id: PANE, title: 'Swarm', ...(focus ? { focus: true } : {}) })
}

/** The run the user means when they name none: the one on screen, or the newest. */
export async function current($: $): Promise<Run | undefined> {
  const list = await getRuns($)
  const { topic } = await getView($)
  return list.find(r => r.topic === topic) ?? list[0]
}
