import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import LookRows, { lookName } from '../lib/LookRows'
import {
  CAMERA_LIMITS, CAMERA_MODES, FREEZE_FRAMES, cameraSettings, cameraSummary, isTracked, keyframeFromView, modeLabel,
  withFraming, withFreeze, withMode,
} from './camera'
import CameraPathEditor from './CameraPathEditor'
import { badgeLabel, formatBytes, slowMotionControl, staleReason } from './clipRenders'
import { clipPick, overrideCount, setClipPick } from './looks'
import {
  CUT_AFTER, EFFECTS, SPEED_MAX, SPEED_MIN, clipSpeed, editTime, FIRST_FRAME, previewDraws, sourceFrame,
  transitionLabel, TRANSITIONS, videoLocal,
} from './timeline'

const VANILLA = '__vanilla__'

function TrimControl({ clip, edge, label, onTrim, onSeek }) {
  const value = clip[edge]
  return (
    <div className="cv-trim-edge">
      <label>{label}
        <input type="range" aria-label={`Trim ${label.toLowerCase()}`}
               min={FIRST_FRAME} max={clip.source_end} value={value}
               onFocus={() => onSeek(clip.id, edge)} onPointerDown={() => onSeek(clip.id, edge)}
               onChange={(e) => onTrim(clip.id, edge, e.target.valueAsNumber)} />
      </label>
      <input type="number" aria-label={`${label} frame`} key={`${clip.id}:${value}`}
             min={FIRST_FRAME} max={clip.source_end} defaultValue={value}
             onFocus={() => onSeek(clip.id, edge)}
             onBlur={(e) => {
               if (Number.isInteger(e.target.valueAsNumber)) onTrim(clip.id, edge, e.target.valueAsNumber)
               e.target.value = Math.max(
                 edge === 'start_frame' ? FIRST_FRAME : clip.start_frame,
                 Math.min(edge === 'start_frame' ? clip.end_frame : clip.source_end,
                   Number.isInteger(e.target.valueAsNumber) ? e.target.valueAsNumber : value))
             }}
             onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
    </div>
  )
}

/** One clip's real footage: what it is now and what can be done about it. */
function Footage({ state, saved, onRender, onCancel, onDelete, onDismiss }) {
  const render = (label) => (
    <button type="button" className="cv-button cv-render-clip" onClick={onRender}
            title={saved ? 'Record this clip with its current settings'
              : 'Saves the project, then records this clip'}>{label}</button>
  )
  const remove = (
    <button type="button" className="cv-button" onClick={onDelete}
            title="Delete this clip's real render from disk">Delete render</button>
  )
  let line, actions
  switch (state.kind) {
    case 'rendering':
      line = <><progress max="100" value={state.pct} aria-label="Render progress" /> Rendering {state.pct}%</>
      actions = <button type="button" className="cv-button" onClick={() => onCancel(state.job)}>Cancel</button>
      break
    case 'queued':
      line = 'Queued: waits for the render ahead of it.'
      actions = <button type="button" className="cv-button" onClick={() => onCancel(state.job)}>Cancel</button>
      break
    case 'rendered':
      line = <>Real footage plays in the preview · {formatBytes(state.bytes)}</>
      actions = state.fallback ? <>{render('Try again')}{remove}</> : remove
      break
    case 'stale':
      line = <>Stale: {staleReason(state.changed)} The preview shows the light version.</>
      actions = <>{render('Render again')}{remove}</>
      break
    case 'failed':
      line = <>Failed: {state.reason}</>
      actions = <>{render('Try again')}
        <button type="button" className="cv-button" onClick={onDismiss}
                title="Hide this failure; the clip shows its footage state again">Dismiss</button>
        {state.url && remove}</>
      break
    case 'missing':
      line = state.reason
      break
    case 'checking':
      line = 'Checking…'
      break
    default:
      line = 'Light preview. Render it to see the real game, with skins.'
      actions = render('Render this clip')
  }
  return (
    <div className={`cv-footage cv-footage-${state.kind}`} aria-label="Real render">
      <div className="cv-inspector-title"><strong>Real render</strong></div>
      <p>{line}</p>
      {state.fallback && <p role="status">{state.fallback}</p>}
      {actions && <div className="cv-action-row">{actions}</div>}
    </div>
  )
}

const CAMERA_CONTROLS = [
  ['zoom', 'Zoom', (v) => `×${v.toFixed(2)}`],
  ['yaw', 'Orbit', (v) => `${Math.round(v)}°`],
  ['lift', 'Height', (v) => `${Math.round(v)}`],
  ['pan_x', 'Pan ←→', (v) => `${Math.round(v)}`],
  ['pan_y', 'Pan ↑↓', (v) => `${Math.round(v)}`],
]

/** A clip's camera for real renders: the project's camera style (Render for
 * real), the game's own, a fixed framing of it, a move eased across the clip
 * (combo_video/camera.py), a path through keyframes (camera_path.py), or a
 * tracked preset planned from the fighters' positions, with an optional freeze
 * on the last hit (tracked.py). `clip` is the laid-out clip. */
function ClipCamera({ clip, cameraStyle, onCamera, playhead, onSeek }) {
  const own = cameraSettings(clip.camera)
  const cam = own || (clip.camera && !Array.isArray(clip.camera) ? clip.camera : null)
  const mode = cam?.mode || ''
  const framed = mode === 'fixed' || mode === 'move'
  const preset = CAMERA_MODES.find((m) => m.value === mode)
  // A new path starts with a keyframe of what the preview shows: at the playhead when it is on this clip.
  const pathSeed = () => {
    const { frame, view } = playhead?.get() || {}
    const local = frame - clip.offset
    const on = local >= 0 && local < clip.frames
    return keyframeFromView(on ? sourceFrame(clip, local) : clip.start_frame, on ? view : null)
  }
  const framing = (which) => (
    <div className="cv-camera-framing" key={which}>
      {mode === 'move' && <strong>{which === 'start' ? 'Start' : 'End'}</strong>}
      {CAMERA_CONTROLS.map(([key, label, show]) => {
        const { min, max, step } = CAMERA_LIMITS[key]
        const value = cam[which][key]
        return (
          <label key={key}>
            <span>{label}</span>
            <input type="range" min={min} max={max} step={step} value={value}
                   aria-label={`${mode === 'move' ? `${which} ` : ''}${label}`}
                   onChange={(e) => onCamera(clip.id, withFraming(cam, which, key, e.target.valueAsNumber))} />
            <output>{show(value)}</output>
          </label>
        )
      })}
    </div>
  )
  return (
    <div className="cv-clip-camera" aria-label="Clip camera">
      <div className="cv-inspector-title">
        <strong>Camera for real renders</strong>
        <select aria-label="Camera" value={mode}
                onChange={(e) => onCamera(clip.id, withMode(cam, e.target.value,
                  e.target.value === 'path' ? pathSeed() : null))}>
          <option value="">Project style ({modeLabel(cameraStyle || 'game')})</option>
          {CAMERA_MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
        </select>
      </div>
      {framed && (
        <>
          <p className="cv-look-note">
            The light preview shows zoom and pan only. Render this clip to see the real angle.
          </p>
          <div className={`cv-camera-grid cv-camera-${mode}`}>
            {framing('start')}
            {mode === 'move' && framing('end')}
          </div>
        </>
      )}
      {mode === 'path' && own && (
        <CameraPathEditor entry={clip} camera={own} playhead={playhead} onSeek={onSeek}
                          onCamera={(next) => onCamera(clip.id, next)} />
      )}
      {isTracked(cam) && (
        <>
          <p className="cv-look-note">{preset?.hint}</p>
          <label className="cv-camera-freeze">
            <input type="checkbox" checked={!!cam.freeze}
                   onChange={(e) => onCamera(clip.id, withFreeze(cam, e.target.checked))} />
            <span>Freeze on the last hit</span>
          </label>
          <p className="cv-look-note">
            {cam.freeze ? `Holds the last hit for ${FREEZE_FRAMES} frames while the camera swings around it: the clip is ${(FREEZE_FRAMES / 60).toFixed(2)} s longer. ` : ''}
            The light preview cannot show this camera; render the clip to see it. Like a fixed framing or a move,
            it records in a Dolphin run of its own that plays the replay from its start, so a clip late in a long
            game takes longer to render.
          </p>
        </>
      )}
      {!mode && (
        <p className="cv-look-note">
          Uses the project&apos;s camera style (Render for real). Pick a camera to give this clip its own:
          a fixed framing or move of the game&apos;s camera, a path through keyframes you place, or a tracked preset
          that follows the fighters.
        </p>
      )}
    </div>
  )
}

const effectsLabel = (value) => EFFECTS.find(([key]) => key === value)?.[1] || 'Off'

/** A clip's speed, its end after the last hit and its impact effects. Speed and
 * effects need no new Dolphin recording: the final render applies them to the
 * footage it has (combo_video/effects.py). */
function ClipTiming({ clip, projectEffects, slowMotion, onRecorder, onSpeed, onCutAfterHit, onCutAll, onCutOff, onEffects }) {
  const speed = clipSpeed(clip)
  const cut = clip.cut_after_hit
  const [after, setAfter] = useState(cut ?? CUT_AFTER.def)
  useEffect(() => { setAfter(cut ?? CUT_AFTER.def) }, [clip.id, cut])
  const frames = (value) => Math.max(CUT_AFTER.min, Math.min(CUT_AFTER.max, Math.round(Number(value) || CUT_AFTER.def)))
  return (
    <div className="cv-clip-timing" aria-label="Clip speed and effects">
      <div className="cv-inspector-title"><strong>Speed and impact</strong></div>
      <label className="cv-speed">
        <span>Speed</span>
        <input type="range" min={SPEED_MIN} max={SPEED_MAX} step="0.05" value={speed} aria-label="Clip speed"
               onChange={(e) => onSpeed(clip.id, e.target.valueAsNumber)} />
        <output>×{speed.toFixed(2)}</output>
        <button type="button" className="cv-link" disabled={speed === 1} onClick={() => onSpeed(clip.id, 1)}
                title="Play the clip as it was played">1×</button>
      </label>
      {slowMotion && (
        <div className="cv-real-slow-motion">
          <label>
            <input type="checkbox" checked={slowMotion.checked} disabled={!!slowMotion.reason}
                   aria-describedby={slowMotion.reason ? 'cv-real-slow-motion-reason' : undefined}
                   onChange={(e) => onRecorder(clip.id, e.target.checked)} />
            Real slow motion (Nucleus Unlocked)
          </label>
          {slowMotion.reason && <p id="cv-real-slow-motion-reason" className="cv-look-note">{slowMotion.reason}</p>}
        </div>
      )}
      {((speed < 1 && (!slowMotion?.checked || slowMotion.reason)) || clip.warp) && (
        <p className="cv-look-note">
          {speed < 1 && (!slowMotion?.checked || slowMotion.reason)
            ? 'Dolphin repeats frames in slow motion. The freeze on the last hit plays at 1×. ' : ''}
          {clip.warp ? 'Synced to the beat: its speed is nudged between hits so they land on beats.' : ''}
        </p>
      )}
      <div className="cv-cut-after">
        <label>
          <input type="checkbox" checked={cut != null}
                 onChange={(e) => (e.target.checked ? onCutAfterHit(clip.id, after) : onCutOff(clip.id))} />
          <span>End</span>
        </label>
        <input type="number" min={CUT_AFTER.min} max={CUT_AFTER.max} value={after}
               aria-label="Frames after the last hit"
               onChange={(e) => setAfter(e.target.value)}
               onBlur={(e) => {
                 const value = frames(e.target.value)
                 setAfter(value)
                 if (cut != null && value !== cut) onCutAfterHit(clip.id, value)
               }}
               onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
        <span>frames after the last hit</span>
        <button type="button" className="cv-button" onClick={() => onCutAll(frames(after))}
                title="End every clip this many frames after its own last hit">Apply to all clips</button>
      </div>
      <label className="cv-effects">Impact effects
        <select value={clip.effects || ''} aria-label="Impact effects"
                onChange={(e) => onEffects(clip.id, e.target.value || null)}>
          <option value="">Project ({effectsLabel(projectEffects)})</option>
          {EFFECTS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <p className="cv-look-note">
        A zoom punch, flash and shake on the clip&apos;s biggest hits (the kill hits hardest). The preview draws
        them roughly; Render for real draws them exactly.
      </p>
    </div>
  )
}

/** The camera on a timeline clip's label. */
function cameraSummaryShort(camera) {
  const cam = cameraSettings(camera)
  if (cam?.mode === 'move') return 'Camera move'
  if (cam?.mode === 'fixed') return 'Framed'
  return cameraSummary(camera)
}

/** Where a path clip's keyframes sit on its timeline button (0-100 %), those inside its trim. */
function keyMarks(entry) {
  const cam = cameraSettings(entry.camera)
  if (cam?.mode !== 'path') return []
  return cam.keyframes.filter((k) => k.frame >= entry.start_frame && k.frame <= entry.end_frame)
    .map((k) => [k.frame, (100 * videoLocal(entry, k.frame)) / Math.max(1, entry.frames - 1)])
}

const optionsCache = new Map()

/** A clip's skins and stage skin for real renders: the Combos tab's pickers,
 * each starting at the project's default. */
function ClipLook({ clip, projectLook, onLook, onProjectSkins }) {
  const gameId = clip.game_id
  const [options, setOptions] = useState(() => optionsCache.get(gameId) || null)
  useEffect(() => {
    let mounted = true
    if (optionsCache.has(gameId)) {
      setOptions(optionsCache.get(gameId))
      return undefined
    }
    setOptions(null)
    api.post('/api/nucleome/watch-mods/playlist-options', {
      clips: [{ game_id: gameId, start_frame: clip.start_frame, end_frame: clip.end_frame }],
    }).then((answer) => {
      optionsCache.set(gameId, answer)
      if (mounted) setOptions(answer)
    }).catch(() => { if (mounted) setOptions({ characters: [], stages: [], error: true }) })
    return () => { mounted = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId])
  const own = overrideCount(clip.look)
  return (
    <div className="cv-clip-look" aria-label="Clip skins">
      <div className="cv-inspector-title">
        <strong>Skins for real renders</strong>
        <button type="button" className="cv-link" onClick={onProjectSkins}>Project skins…</button>
      </div>
      <p className="cv-look-note">
        The light preview draws outlines in port colors and cannot show skins.{' '}
        {own ? `This clip sets ${own} of its own.` : 'This clip uses the project’s skins.'}
      </p>
      {!options ? <p className="cv-muted">Loading skins…</p> : options.error ? (
        <p className="cv-muted">This clip’s replay is unavailable.</p>
      ) : (
        <LookRows
          characters={options.characters}
          stages={options.stages}
          lead={[{ value: VANILLA, label: 'Vanilla', glyph: '–' }]}
          value={(kind, id) => {
            const pick = clipPick(projectLook, clip.look, kind, id)
            return pick.inherited ? '' : pick.value || VANILLA
          }}
          placeholder={(kind, id) => `Project: ${lookName(options, kind, id,
            clipPick(projectLook, undefined, kind, id).value)}`}
          onChange={(kind, id, value) => onLook(clip.id, setClipPick(clip.look, kind, id,
            value === '' ? null : value === VANILLA ? '' : value))}
        />
      )}
    </div>
  )
}

export default function TimelineView({
  layout, selected, onSelect, onMove, onTrim, onTransition, onDuplicate, onRemove, music,
  renders = {}, disk, saved, projectLook, cameraStyle = 'game', onRender, onCancelRender, onDeleteRender, onDismissRender,
  onClipLook, onClipCamera, onProjectSkins, projectEffects = 'off', onProjectEffects, onSpeed, onEffects,
  onCutAfterHit, onCutAll, onCutOff, unlockedAvailable, onRecorder, playhead, onSeek,
}) {
  const drag = useRef(null)
  const [drop, setDrop] = useState(null)
  const { entries, total } = layout
  const index = entries.findIndex((entry) => entry.id === selected)
  const current = entries[index]
  const rendered = entries.filter((entry) => renders[entry.id]?.kind === 'rendered').length

  return (
    <section className="cv-timeline cv-panel" aria-label="Timeline">
      <div className="cv-section-head">
        <h2>Timeline</h2>
        {entries.length > 0 && (
          <span className="cv-render-disk"
                title={disk ? `All clip renders on this computer: ${formatBytes(disk.cache_bytes)}` : undefined}>
            {rendered} of {entries.length} clips rendered{disk?.project_bytes ? ` · ${formatBytes(disk.project_bytes)} on disk` : ''}
          </span>
        )}
        <label className="cv-project-effects" title="Impact effects for every clip that sets none of its own">
          Impact effects
          <select value={projectEffects} aria-label="Project impact effects"
                  onChange={(e) => onProjectEffects(e.target.value)}>
            {EFFECTS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <span className="cv-duration" title="Minutes:seconds.frames">
          {editTime(total)} <span>· {total} frames</span>
        </span>
      </div>
      <div className="cv-tracks">
        <div className="cv-lane">
          <span className="cv-lane-label">Video</span>
          <div className="cv-track cv-clips">
            {entries.length ? entries.map((entry, i) => (
              <button type="button" aria-pressed={entry.id === selected} key={entry.id} draggable
                      className={`cv-clip ${drop === entry.id ? 'cv-drop' : ''}`}
                      style={{ '--clip-weight': entry.frames }}
                      onClick={() => onSelect(entry.id)}
                      onDragStart={(e) => {
                        drag.current = entry.id
                        e.dataTransfer.effectAllowed = 'move'
                        e.dataTransfer.setData('text/plain', entry.id)
                      }}
                      onDragOver={(e) => {
                        if (!drag.current) return
                        e.preventDefault()
                        e.dataTransfer.dropEffect = 'move'
                        setDrop(entry.id)
                      }}
                      onDragLeave={() => setDrop(null)}
                      onDragEnd={() => { drag.current = null; setDrop(null) }}
                      onDrop={(e) => {
                        e.preventDefault()
                        if (drag.current) onMove(drag.current, i)
                        drag.current = null
                        setDrop(null)
                      }}>
                <span>{i + 1}. {entry.name}</span>
                <small>{editTime(entry.frames)}{clipSpeed(entry) !== 1 ? ` · ×${clipSpeed(entry)}` : ''}
                  {entry.warp ? ' · ♪' : ''}{i > 0 && entry.transition !== 'cut' ? ` · ${transitionLabel(entry)}` : ''}
                  {cameraSettings(entry.camera) && cameraSettings(entry.camera).mode !== 'game'
                    ? ` · ${cameraSummaryShort(entry.camera)}` : ''}</small>
                {keyMarks(entry).length > 0 && (
                  <span className="cv-clip-keys" aria-label={`${keyMarks(entry).length} camera keyframes`}>
                    {keyMarks(entry).map(([frame, left]) => (
                      <i key={frame} style={{ left: `${left}%` }} title={`Camera keyframe at frame ${frame}`} />
                    ))}
                  </span>
                )}
                {renders[entry.id] && (
                  <em className={`cv-badge cv-badge-${renders[entry.id].kind}`}
                      title={renders[entry.id].kind === 'failed' ? renders[entry.id].reason
                        : renders[entry.id].kind === 'stale' ? staleReason(renders[entry.id].changed)
                          : renders[entry.id].fallback}>
                    {badgeLabel(renders[entry.id])}
                  </em>
                )}
              </button>
            )) : <p className="cv-muted">Add clips from your bin to start the timeline.</p>}
          </div>
        </div>
        <div className="cv-lane">
          <span className="cv-lane-label">Music</span>
          {music}
        </div>
      </div>
      {current && (
        <div className="cv-inspector" aria-label="Selected clip">
          <div className="cv-trim">
            <div className="cv-inspector-title">
              <strong>Trim · {current.name}</strong>
              <small>Replay frames {FIRST_FRAME} to {current.source_end}</small>
            </div>
            <TrimControl clip={current} edge="start_frame" label="In" onTrim={onTrim} onSeek={onSelect} />
            <TrimControl clip={current} edge="end_frame" label="Out" onTrim={onTrim} onSeek={onSelect} />
          </div>
          <div className="cv-clip-actions">
            <label>Transition
              <select value={current.transition} disabled={index === 0}
                      onChange={(e) => onTransition(current.id, e.target.value)}>
                {TRANSITIONS.map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
                {current.transition === 'custom' && <option value="custom" disabled>{transitionLabel(current)}</option>}
              </select>
            </label>
            {index > 0 && !previewDraws(current) && (
              <small className="cv-muted" title={current.transition_expr || undefined}>
                The preview shows a cut here; the exports draw it.
              </small>
            )}
            <div className="cv-action-row">
              <button type="button" className="cv-button cv-icon" aria-label="Move clip earlier" title="Move earlier"
                      disabled={index === 0} onClick={() => onMove(current.id, index - 1)}>←</button>
              <button type="button" className="cv-button cv-icon" aria-label="Move clip later" title="Move later"
                      disabled={index === entries.length - 1} onClick={() => onMove(current.id, index + 1)}>→</button>
              <button type="button" className="cv-button" onClick={() => onDuplicate(current.id)}>Duplicate</button>
              <button type="button" className="cv-button" onClick={() => onRemove(current.id)}>Remove clip</button>
            </div>
          </div>
          <ClipTiming clip={current} projectEffects={projectEffects} onSpeed={onSpeed} onEffects={onEffects}
                      slowMotion={slowMotionControl(current, unlockedAvailable, renders[current.id])} onRecorder={onRecorder}
                      onCutAfterHit={onCutAfterHit} onCutAll={onCutAll} onCutOff={onCutOff} />
          <div className="cv-inspector-col">
            <Footage state={renders[current.id] || { kind: 'checking' }} saved={saved}
                     onRender={() => onRender(current.id)} onCancel={onCancelRender}
                     onDelete={() => onDeleteRender(current.id)}
                     onDismiss={() => onDismissRender(current.id)} />
            <ClipCamera clip={current} cameraStyle={cameraStyle} onCamera={onClipCamera} playhead={playhead}
                        onSeek={onSeek} />
          </div>
          <ClipLook key={current.id} clip={current} projectLook={projectLook}
                    onLook={onClipLook} onProjectSkins={onProjectSkins} />
        </div>
      )}
    </section>
  )
}
