import { loadLiteClip } from '../replays/liteClipLoader.js'
import { FIRST_FRAME } from './timeline'

const MAX_ENTRIES = 12
// Align replay windows instead of requesting a fresh bundle for each trim.
const WINDOW = 900

export function replayWindow(entry, frame) {
  const start = frame - ((frame - FIRST_FRAME) % WINDOW)
  return {
    key: `${entry.game_id}:${start}`, start,
    end: start + WINDOW - 1,
  }
}

export function createBundleCache() {
  const map = new Map()

  function get(entry, frame) {
    const { key, start, end } = replayWindow(entry, frame)
    if (!map.has(key)) {
      const pending = { value: null }
      pending.promise = loadLiteClip({ gameId: entry.game_id, start, end, includeConversions: false })
        .then((clip) => { pending.value = clip; return clip })
        .catch((error) => { pending.value = 'error'; throw error })
      map.set(key, pending)
      if (map.size > MAX_ENTRIES) map.delete(map.keys().next().value)
    }
    const cached = map.get(key)
    map.delete(key)
    map.set(key, cached)
    return cached.promise
  }

  function peek(entry, frame) {
    return map.get(replayWindow(entry, frame).key)?.value
  }

  function warm(entries, index, frame) {
    const entry = entries[index]
    const nextWindow = replayWindow(entry, frame).end + 1
    get(entry, frame).catch(() => {})
    if (nextWindow <= entry.end_frame) get(entry, nextWindow).catch(() => {})
    for (const next of entries.slice(index + 1, index + 3)) {
      get(next, next.start_frame).catch(() => {})
    }
  }

  return { get, peek, warm }
}
