import { useCallback, useEffect, useRef } from 'react'
import { api } from '../../shared/transport/api'

const CV = '/api/nucleome/combo-video'

/** What the beat sync plans from: everything that moves a clip or its hits, but not its warp. */
function syncKey(project) {
  const { timeline, song_id: songId } = project
  if (!timeline.beat_sync || songId == null) return ''
  return JSON.stringify([songId, timeline.music?.offset ?? 0, timeline.entries.map(
    ({ id, game_id, start_frame, end_frame, speed, camera }) => [id, game_id, start_frame, end_frame, speed, camera])])
}

const bare = ({ warp: _warp, ...rest }) => rest

/** The clips with these warps ({clip id: warp or null}); the same array when nothing changes. */
function withWarps(entries, warps) {
  let changed = false
  const out = entries.map((clip) => {
    if (!(clip.id in (warps || {}))) return clip
    const warp = warps[clip.id]
    if (JSON.stringify(warp || null) === JSON.stringify(clip.warp || null)) return clip
    changed = true
    return warp ? { ...bare(clip), warp } : bare(clip)
  })
  return changed ? out : entries
}

/** Sync hits to the beat in the editor: while the project's `beat_sync` is on (and it has a song), each change
 * that moves a clip or its hits asks the backend for the warps a save would keep (`/beat-sync`, beat_sync.py)
 * and puts them on the clips, so the preview and the timeline play them. Off, the warps go.
 *
 * Returns `syncNow()`: the clips with the plan for the project as it is now (asked at once, not debounced), also
 * put on the clips. The quick export waits for it, so it plays the plan Render for real will. */
export function useBeatSync(project, setProject) {
  const key = syncKey(project)
  const latest = useRef(project)
  latest.current = project

  const ask = useCallback(async (current, signal) => {
    const { warps } = await api.post(`${CV}/beat-sync`, {
      song_id: current.song_id,
      timeline: { entries: current.timeline.entries.map(bare), music: current.timeline.music },
    }, signal ? { signal } : undefined)
    return warps || {}
  }, [])

  const apply = useCallback((warps, forKey) => {
    setProject((current) => {
      if (syncKey(current) !== forKey) return current     // the clips moved since: a newer answer follows
      const entries = withWarps(current.timeline.entries, warps)
      return entries === current.timeline.entries ? current : { ...current, timeline: { ...current.timeline, entries } }
    })
  }, [setProject])

  useEffect(() => {
    if (!key) {
      setProject((current) => (current.timeline.entries.some((clip) => clip.warp)
        ? { ...current, timeline: { ...current.timeline, entries: current.timeline.entries.map(bare) } }
        : current))
      return undefined
    }
    const controller = new AbortController()
    const timer = setTimeout(() => {
      ask(latest.current, controller.signal).then((warps) => apply(warps, key)).catch(() => {})
    }, 300)
    return () => { clearTimeout(timer); controller.abort() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  return useCallback(async () => {
    const current = latest.current
    const forKey = syncKey(current)
    if (!forKey) return current.timeline.entries.map(bare)
    const warps = await ask(current)
    apply(warps, forKey)
    return withWarps(current.timeline.entries, warps)
  }, [ask, apply])
}
