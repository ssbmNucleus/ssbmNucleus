import { useEffect, useRef, useState } from 'react'
import { createFootage } from './footage'
import { clipFootage } from './clipRenders'
import { createBundleCache, replayWindow } from './liteBundleCache'
import { paintFootageFrame, paintTimelineFrame, timelineRenderer } from './paintTimeline'
import { editTime, FPS, rateAt, rawLocal, sourceFrame } from './timeline'

function syncAudio(audio, music, seconds, duration, playing) {
  const source = music.offset + seconds
  const active = audio.src && source < audio.duration
  const fade = Math.min(duration, music.fade_out)
  audio.volume = (music.volume / 100) * (fade ? Math.min(1, (duration - seconds) / fade) : 1)
  if (!active) {
    audio.pause()
    return
  }
  const tolerance = playing ? 0.12 : 0.001
  if (!audio.seeking && Math.abs(audio.currentTime - source) > tolerance) audio.currentTime = source
  if (playing && audio.paused) audio.play().catch(() => {})
  if (!playing) audio.pause()
}

// The editor's preview: one canvas for the whole edit. Light clips are Watch
// Lite drawings; a clip with an up-to-date real render (`footage`: clip id ->
// its URL) plays that footage in the same canvas, so scrubbing, the playhead
// and fades work the same across mixed clips. `playhead` (playhead.js) hears
// the frame shown and the light preview's own camera there.
const NO_FOOTAGE = {}

export default function ComboVideoPreview({ audioUrl, music, layout, seek, footage = NO_FOOTAGE, playhead = null }) {
  const canvas = useRef(null)
  const audio = useRef(null)
  const cache = useRef(null)
  const real = useRef(null)
  if (!cache.current) cache.current = createBundleCache()
  if (!real.current) real.current = createFootage()
  const clock = useRef({ frame: 0, from: 0, start: 0, playing: false })
  const [renderer, setRenderer] = useState()
  const [frame, setFrame] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [note, setNote] = useState('')
  const { entries, total } = layout

  function goTo(value) {
    const c = clock.current
    c.frame = Math.max(0, Math.min(total - 1, value))
    c.playing = false
    setPlaying(false)
    setFrame(c.frame)
  }

  useEffect(() => {
    let mounted = true
    timelineRenderer().then((result) => { if (mounted) setRenderer(result) })
    const videos = real.current
    return () => { mounted = false; videos.dispose() }
  }, [])

  useEffect(() => {
    goTo(seek.frame)
    // A seek is an edit or a new project. Layout changes such as a transition
    // or music adjustment do not reset the playhead.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seek])

  useEffect(() => {
    let request
    let last = null
    let warmed = ''
    const paintState = {}
    const c = clock.current
    const cv = canvas.current
    const track = audio.current
    const videos = real.current
    const ctx = cv.getContext('2d')

    function tick(now) {
      request = requestAnimationFrame(tick)
      const position = c.playing ? c.from + (now - c.start) * FPS / 1000 : c.frame
      if (position >= total && c.playing) {
        c.playing = false
        setPlaying(false)
      }
      c.frame = Math.max(0, Math.min(total - 1, Math.floor(position)))
      setFrame(c.frame)
      syncAudio(track, music, Math.max(0, Math.min(total, position)) / FPS, total / FPS, c.playing)
      if (!total) {
        ctx.clearRect(0, 0, cv.width, cv.height)
        setNote('Add a clip to preview your edit')
        playhead?.set(c.frame, null)
        return
      }
      const i = entries.findIndex((entry) => c.frame < entry.offset + entry.frames)
      const entry = entries[i]
      const local = c.frame - entry.offset
      const source = sourceFrame(entry, local)
      const { url, atSpeed } = clipFootage(entry, footage[entry.id])
      const key = `${entry.id}:${url || replayWindow(entry, source).key}`
      if (key !== warmed) {
        if (!url) cache.current.warm(entries, i, source)
        // the next clips' footage starts loading before the playhead gets there
        for (const next of entries.slice(i + 1, i + 3)) {
          const upcoming = clipFootage(next, footage[next.id]).url
          if (upcoming) videos.video(upcoming)
        }
        warmed = key
      }
      if (url) {
        playhead?.set(c.frame, null)
        const showing = videos.follow(url, atSpeed ? local : rawLocal(entry, local), c.playing,
          atSpeed ? 1 : rateAt(entry, local))
        const dpr = window.devicePixelRatio || 1
        const width = Math.round(cv.clientWidth * dpr), height = Math.round(cv.clientHeight * dpr)
        if (!width || !height) return
        if (cv.width !== width || cv.height !== height) {
          cv.width = width
          cv.height = height
          last = null
        }
        if (!showing) {
          if (!last?.startsWith(`${entry.id}:real:`)) setNote('Loading footage…')
          return
        }
        const video = videos.video(url)
        const paintKey = `${entry.id}:real:${video.currentTime}:${local}`
        if (last === paintKey) return
        last = paintKey
        paintFootageFrame(ctx, video, entry, local)
        setNote('')
        return
      }
      videos.pauseAll()
      const clip = cache.current.peek(entry, source)
      if (!clip || clip === 'error' || renderer === undefined) {
        ctx.clearRect(0, 0, cv.width, cv.height)
        setNote(clip === 'error' ? 'Replay unavailable' : 'Loading replay…')
        playhead?.set(c.frame, null)
        last = null
        return
      }
      const dpr = window.devicePixelRatio || 1
      const width = Math.round(cv.clientWidth * dpr), height = Math.round(cv.clientHeight * dpr)
      if (!width || !height) return
      if (cv.width !== width || cv.height !== height) {
        cv.width = width
        cv.height = height
        last = null
      }
      // a camera path's table repaints when it arrives (the preview draws its camera)
      const paintKey = `${entry.id}:${source}:${entry.impacts?.length ? local : ''}:${entry.cameraPath?.key || ''}`
      if (last === paintKey) {
        playhead?.set(c.frame, paintState.view || null)
        return
      }
      last = paintKey
      try {
        paintTimelineFrame(ctx, renderer, clip, entry, local, paintState, dpr)
        playhead?.set(c.frame, paintState.view || null)
        setNote('')
      } catch (error) {
        ctx.clearRect(0, 0, cv.width, cv.height)
        setNote(error.message)
      }
    }

    request = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(request)
      track.pause()
      videos.pauseAll()
    }
  }, [entries, total, music, audioUrl, renderer, footage, playhead])

  function togglePlayback() {
    const c = clock.current
    if (c.playing) {
      goTo(c.frame)
      audio.current.pause()
    } else {
      c.from = c.frame >= total - 1 ? 0 : c.frame
      c.start = performance.now()
      c.playing = true
      syncAudio(audio.current, music, c.from / FPS, total / FPS, true)
      setPlaying(true)
    }
  }

  return (
    <section className="cv-preview cv-panel" aria-label="Preview">
      <div className="cv-preview-stage">
        <canvas ref={canvas} className="cv-canvas" aria-label="Replay preview" />
        {note && <div className="cv-preview-note">{note}</div>}
        {total > 0 && (() => {
          const current = entries.find((entry) => frame < entry.offset + entry.frames)
          if (!current) return null
          return clipFootage(current, footage[current.id]).url
            ? <span className="cv-preview-tag cv-preview-real">Real footage</span>
            : <span className="cv-preview-tag">Light preview</span>
        })()}
      </div>
      <div className="cv-transport">
        <button type="button" className="cv-play" disabled={!total} onClick={togglePlayback}>
          {playing ? 'Pause' : 'Play'}
        </button>
        <input aria-label="Playhead" type="range" min="0" max={Math.max(0, total - 1)}
               disabled={!total} value={frame} onChange={(e) => goTo(e.target.valueAsNumber)} />
        <output title="Minutes:seconds.frames">{editTime(frame)} / {editTime(total)}</output>
      </div>
      <audio ref={audio} src={audioUrl || undefined} preload="auto" />
    </section>
  )
}
