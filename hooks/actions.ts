// What the user can do with a solve. The slash command and the pane's buttons both end here.
import { TOPIC_RE, comm, ctx, current, refresh, show, swarm } from './core'
import type { $ } from './core'
import { getRuns, getStart, setView } from './state'

const SOLVE_USAGE = 'What would you like to solve? Example: /swarm solve the login page logs people out'
const team = () => (ctx.team ? ['--team', ctx.team] : [])
// How each of the core's actions is run. Text goes over stdin, so nothing in it can turn into an option.
const ARGS: Record<string, (topic: string, extra?: string) => string[]> = {
  demo: () => ['demo', '--background', '--host', 'claude'],
  approve: (t, extra) => ['approve', '--background', '--host', 'claude', ...(extra === '--parallel' ? ['--parallel'] : []), t],
  'approve-parallel': t => ['approve', '--background', '--host', 'claude', '--parallel', t],
  change: t => ['change', t, '--background', '--host', 'claude', '-'],
  say: t => ['say', t, '-'],
  apply: (t, extra) => ['apply', ...(extra === '--anyway' ? ['--anyway'] : []), t],
  discard: t => ['discard', t],
  cancel: t => ['cancel', t],
  answer: t => ['answer', t, '--background', '--host', 'claude', '-'],
  learn: (t, extra) => ['learn', t, ...(extra ? [extra] : [])],
}
const SAID: Record<string, string> = {
  demo: 'A real run on a throwaway project with one bug. Your own files are not involved.',
  solve: 'The agents are on it. The plan comes to you before anything is built.',
  approve: 'Building in a separate worktree. You get the tested and reviewed diff.',
  change: 'Passed on to the agents.',
  say: 'They read it on their next turn.',
  answer: 'Passed on. The plan comes next.',
}

/**
 * Runs one of the core's actions, only if it is offered now: a pane drawn a moment ago, or a slash command,
 * must not act on a state that has moved on. With no topic it means the run on screen, or the newest.
 */
export async function perform($: $, id: string, text = '', topic = ''): Promise<string> {
  const starters = await getStart($)
  const isStart = starters.some(a => a.id === id)
  const run = isStart ? undefined : topic ? (await getRuns($)).find(r => r.topic === topic) : await current($)
  if (!isStart && topic && !run) return `There is no solve named '${topic}'. See /swarm status.`
  const action = (run ? run.actions : starters).find(a => a.id === id)
  if (!action) return run ? `'${run.topic}' is ${run.label}; ${id} is not possible now.` : 'Nothing here yet. Try /swarm demo.'
  if (!action.enabled) return `Not now: ${action.reason}.`
  if (action.input && !text.trim()) return `${action.input} Add it after the command.`
  if (id === 'solve') return solve($, text)
  if (id === 'diff') {
    await show($, run!.topic, 'diff')
    return 'The diff is in the pane.'
  }
  const args = ARGS[id]?.(run?.topic ?? '', text)?.filter(a => a !== '')
  if (!args) return `There is no ${id} here.`
  const r = await swarm($, args, action.input ? text.trim() : undefined)
  if (r.ok && ['apply', 'discard'].includes(id)) await setView($, { tab: 'overview' as const })
  await refresh($)
  if (!r.ok) return r.err
  if (r.out.startsWith('No swarm') && run?.brief) {
    // Filled in, not sent: the user may want to add to it, or pick another model first.
    const { isFilled } = await $.prompt.fill({ text: run.brief, mode: 'replace' })
    return isFilled ? 'No swarm. Your request is in the prompt; press Enter to give it to Claude.' : r.out.trim()
  }
  const started = /^topic=(\S+)$/m.exec(r.out)?.[1]
  if (started && TOPIC_RE.test(started)) await show($, started)
  if (id === 'demo' && (await getRuns($)).find(r => r.topic === started)?.phase === 'asking') {
    return 'Who should work on it? The pane shows your agents. Choose there, or with /swarm answer <number or team>.'
  }
  return SAID[id] ?? (r.out.trim() || 'Done.')
}

export async function solve($: $, text: string): Promise<string> {
  const options: string[] = []
  let problem = text.trim()
  for (;;) {
    const m = /^--(omnigent|no-check|(check|team|topic)\s+(?:"([^"]*)"|(\S+)))(?:\s+|$)/.exec(problem)
    if (!m) break
    options.push(...(m[2] ? [`--${m[2]}`, m[3] ?? m[4] ?? ''] : [`--${m[1]}`]))
    problem = problem.slice(m[0].length)
  }
  if (!problem || problem.startsWith('--')) return SOLVE_USAGE
  // The problem goes over stdin, so no character in it can turn into an option or a shell command.
  const r = await swarm($, ['solve', '--background', '--host', 'claude', ...team(), ...options, '-'], problem)
  if (!r.ok) return r.err
  const topic = /^topic=(\S+)$/m.exec(r.out)?.[1] ?? ''
  if (!TOPIC_RE.test(topic)) return 'It started, but did not say under which name. See /swarm status.'
  await refresh($)
  await show($, topic)
  // With no team saved, the core first asks who should work on it.
  const run = (await getRuns($)).find(r => r.topic === topic)
  if (run?.phase === 'asking') return `${run.summary ?? ''}\n\nAnswer in the pane, or with /swarm answer <number or team>`.trim()
  return SAID.solve!
}

/** The user's own words on a plain board thread, to everyone on it. A solve hears the user through /swarm say. */
export async function reply($: $, topic: string, text: string, replyTo?: string): Promise<string> {
  if (!TOPIC_RE.test(topic)) return `"${topic}" is not a topic name.`
  if (!text.trim()) return 'Say what to post: /board <topic> say <text>'
  if ((await getRuns($)).some(r => r.topic === topic)) return `'${topic}' is a solve; tell its agents with /swarm say.`
  const r = await comm($, ['post', '--topic', topic, '--from', 'human', '--to', 'all', '--type', replyTo ? 'reply' : 'brief',
    ...(replyTo ? ['--reply-to', replyTo] : []), '--body-file', '-'], text.trim())
  await refresh($)
  return r.ok ? `Posted on ${topic}.` : r.err
}

/** The user marks a post on a plain thread as seen, so the agent that wrote it is not left waiting. */
export async function ack($: $, topic: string, id: string): Promise<string> {
  const r = await comm($, ['post', '--topic', topic, '--from', 'human', '--to', 'all', '--type', 'ack',
    '--reply-to', id, '--body-file', '-'], `Read ${id}.`)
  await refresh($)
  return r.ok ? `Marked ${id} as seen.` : r.err
}

/** The web view of the same board. It opens in the browser; the address carries its key, so it is not echoed in full. */
export async function dashboard($: $, stop: boolean): Promise<string> {
  const r = await swarm($, ['dashboard', '--background', stop ? '--stop' : '--open'])
  if (!r.ok) return r.err
  return stop ? r.out.trim() : 'The dashboard is open in your browser. It answers on this machine only; /swarm dashboard --stop ends it.'
}

export async function printed($: $, args: string[]): Promise<string> {
  const r = await swarm($, args)
  return (r.out.trim() || r.err).trim()
}
