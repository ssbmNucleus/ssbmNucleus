import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { playSound } from '../../shared/audio/sounds'
import { canSeek, clock, frameAt, keyFrame, seekView } from './watchSeek'

const POLL_MS = 250

// The plain watch's position (tracker/replays/seek.py), polled while the
// popup shows it: `job` is useWatchJob's, `active` whether the game is on.
// `seekTo` asks the playback Dolphin to jump: it loads the replay again from
// that frame and fast-forwards to it (a few seconds), so the answer while it
// does is `seeking` with the frame asked for.
export function useWatchSeek(job, active) {
  const id = active && job?.seekable ? job.id : null
  const [position, setPosition] = useState(null)

  const refresh = useCallback(() => {
    if (!id) return Promise.resolve()
    return api.get('/api/nucleome/watch-mods/position', { query: { job_id: id } })
      .then((p) => setPosition(p))
      .catch(() => {})
  }, [id])

  useEffect(() => {
    setPosition(null)
    if (!id) return undefined
    refresh()
    const timer = setInterval(refresh, POLL_MS)
    return () => clearInterval(timer)
  }, [id, refresh])

  const seekTo = useCallback(async (frame) => {
    if (!id) return
    await api.post('/api/nucleome/watch-mods/seek', { job_id: id, frame }).catch(() => {})
    await refresh()
  }, [id, refresh])

  return { available: !!id, position, seekTo }
}

/** The status line while a seek runs, else null. */
export function seekingDetail(seek) {
  const p = seek?.position
  if (!p?.seeking || p.frame == null) return null
  return `Jumping to ${clock(p.frame - p.first)}…`
}

// Under the game: elapsed, the bar, the replay's length. Click or drag to
// jump; arrow keys step 5 s, Home/End go to the ends (one jump per release).
export default function WatchSeekBar({ seek, enabled = true }) {
  const { position, seekTo } = seek
  const trackRef = useRef(null)
  const [held, setHeld] = useState(null)   // the frame under a held pointer/key
  const view = seekView(position, held)
  const usable = enabled && canSeek(position)

  const frameUnder = (e) => {
    const r = trackRef.current.getBoundingClientRect()
    return frameAt(position, r.width ? (e.clientX - r.left) / r.width : 0)
  }
  const commit = async (frame) => {
    setHeld(frame)
    playSound('boop')
    await seekTo(frame)
    setHeld(null)
  }

  const onPointerDown = (e) => {
    if (!usable || e.button !== 0) return
    e.currentTarget.setPointerCapture?.(e.pointerId)
    setHeld(frameUnder(e))
  }
  const onPointerMove = (e) => {
    if (held != null && e.currentTarget.hasPointerCapture?.(e.pointerId)) setHeld(frameUnder(e))
  }
  const onPointerUp = (e) => {
    if (held == null || !e.currentTarget.hasPointerCapture?.(e.pointerId)) return
    e.currentTarget.releasePointerCapture?.(e.pointerId)
    commit(frameUnder(e))
  }
  const onKeyDown = (e) => {
    if (!usable) return
    const next = keyFrame(position, held ?? view.frame, e.key)
    if (next == null) return
    e.preventDefault()
    setHeld(next)
  }
  const onKeyUp = (e) => {
    if (held != null && keyFrame(position, held, e.key) != null) commit(held)
  }

  const pct = `${(view.fraction * 100).toFixed(3)}%`
  return (
    <div className={`watchmods-seek${usable ? '' : ' is-disabled'}${view.seeking ? ' is-seeking' : ''}`}>
      <span className="watchmods-seek-time">{view.elapsed}</span>
      <div
        ref={trackRef}
        className="watchmods-seek-track"
        role="slider"
        tabIndex={usable ? 0 : -1}
        aria-label="Seek"
        aria-disabled={!usable}
        aria-valuemin={0}
        aria-valuemax={view.ready ? position.last - position.first : 0}
        aria-valuenow={view.frame == null ? undefined : view.frame - position.first}
        aria-valuetext={`${view.elapsed} of ${view.total}`}
        title={view.seeking ? 'Dolphin is jumping there…' : undefined}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => setHeld(null)}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
      >
        <div className="watchmods-seek-fill" style={{ width: pct }} />
        {view.frame != null && <div className="watchmods-seek-thumb" style={{ left: pct }} />}
      </div>
      <span className="watchmods-seek-time">{view.total}</span>
    </div>
  )
}
