import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// Stands in for core/*.py: the plugin reaches the world only through `$.process.run`.
// The actions are what core/swarm.py offers in each state; tests/core_contract keeps them equal.
const ACTIONS = {"running": [{"id": "say", "label": "Tell them", "key": "s", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should they know?"}, {"id": "cancel", "label": "Cancel", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}], "planned": [{"id": "approve", "label": "Build it", "key": "b", "primary": true, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}, {"id": "change", "label": "Change it", "key": "c", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should be different?"}, {"id": "discard", "label": "Drop it", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}], "done": [{"id": "apply", "label": "Apply to my files", "key": "a", "primary": true, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}, {"id": "diff", "label": "See the diff", "key": "d", "primary": false, "user_only": false, "enabled": true, "reason": null, "note": null, "input": null}, {"id": "change", "label": "Change it", "key": "c", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should be different?"}, {"id": "discard", "label": "Drop it", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}], "stopped": [{"id": "approve", "label": "Build again", "key": "b", "primary": false, "user_only": true, "enabled": false, "reason": "there is no plan yet", "note": null, "input": null}, {"id": "discard", "label": "Drop it", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}], "start": [{"id": "demo", "label": "Try it on a throwaway project", "key": "t", "primary": true, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}, {"id": "solve", "label": "Solve a problem", "key": "n", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should the agents solve?"}]}
const RUN = {
  topic: 'fix-login-1', title: 'The login page logs people out', phase: 'discussing', label: 'discussing',
  step: 'claude-lead writes the plan', seconds: 75, is_running: true, check: 'npm test', plan: null, objections: {}, error: null,
  team: [{ name: 'claude-lead', model: 'sonnet', role: 'lead', state: 'working' },
    { name: 'pi-builder', model: null, role: 'builder', state: 'waiting' }],
  actions: ACTIONS.running, requirements: [] as { met: boolean; text: string }[], brief: 'The login page logs people out',
}
const PLANNED = { ...RUN, phase: 'planned', label: 'plan ready', is_running: false, step: 'waiting for you',
  plan: '**Goal:** keep the session', objections: { 'agy-reviewer': 'OBJECT the cookie is shared' }, actions: ACTIONS.planned }
const DONE = { ...PLANNED, phase: 'done', label: 'result ready', ready: true, objections: {},
  summary: 'READY: The login page logs people out\n- Check: passed\n- Keep it: /swarm apply fix-login-1', actions: ACTIONS.done,
  requirements: [{ met: true, text: '"logs people out" (auth.ts:12)' }] }
const STOPPED = { ...PLANNED, phase: 'cancelled', label: 'cancelled', plan: null, actions: ACTIONS.stopped }

type Reply = { exitCode?: number; stdout?: string; stderr?: string }
type Post = { id: string; ts: string; from: string; to: string[]; type: string; body: string }

async function start($: any, on: On, first: object[] = [], reply: (argv: string[]) => Reply | undefined = () => undefined, topics: object[] = []) {
  const seen = {
    runs: first, calls: [] as string[][], stdins: [] as string[], toasts: [] as string[], sends: [] as any[],
    prompts: [] as string[], spawns: [] as any[], opened: 0, focused: [] as boolean[], posts: [] as Post[], commands: [] as any[],
  }
  on('command.register', (_, e) => { seen.commands.push([e.name, e.immediate]); return { value: { command: e.name } } })
  on('ui.open', (_, e) => { seen.opened += 1; seen.focused.push(Boolean(e.focus)); return { value: { isPlaced: true } } })
  on('ui.toast', (_, e) => { seen.toasts.push(e.text); return { value: undefined } })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('process.run', (_, e) => {
    const argv = [...e.argv].slice(2)
    seen.calls.push(argv)
    seen.stdins.push(e.init?.stdin ?? '')
    const own = reply(argv)
    let stdout = ''
    if (argv[1] === 'status') stdout = argv.includes('--json') ? JSON.stringify({ root: '/repo/.agent/comm', start: ACTIONS.start, runs: seen.runs }) : 'status text'
    if (argv[1] === 'board') stdout = JSON.stringify(argv[2] === '--json' ? topics : seen.posts)
    if (argv.includes('--background')) stdout = 'topic=fix-login-1\n'
    return { value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false, ...own } }
  })
  on('agent.spawn', (_, e) => { seen.spawns.push(e); return { model: 'test', agentId: `a${seen.spawns.length}` } })
  on('session.send', (_, e) => { seen.sends.push(e); return { isDelivered: true } as never })
  on('prompt.submit', (_, e) => { seen.prompts.push(e.text); return { text: e.text } as never })
  const clock = mock.clock(on)
  await $.session.start({ cwd: '/repo', surface: 'terminal', isInteractive: true })
  const cmd = (args: string, origin: unknown = { kind: 'composer' }) =>
    $.command.run({ command: 'swarm', args, origin, presentation: 'inline' }).then((r: any) => r.text as string)
  const pane = (surface = 'terminal') => $.ui.mount({
    plugin: 'swarm-bridge', surface, component: 'Pane', requestId: 'swarm',
    props: { title: 'Swarm', isFocused: false, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
  })
  const ran = (name: string) => seen.calls.filter(c => c[1] === name)
  return { seen, clock, cmd, pane, ran }
}

test('nothing runs until the user uses a command', async ($, on) => {
  const { seen, clock } = await start($, on, [RUN])
  await clock.advance(60_000)
  expect(seen.calls.length).toBe(0)
  expect(seen.commands).toEqual([['swarm', true], ['board', true]])
})

test('the first look explains itself and offers a safe try', async ($, on) => {
  const { seen, cmd, pane } = await start($, on)
  expect(await cmd('')).toMatch(/pane open/)
  const ui = await pane()
  expect((await ui.find({ type: 'Text', text: /One problem, several agents/ }))).toBeTruthy()
  await ui.press({ key: 'demo' })
  expect(seen.calls.some(c => c[1] === 'demo' && c.includes('--background'))).toBe(true)
  await ui.unmount()
})

test('solve sends the problem over stdin and its options as arguments', async ($, on) => {
  const { seen, cmd } = await start($, on, [RUN])
  expect(await cmd(`solve --check "npm run t" --team claude,pi it's "broken"; $(id)`)).toMatch(/plan comes to you/)
  const i = seen.calls.findIndex(c => c[1] === 'solve')
  expect(seen.calls[i]?.slice(1)).toEqual(
    ['solve', '--background', '--host', 'claude', '--check', 'npm run t', '--team', 'claude,pi', '-'])
  expect(seen.stdins[i]).toBe(`it's "broken"; $(id)`)
  expect(await cmd('solve')).toMatch(/What would you like to solve/)
})

test('the configured team is used', { options: { team: 'pi,claude:haiku' } }, async ($, on) => {
  const { cmd, ran } = await start($, on, [RUN])
  await cmd('solve it')
  expect(ran('solve')[0]).toContain('pi,claude:haiku')
})

test('a finished plan opens by itself, and its buttons act', async ($, on) => {
  const { seen, clock, cmd, pane, ran } = await start($, on, [RUN])
  await cmd('solve it')
  const before = seen.opened
  seen.runs = [PLANNED]
  await clock.advance(3000)
  expect(seen.toasts[0]).toMatch(/plan ready: The login page/)
  expect(seen.opened).toBe(before + 1)
  expect(seen.focused.at(-1)).toBe(true) // its keys work at once; the surface grants it only over an empty prompt
  expect(seen.focused[0]).toBe(false) // a command the user typed leaves the keys where they are
  expect(seen.prompts.length).toBe(0) // showing a plan costs the user no model turn

  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await pane(surface)
    expect(await ui.find({ type: 'Markdown', text: /keep the session/ })).toBeTruthy()
    expect(await ui.find({ type: 'Text', text: /Still objects, agy-reviewer: the cookie is shared/ })).toBeTruthy()
    expect(await ui.find({ type: 'Text', text: /tested with: npm test/ })).toBeTruthy()
    await ui.unmount()
  }
  const ui = await pane()
  await ui.press({ key: 'approve' })
  expect(ran('approve')[0]).toContain('fix-login-1')
  await ui.input({ key: 'change', text: 'keep the name' })
  expect(seen.stdins.at(seen.calls.findIndex(c => c[1] === 'change'))).toBe('keep the name')
  await ui.unmount()
})

test('another run that finishes does not take the pane', async ($, on) => {
  const other = { ...RUN, topic: 'other-2', title: 'Another problem' }
  const { seen, clock, cmd, pane } = await start($, on, [PLANNED, other])
  await cmd('') // the pane shows the newest, fix-login-1, and stays on it
  const before = seen.opened
  seen.runs = [{ ...PLANNED, topic: 'other-2', title: 'Another problem' }, PLANNED]
  await clock.advance(3000)
  expect(seen.toasts.at(-1)).toMatch(/plan ready: Another problem/)
  expect(seen.opened).toBe(before)
  const ui = await pane()
  await ui.press({ key: 'approve' })
  expect(seen.calls.find(c => c[1] === 'approve')).toContain('fix-login-1')
  await ui.unmount()
})

test('a result shows its diff and can be applied', async ($, on) => {
  const patch = 'diff --git a/x.js b/x.js\n--- a/x.js\n+++ b/x.js\n@@ -1,1 +1,1 @@\n-a\n+b\n'
  const { cmd, pane, ran } = await start($, on, [DONE],
    argv => (argv[1] === 'diff' ? { stdout: patch } : argv[1] === 'apply' ? { stdout: 'Applied to /repo' } : undefined))
  await cmd('')
  const ui = await pane()
  expect(await ui.find({ type: 'Text', text: /READY/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /Keep it/ })).toBeFalsy() // the buttons say it already
  await ui.press({ key: 'diff' })
  expect(await ui.find({ type: 'Code' })).toBeTruthy()
  await ui.unmount()
  expect(await cmd('apply')).toBe('Applied to /repo')
  expect(ran('apply').length).toBe(1)
})

test('questions are answered in the pane, and a suggested lesson can be kept', async ($, on) => {
  const [asking, learned] = [[{"id": "answer", "label": "Answer", "key": "r", "primary": true, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should they know?"}, {"id": "discard", "label": "Drop it", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}], [{"id": "apply", "label": "Apply to my files", "key": "a", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": "the tests or the review did not pass; look at the diff first", "input": null}, {"id": "diff", "label": "See the diff", "key": "d", "primary": false, "user_only": false, "enabled": true, "reason": null, "note": null, "input": null}, {"id": "change", "label": "Change it", "key": "c", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": "What should be different?"}, {"id": "learn", "label": "Keep the lesson", "key": "l", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": "Blameless retro suggests, for the reviewer: Do not reject what you cannot check.", "input": null}, {"id": "discard", "label": "Drop it", "key": "x", "primary": false, "user_only": true, "enabled": true, "reason": null, "note": null, "input": null}]]
  const waiting = { ...PLANNED, phase: 'asking', label: 'waiting for your answer', plan: null, objections: {},
    summary: 'The agents want to know:\n- Keep the old name?', actions: asking }
  const first = await start($, on, [waiting])
  await first.cmd('')
  const ui = await first.pane()
  expect(await ui.find({ type: 'Text', text: /Keep the old name/ })).toBeTruthy()
  await ui.unmount()
  expect(await first.cmd('answer')).toMatch(/What should they know/)
  await first.cmd('answer keep it')
  expect(first.ran('answer').length).toBe(1)
  expect(learned.find((a: { id: string }) => a.id === 'learn')!.note).toMatch(/Do not reject/)
})

test('a solve without a team shows the question instead of a promise', async ($, on) => {
  const asking = { ...PLANNED, topic: 'fix-1', phase: 'asking', label: 'waiting for your answer', plan: null, objections: {},
    summary: 'Who should work on this?\n1. claude: claude only', actions: [] }
  const { cmd } = await start($, on, [asking], argv => (argv[1] === 'solve' ? { stdout: 'topic=fix-1' } : undefined))
  expect(await cmd('solve it is broken')).toMatch(/Who should work on this[\s\S]*swarm answer <number or team>/)
})

test('the name of the run may come first, as status prints it', async ($, on) => {
  const asking = { ...PLANNED, phase: 'asking', label: 'waiting for your answer', plan: null, objections: {},
    actions: [{ id: 'answer', label: 'Answer', key: 'r', primary: true, user_only: true, enabled: true, reason: null, note: null, input: 'Who?' }] }
  const { cmd, ran } = await start($, on, [{ ...asking, topic: 'newer-1' }, { ...asking, topic: 'older-1' }], argv => (argv[1] === 'answer' ? { stdout: '' } : undefined))
  await cmd('answer older-1 3')
  expect(JSON.stringify(ran('answer')[0])).toMatch(/older-1/)
  expect(await cmd('answer older-1')).toMatch(/Add it after the command/)
})

test('a demo without a team says where to choose one', async ($, on) => {
  const asking = { ...PLANNED, topic: 'demo-1', phase: 'asking', label: 'waiting for your answer', plan: null, objections: {}, actions: [] }
  const { cmd } = await start($, on, [asking], argv => (argv[1] === 'demo' ? { stdout: 'topic=demo-1' } : undefined))
  expect(await cmd('demo')).toMatch(/Who should work on it[\s\S]*swarm answer <number or team>/)
})

test('one agent instead of a swarm puts the request in the prompt and does not send it', async ($, on) => {
  const asking = { ...PLANNED, phase: 'asking', label: 'waiting for your answer', plan: null, objections: {}, brief: 'it is broken',
    summary: 'Who should work on this?', actions: [{ id: 'answer', label: 'Answer', key: 'r', primary: true, user_only: true, enabled: true, reason: null, note: null, input: 'What should they know?' }] }
  const filled: string[] = []
  let isFilled = true
  on('prompt.fill', (_, e) => { filled.push(e.text); return { isFilled } as never })
  const { cmd, seen } = await start($, on, [asking], argv => (argv[1] === 'answer' ? { stdout: 'No swarm: nobody was started.\n\nit is broken' } : undefined))
  expect(await cmd('answer 1')).toMatch(/press Enter to give it to Claude/)
  expect(filled).toEqual(['it is broken'])
  isFilled = false
  expect(await cmd('answer 1')).toMatch(/nobody was started[\s\S]*it is broken/)
  expect(seen.prompts.length).toBe(0)
})

test('only the user can spend money or change files', async ($, on) => {
  const { cmd, ran } = await start($, on, [PLANNED])
  for (const args of ['solve x', 'demo', 'approve', 'apply', 'discard', 'change x', 'say x', 'answer x', 'learn', 'cancel', 'team pi,agy', 'worker a b', 'stop a']) {
    expect(await cmd(args, { kind: 'model' })).toMatch(/must be typed by the user/)
  }
  expect(ran('approve').length + ran('apply').length + ran('solve').length).toBe(0)
  expect(await cmd('status', { kind: 'model' })).toBe('status text')
})

test('what goes wrong is said in one line', async ($, on) => {
  const { cmd } = await start($, on, [], argv =>
    (argv[1] === 'solve' ? { exitCode: 1, stderr: 'Note: x\nswarm: Not on PATH: agy. Install it.\n' } : undefined))
  expect(await cmd('solve it')).toBe('Not on PATH: agy. Install it.')
  expect(await cmd('fix the login')).toMatch(/\/swarm solve fix the login/)
})

test('a missing python is explained in the pane', async ($, on) => {
  const { cmd, pane } = await start($, on, [], () => ({ exitCode: 1, stderr: 'swarm: Cannot read swarm.json' }))
  await cmd('')
  const ui = await pane()
  expect(await ui.find({ type: 'Text', text: /Cannot read swarm.json/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /swarm doctor/ })).toBeTruthy()
  await ui.unmount()
})

test('agent text cannot send escape sequences to the terminal', async ($, on) => {
  const { seen, pane } = await start($, on, [DONE])
  seen.posts = [{ id: '001-pi', ts: '2026-01-01T10:00:00Z', from: 'pi', to: ['claude'], type: 'reply', body: 'hi\u001b]52;c;Zm9v\u0007' }]
  await $.command.run({ command: 'board', args: '', origin: { kind: 'composer' }, presentation: 'inline' } as never)
  const ui = await pane()
  const row = await ui.find({ type: 'Markdown', text: /hi/ })
  expect(JSON.stringify(row)).not.toMatch(/\\u001b|\\u0007/)
  await ui.unmount()
})

test('the line above the prompt follows the run and can be hidden', async ($, on) => {
  const { cmd } = await start($, on, [PLANNED])
  const band = () => $.ui.render({ component: 'AbovePrompt', requestId: 'b', props: { hasSurvey: false }, surface: 'terminal' } as never)
  expect(JSON.stringify(await band()) ?? '').not.toMatch(/plan ready/)
  await cmd('status')
  expect(JSON.stringify(await band())).toMatch(/plan ready/)
  await $.ui.press({ plugin: 'swarm-bridge', key: 'hide' } as never)
  expect(JSON.stringify(await band()) ?? '').not.toMatch(/plan ready/)
})

test('a worker is briefed, woken by its messages, and its reports wake this session once', { options: { maxWorkers: 1 } }, async ($, on) => {
  const { seen, clock, cmd } = await start($, on)
  const post = (from: string, to: string[], type: string) =>
    seen.posts.push({ id: `00${seen.posts.length + 1}-${from}`, ts: '2026-01-01T10:00:00Z', from, to, type, body: 'SECRET TEXT' })
  post('old', ['claude'], 'done')
  expect(await cmd('worker tester write tests')).toMatch(/tester is working/)
  expect(seen.spawns[0].prompt).toMatch(/Brief: write tests/)
  expect(seen.spawns[0].prompt).toMatch(/core\/comm\.py --root \/repo\/\.agent\/comm read/)
  expect(await cmd('worker second more')).toMatch(/the most you allow/)
  for (const bad of ['claude', 'human', 'Bad']) expect(await cmd(`worker ${bad} x`)).toMatch(/cannot be a worker name/)

  await clock.advance(3000)
  expect(seen.prompts.length + seen.sends.length).toBe(0) // history wakes nobody
  post('claude', ['tester'], 'handoff')
  await clock.advance(3000)
  expect(seen.sends.length).toBe(1)
  post('tester', ['claude'], 'done')
  await clock.advance(3000)
  post('tester', ['claude'], 'done')
  await clock.advance(3000)
  expect(seen.prompts.length).toBe(1)
  expect(seen.prompts[0]).not.toMatch(/SECRET TEXT/)
  expect(await cmd('stop tester')).toMatch(/stops after/)
  expect(await cmd('stop tester')).toMatch(/No worker is active/)
})

test('the buttons are the core\'s actions, and one not possible now says why', async ($, on) => {
  const { seen, cmd, pane, ran } = await start($, on, [STOPPED])
  await cmd('')
  const ui = await pane()
  expect(await ui.find({ type: 'Button', label: /Build again \(there is no plan yet\)/ })).toBeTruthy()
  await ui.press({ key: 'approve' })
  expect(seen.toasts.at(-1)).toBe('Not now: there is no plan yet.')
  expect(ran('approve').length).toBe(0)
  await ui.unmount()
  expect(await cmd('approve')).toBe('Not now: there is no plan yet.')
  expect(await cmd('apply')).toMatch(/apply is not possible now/)
  expect(await cmd('approve nope')).toMatch(/no solve named 'nope'/)
})

test('a result that did not pass says so, and lists what the request asked for', async ($, on) => {
  const shaky = { ...DONE, ready: false, actions: ACTIONS.done.map((a: any) => (a.id === 'apply'
    ? { ...a, primary: false, note: 'the tests or the review did not pass; look at the diff first' } : a)) }
  const { cmd, pane } = await start($, on, [shaky])
  await cmd('')
  const ui = await pane()
  expect(await ui.find({ type: 'Text', text: /did not pass; look at the diff first/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /logs people out" \(auth\.ts:12\)/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /word for word/ })).toBeTruthy()
  await ui.unmount()
})

test('plain board topics are listed, and the user can answer and mark posts as seen', async ($, on) => {
  const chat = { topic: 'chat', is_run: false, posts: 2, untrusted: 0, last: '2026-01-01T10:00:00Z', lead: 'pi', roster: [] }
  const { seen, cmd, pane } = await start($, on, [], undefined, [chat])
  seen.posts = [{ id: '002-pi', ts: '2026-01-01T10:00:00Z', from: 'pi', to: ['all'], type: 'reply', body: 'done?' }]
  await cmd('')
  let ui = await pane()
  await ui.press({ key: 'topic-chat' })
  await ui.unmount()
  ui = await pane()
  await ui.press({ key: 'ack-002-pi' })
  const posted = seen.calls.filter(c => c[0]?.endsWith('comm.py') && c.includes('post'))
  expect(posted[0]).toEqual(expect.arrayContaining(['--from', 'human', '--type', 'ack', '--reply-to', '002-pi']))
  await ui.input({ key: 'post', text: 'yes, ship it' })
  expect(seen.stdins[seen.calls.findLastIndex(c => c.includes('brief'))]).toBe('yes, ship it')
  await ui.unmount()
  expect(await cmd('', { kind: 'composer' })).toMatch(/pane open/)
  const board = (args: string, kind: 'composer' | 'model' = 'composer') =>
    $.command.run({ command: 'board', args, origin: { kind } as never, presentation: 'inline' as never }).then((r: any) => r.text as string)
  expect(await board('chat reply 002-pi thanks')).toBe('Posted on chat.')
  expect(await board('chat say hi', 'model')).toMatch(/must be typed by the user/)
})

test('team subcommands split arguments and approve forwards --parallel', async ($, on) => {
  const { seen, cmd } = await start($, on, [PLANNED])
  await cmd('team save regular agy,claude:sonnet,agy')
  const teamCall = seen.calls.find(c => c[1] === 'team')
  expect(teamCall?.slice(1)).toEqual(['team', '--host', 'claude', 'save', 'regular', 'agy,claude:sonnet,agy'])
  await cmd('approve --parallel fix-login-1')
  const appCall = seen.calls.find(c => c[1] === 'approve')
  expect(appCall?.slice(1)).toEqual(['approve', '--background', '--host', 'claude', '--parallel', 'fix-login-1'])
})
