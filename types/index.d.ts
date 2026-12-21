/** Something the user can do now. The core decides; the pane only draws it. */
export type Action = {
  id: string
  label: string
  key: string
  primary: boolean
  user_only: boolean
  enabled: boolean
  reason: string | null
  note: string | null
  input: string | null
}
/** One solve, as `core/swarm.py status --json` describes it. */
export type Run = {
  topic: string
  title: string
  phase: string
  label: string
  step: string
  seconds: number
  is_running: boolean
  check: string | null
  plan: string | null
  objections: Record<string, string>
  summary?: string
  ready?: boolean
  error: string | null
  team: { name: string; model: string | null; role: string; state: string }[]
  actions: Action[]
  requirements: { met: boolean; text: string }[]
  brief: string | null
}
/** A board topic, solve or plain thread, as `core/swarm.py board --json` lists it. */
export type Topic = {
  topic: string
  is_run: boolean
  posts: number
  untrusted: number
  last: string | null
  lead: string | null
  roster: { name: string; state: string }[]
}
export type Post = { id: string; ts: string; from: string; to: string[]; type: string; body: string }
export type Worker = { name: string; agentId: string; brief: string; isStopped: boolean }
export type Tab = 'overview' | 'talk' | 'diff'
export type View = { topic: string; tab: Tab; isActive: boolean }

declare module 'claude-code' {
  interface PluginState {
    'swarm-bridge': {
      view: Shaped<View>
      runs: Shaped<Run[]>
      start: Shaped<Action[]>
      topics: Shaped<Topic[]>
      posts: Shaped<Post[]>
      workers: Shaped<Worker[]>
      seen: Shaped<string[]>
      diff: string
      error: string
    }
  }
}
