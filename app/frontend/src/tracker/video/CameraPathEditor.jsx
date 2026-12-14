import { useEffect, useRef, useState } from 'react'
import {
  PATH_LIMITS, keyframeFollows, keyframeFromCamera, keyframeFromView, movedKeyframe, pathCameraAt, withKeyframe,
  withKeyframeValue, withoutKeyframe,
} from './camera'
import { usePlayhead } from './playhead'
import { sourceFrame, videoLocal } from './timeline'

const CONTROLS = [
  ['x', 'Pan ←→', (v) => `${Math.round(v)}`],
  ['y', 'Pan ↑↓', (v) => `${Math.round(v)}`],
  ['distance', 'Distance', (v) => `${Math.round(v)}`],
  ['yaw', 'Orbit', (v) => `${Math.round(v)}°`],
  ['pitch', 'Height', (v) => `${Math.round(v)}°`],
  ['fov', 'Field of view', (v) => `${Math.round(v)}°`],
]

/** The replay frame under the preview's playhead when it is on this clip, else null. */
function playheadFrame(entry, frame) {
  const local = frame - entry.offset
  return local >= 0 && local < entry.frames ? sourceFrame(entry, local) : null
}

/**
 * A Path camera's keyframes on the selected clip (camera.js, backend camera_path.py): a strip over the clip's trim
 * with a marker per keyframe and the playhead, Add / Delete / Frame the fighters, and the selected keyframe's frame
 * and camera. Selecting a keyframe moves the preview there; a marker drags (or arrow keys) to another frame.
 * `entry` is the laid-out clip (its `cameraPath` table, offset and frames); `onSeek` takes a video frame.
 */
export default function CameraPathEditor({ entry, camera, onCamera, playhead, onSeek }) {
  const { frame: videoFrame, view } = usePlayhead(playhead)
  const keyframes = camera.keyframes
  const start = entry.start_frame, end = entry.end_frame
  const span = Math.max(1, end - start)
  const [selected, setSelected] = useState(keyframes[0]?.frame ?? null)
  const [drag, setDrag] = useState(null)
  const dragged = useRef(false)
  const track = useRef(null)
  // another clip: select its first keyframe
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setSelected(keyframes[0]?.frame ?? null) }, [entry.id])

  const here = playheadFrame(entry, videoFrame)
  const current = keyframes.find((k) => k.frame === selected) || null
  const inside = keyframes.filter((k) => k.frame >= start && k.frame <= end)
  const outside = keyframes.length - inside.length
  const at = (frame) => `${(100 * (Math.max(start, Math.min(end, frame)) - start)) / span}%`
  const seekTo = (frame) => {
    if (frame >= start && frame <= end) onSeek(entry.offset + videoLocal(entry, frame))
  }
  const select = (frame) => { setSelected(frame); seekTo(frame) }
  const move = (from, to) => {
    const target = Math.max(start, Math.min(end, to))
    if (target === from || keyframes.some((k) => k.frame === target)) return     // another keyframe is there
    onCamera(movedKeyframe(camera, from, target))
    select(target)
  }
  const frameAtPointer = (event) => {
    const box = track.current.getBoundingClientRect()
    return Math.round(start + Math.max(0, Math.min(1, (event.clientX - box.left) / Math.max(1, box.width))) * span)
  }

  function add() {
    if (here == null) return
    if (keyframes.some((k) => k.frame === here)) { select(here); return }
    // What the path shows there now: adding a keyframe never moves the camera.
    const row = pathCameraAt(entry.cameraPath, here)
    const nearest = keyframes.reduce((a, b) => (Math.abs(b.frame - here) < Math.abs(a.frame - here) ? b : a))
    onCamera(withKeyframe(camera, row ? keyframeFromCamera(here, row) : { ...nearest, frame: here }))
    setSelected(here)
  }

  function remove(frame) {
    const i = keyframes.findIndex((k) => k.frame === frame)
    if (i < 0 || keyframes.length < 2) return
    onCamera(withoutKeyframe(camera, frame))
    select((keyframes[i + 1] || keyframes[i - 1]).frame)
  }

  const canFrame = current && here === current.frame && view
  // A fit or a followed fighter (set by an AI over MCP): show the camera the path has there, from its table.
  const solvedRow = current && keyframeFollows(current) ? pathCameraAt(entry.cameraPath, current.frame) : null
  const fromTable = solvedRow ? keyframeFromCamera(current.frame, solvedRow) : null
  const numberOf = (key) => (typeof current[key] === 'number' ? current[key]
    : fromTable ? fromTable[key] : PATH_LIMITS[key].def)
  const followNote = !current ? null : current.fit
    ? `Frames ${current.fit === 'both' ? 'both fighters' : current.fit === 'me' ? 'the player' : 'the opponent'} `
      + `(fill ${Math.round(100 * current.fill)}%): pan and distance are solved from the replay; moving them ends the fit.`
    : ['x', 'y'].filter((k) => typeof current[k] === 'string').map((k) => `${k} follows ${current[k]}`).join(', ')
  return (
    <div className="cv-path" aria-label="Camera path">
      <p className="cv-look-note">
        Scrub the preview to a moment, then <strong>Add keyframe</strong> and set the camera. It flies smoothly through
        every keyframe and holds before the first and after the last. The light preview shows the path&apos;s pan and
        zoom; render this clip to see the angle.
      </p>
      <div ref={track} className="cv-path-track" role="group" aria-label="Keyframes on this clip"
           onClick={(e) => { if (e.target === track.current) seekTo(frameAtPointer(e)) }}>
        {here != null && <span className="cv-path-playhead" style={{ left: at(here) }} aria-hidden="true" />}
        {inside.map((k) => {
          const shown = drag?.from === k.frame ? drag.to : k.frame
          return (
            <button key={k.frame} type="button" className="cv-path-key" style={{ left: at(shown) }}
                    aria-pressed={k.frame === selected} aria-label={`Keyframe at frame ${k.frame}`}
                    title={`Frame ${k.frame}: drag or use the arrow keys to move it`}
                    onClick={() => {
                      if (dragged.current) dragged.current = false        // the end of a drag, not a click
                      else select(k.frame)
                    }}
                    onPointerDown={(e) => {
                      dragged.current = false
                      e.currentTarget.setPointerCapture(e.pointerId)
                      setDrag({ from: k.frame, to: k.frame, x: e.clientX })
                    }}
                    onPointerMove={(e) => {
                      if (drag?.from === k.frame && Math.abs(e.clientX - drag.x) > 2) {
                        setDrag({ ...drag, to: frameAtPointer(e) })
                      }
                    }}
                    onPointerUp={() => {
                      if (drag?.from === k.frame && drag.to !== k.frame) {
                        dragged.current = true
                        move(k.frame, drag.to)
                      }
                      setDrag(null)
                    }}
                    onPointerCancel={() => setDrag(null)}
                    onKeyDown={(e) => {
                      const step = e.shiftKey ? 10 : 1
                      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
                        e.preventDefault()
                        move(k.frame, k.frame + (e.key === 'ArrowLeft' ? -step : step))
                      } else if (e.key === 'Delete' || e.key === 'Backspace') {
                        e.preventDefault()
                        remove(k.frame)
                      }
                    }} />
          )
        })}
      </div>
      <div className="cv-action-row">
        <button type="button" className="cv-button" disabled={here == null} onClick={add}
                title={here == null ? 'Move the preview\'s playhead onto this clip first'
                  : `Add a keyframe at frame ${here}`}>
          Add keyframe
        </button>
        <button type="button" className="cv-button" disabled={!current || keyframes.length < 2}
                onClick={() => remove(current.frame)}
                title={keyframes.length < 2 ? 'A path keeps at least one keyframe' : 'Delete the selected keyframe'}>
          Delete keyframe
        </button>
        <button type="button" className="cv-button" disabled={!canFrame}
                onClick={() => onCamera(withKeyframe(camera, keyframeFromView(current.frame, view, current)))}
                title={canFrame ? 'Aim and zoom this keyframe like the light preview\'s own camera, on both fighters'
                  : 'Select a keyframe with the preview on its frame (light preview)'}>
          Frame the fighters
        </button>
        <small className="cv-muted">
          {keyframes.length} keyframe{keyframes.length === 1 ? '' : 's'}
          {outside ? ` · ${outside} outside the trim (they still shape the path)` : ''}
        </small>
      </div>
      {current && (
        <div className="cv-camera-framing cv-path-keyframe" aria-label="Selected keyframe">
          <strong>Keyframe at frame{' '}
            <input type="number" aria-label="Keyframe frame" key={`${entry.id}:${current.frame}`}
                   min={start} max={end} defaultValue={current.frame}
                   onBlur={(e) => {
                     if (Number.isInteger(e.target.valueAsNumber)) move(current.frame, e.target.valueAsNumber)
                     e.target.value = current.frame
                   }}
                   onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
          </strong>
          {followNote && <small className="cv-muted">{followNote}</small>}
          {CONTROLS.map(([key, label, show]) => {
            const { min, max, step } = PATH_LIMITS[key]
            return (
              <label key={key}>
                <span>{label}</span>
                <input type="range" min={min} max={max} step={step} value={numberOf(key)}
                       aria-label={`Keyframe ${label}`}
                       onChange={(e) => onCamera(withKeyframe(camera,
                         withKeyframeValue(current, key, e.target.valueAsNumber)))}
                />
                <output>{typeof current[key] === 'string' ? current[key] : show(numberOf(key))}</output>
              </label>
            )
          })}
        </div>
      )}
    </div>
  )
}
