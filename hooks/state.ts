// The plugin's values. They survive a reload of the module; changing a shape tag drops what an older version stored.
import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Action, Post, Run, Topic, View, Worker } from '../types'

type $ = EngineInterface

const view = atom({ plugin: 'swarm-bridge', key: 'view' } as const, { topic: '', tab: 'overview', isActive: false } as View, { shape: 'view-1' })
const runs = atom({ plugin: 'swarm-bridge', key: 'runs' } as const, [] as Run[], { shape: 'runs-1' })
const start = atom({ plugin: 'swarm-bridge', key: 'start' } as const, [] as Action[], { shape: 'start-1' })
const topics = atom({ plugin: 'swarm-bridge', key: 'topics' } as const, [] as Topic[], { shape: 'topics-1' })
const posts = atom({ plugin: 'swarm-bridge', key: 'posts' } as const, [] as Post[], { shape: 'posts-1' })
const workers = atom({ plugin: 'swarm-bridge', key: 'workers' } as const, [] as Worker[], { shape: 'workers-1' })
const seen = atom({ plugin: 'swarm-bridge', key: 'seen' } as const, [] as string[], { shape: 'seen-1' })
const diff = atom({ plugin: 'swarm-bridge', key: 'diff' } as const, '')
const error = atom({ plugin: 'swarm-bridge', key: 'error' } as const, '')

// The engine lists what a module stores by reading its source, so each value is named where it is used: here.
export async function getView($: $): Promise<View> { return read($, view) }
export async function getRuns($: $): Promise<Run[]> { return read($, runs) }
export async function getPosts($: $): Promise<Post[]> { return read($, posts) }
export async function getStart($: $): Promise<Action[]> { return read($, start) }
export async function getTopics($: $): Promise<Topic[]> { return read($, topics) }
export async function getWorkers($: $): Promise<Worker[]> { return read($, workers) }
export async function getSeen($: $): Promise<string[]> { return read($, seen) }
export async function getDiff($: $): Promise<string> { return read($, diff) }
export async function getError($: $): Promise<string> { return read($, error) }

export async function setView($: $, change: Partial<View>): Promise<void> { await update($, view, v => ({ ...v, ...change })) }
export async function setWorkers($: $, change: (list: Worker[]) => Worker[]): Promise<void> { await update($, workers, change) }
export async function setSeen($: $, ids: string[]): Promise<void> { await update($, seen, () => ids) }
export async function setDiff($: $, text: string): Promise<void> { await update($, diff, () => text) }

// The poller calls these every few seconds: an unchanged value is not written, so an idle pane is not drawn again.
export async function setError($: $, text: string): Promise<void> {
  if ((await read($, error)) !== text) await update($, error, () => text)
}
export async function setRuns($: $, list: Run[]): Promise<void> {
  if (JSON.stringify(await read($, runs)) !== JSON.stringify(list)) await update($, runs, () => list)
}
export async function setStart($: $, list: Action[]): Promise<void> {
  if (JSON.stringify(await read($, start)) !== JSON.stringify(list)) await update($, start, () => list)
}
export async function setTopics($: $, list: Topic[]): Promise<void> {
  if (JSON.stringify(await read($, topics)) !== JSON.stringify(list)) await update($, topics, () => list)
}
export async function setPosts($: $, list: Post[]): Promise<void> {
  if (JSON.stringify(await read($, posts)) !== JSON.stringify(list)) await update($, posts, () => list)
}
