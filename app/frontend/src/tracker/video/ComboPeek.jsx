import { useEffect, useRef, useState } from 'react'
import { loadLiteClip } from '../replays/liteClipLoader.js'
import { paintTimelineFrame, timelineRenderer } from './paintTimeline'
import { clipFrames, editTime, FPS } from './timeline'

// Wait this long before loading what the pointer rests on, so sweeping over the
// list does not start a load per row.
const SETTLE_MS = 160

/** The light preview of one search result in the Add combo dialog: the same
 * Watch Lite drawing as the editor's preview, looping the clip's frames. One
 * load at a time: a new clip cancels the load before it. */
export default function ComboPeek({ clip }) {
  const canvas = useRef(null)
  const [loaded, setLoaded] = useState(null)
  const [error, setError] = useState('')
  const [renderer, setRenderer] = useState()
  const [frame, setFrame] = useState(0)
  const [playing, setPlaying] = useState(true)
  const clock = useRef({ frame: 0, from: 0, start: 0 })
  const key = clip ? `${clip.game_id}:${clip.start_frame}:${clip.end_frame}` : ''
  const frames = clip ? clipFrames(clip) : 0

  useEffect(() => {
    let mounted = true
    timelineRenderer().then((result) => { if (mounted) setRenderer(result) })
    return () => { mounted = false }
  }, [])

  useEffect(() => {
    setError('')
    const cv = canvas.current
    cv.getContext('2d').clearRect(0, 0, cv.width, cv.height)
    if (!clip) return undefined
    const controller = new AbortController()
    const timer = setTimeout(() => {
      loadLiteClip({ gameId: clip.game_id, start: clip.start_frame, end: clip.end_frame,
        includeConversions: false, signal: controller.signal })
        .then((result) => {
          clock.current = { frame: 0, from: 0, start: performance.now() }
          setLoaded({ key, clip: result })
          setPlaying(true)
        })
        .catch((e) => { if (e.name !== 'AbortError') setError(e.message || 'Replay unavailable') })
    }, SETTLE_MS)
    return () => { clearTimeout(timer); controller.abort() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const ready = loaded?.key === key && renderer !== undefined

  useEffect(() => {
    if (!ready) return undefined
    const cv = canvas.current
    const ctx = cv.getContext('2d')
    const entry = { id: key, name: clip.name, start_frame: clip.start_frame,
      end_frame: clip.end_frame, frames, offset: 0, fadeIn: 0, fadeOut: 0 }
    const state = {}
    const c = clock.current
    let request, last = null
    function tick(now) {
      request = requestAnimationFrame(tick)
      const position = playing ? c.from + (now - c.start) * FPS / 1000 : c.frame
      c.frame = ((Math.floor(position) % frames) + frames) % frames
      setFrame(c.frame)
      const dpr = window.devicePixelRatio || 1
      const width = Math.round(cv.clientWidth * dpr), height = Math.round(cv.clientHeight * dpr)
      if (!width || !height) return
      if (cv.width !== width || cv.height !== height) {
        cv.width = width
        cv.height = height
        last = null
      }
      if (last === c.frame) return
      last = c.frame
      try {
        paintTimelineFrame(ctx, renderer, loaded.clip, entry, c.frame, state, dpr)
      } catch (e) {
        setError(e.message)
      }
    }
    request = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(request)
  }, [ready, playing, renderer, loaded, key, frames, clip])

  function scrub(value) {
    clock.current.frame = value
    setPlaying(false)
    setFrame(value)
  }

  function toggle() {
    const c = clock.current
    if (!playing) {
      c.from = c.frame
      c.start = performance.now()
    }
    setPlaying(!playing)
  }

  const note = !clip ? 'Point at a combo to preview it'
    : error ? error : !ready ? 'Loading replay…' : ''
  return (
    <div className="cv-peek" aria-label="Combo preview">
      <div className="cv-peek-stage">
        <canvas ref={canvas} className="cv-canvas" aria-label="Light preview of the combo" />
        {note && <div className="cv-preview-note">{note}</div>}
      </div>
      <div className="cv-transport cv-peek-transport">
        <button type="button" className="cv-button" disabled={!ready} onClick={toggle}>
          {playing ? 'Pause' : 'Play'}
        </button>
        <input aria-label="Preview playhead" type="range" min="0" max={Math.max(0, frames - 1)}
               disabled={!ready} value={ready ? frame : 0}
               onChange={(e) => scrub(e.target.valueAsNumber)} />
        <output title="Minutes:seconds.frames">{editTime(ready ? frame : 0)} / {editTime(frames)}</output>
      </div>
    </div>
  )
}
