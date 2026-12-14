/**
 * camera.js — a clip's camera for its real render (backend:
 * combo_video/camera.py, a Gecko hook that reframes the game's own view, and
 * tracked.py, a free camera planned from the fighters' positions).
 *
 * A clip's `camera` is [] (none of its own: the project's camera style),
 * { mode: 'game' } (the game's camera whatever the style),
 * { mode: 'fixed' | 'move', start: framing, end: framing }, where a framing is
 * { zoom, yaw, pan_x, pan_y, lift } relative to the game camera: zoom scales
 * its distance (below 1 is closer), yaw orbits the eye around what it looks at
 * (degrees), pan moves that point, lift raises the eye (stage units); a move
 * eases from start to end over the clip (smoothstep, like the hook);
 * a tracked preset { mode: 'follow' | 'close' | 'sweep' | 'finisher',
 * freeze?: true, port?: 1-4 }: a freeze holds the clip's last hit for
 * FREEZE_FRAMES more frames, so the clip is that much longer;
 * or a path { mode: 'path', keyframes: [{ frame, x, y, distance, yaw, pitch,
 * fov }] } (backend camera_path.py): a free camera at replay frames, the point
 * it looks at (x, y), its distance, orbit and height (degrees) and field of
 * view. The smooth path between keyframes is the backend's (camera_path.table,
 * /camera-path): the preview draws the same table the real render plays.
 */

export const CAMERA_LIMITS = {
  zoom: { min: 0.3, max: 3, step: 0.05, def: 1 },
  yaw: { min: -80, max: 80, step: 1, def: 0 },
  lift: { min: -80, max: 80, step: 1, def: 0 },
  pan_x: { min: -100, max: 100, step: 1, def: 0 },
  pan_y: { min: -100, max: 100, step: 1, def: 0 },
}
export const TRACKED = ['follow', 'close', 'sweep', 'finisher']
export const FREEZE_FRAMES = 80
/** A path keyframe's camera (backend camera_path.LIMITS). */
export const PATH_LIMITS = {
  x: { min: -300, max: 300, step: 1, def: 0 },
  y: { min: -200, max: 300, step: 1, def: 20 },
  distance: { min: 20, max: 500, step: 1, def: 140 },
  yaw: { min: -80, max: 80, step: 1, def: 0 },
  pitch: { min: -30, max: 70, step: 1, def: 8 },
  fov: { min: 10, max: 90, step: 1, def: 34 },
}
export const MAX_KEYFRAMES = 64
/** What a path keyframe's x or y may follow, and what a fit frames (backend camera_path.TARGETS). */
export const TARGETS = ['me', 'opponent', 'both']
const FILL = { min: 0.05, max: 1, def: 0.6 }
const WINDOW_MAX = 600
export const CAMERA_MODES = [
  { value: 'game', label: 'Game camera' },
  { value: 'fixed', label: 'Fixed framing' },
  { value: 'move', label: 'Move' },
  { value: 'path', label: 'Path',
    hint: 'A free camera that flies smoothly through keyframes you place along the clip.' },
  { value: 'follow', label: 'Follow', hint: 'Both fighters in frame, the distance fitted to them every frame.' },
  { value: 'close', label: 'Close on me', hint: 'Like Follow, weighted to the player doing the combo, tighter.' },
  { value: 'sweep', label: 'Sweep', hint: 'Like Follow, with a slow turn around the fighters across the clip.' },
  { value: 'finisher', label: 'Finisher', hint: 'Like Follow, then after the last hit it moves onto the opponent and pulls back.' },
]
/** The project's camera styles (Render for real): the game's camera or a tracked preset. */
export const CAMERA_STYLES = CAMERA_MODES.filter((m) => m.value === 'game' || TRACKED.includes(m.value))
export const isTracked = (camera) => TRACKED.includes(camera?.mode)
export const modeLabel = (mode) => CAMERA_MODES.find((m) => m.value === mode)?.label || 'Game camera'
export const cameraStyle = (value) => (TRACKED.includes(value) ? value : 'game')

export const defaultFraming = () =>
  Object.fromEntries(Object.entries(CAMERA_LIMITS).map(([key, { def }]) => [key, def]))

function clampFraming(value) {
  const out = {}
  for (const [key, { min, max, def }] of Object.entries(CAMERA_LIMITS)) {
    const n = Number(value?.[key])
    out[key] = Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : def
  }
  return out
}

const sameFraming = (a, b) => Object.keys(CAMERA_LIMITS).every((key) => a[key] === b[key])

const round4 = (n) => Math.round(n * 10000) / 10000

/** One keyframe as the backend stores it (camera_path._keyframe): a whole replay frame, its numbers clamped (a
 * missing one is its default); x or y may follow a fighter (TARGETS) instead, and a fit keyframe (the AI's, over
 * MCP) keeps its fit, fill and window, its x, y and distance being the backend's last solve. */
export function cleanKeyframe(value) {
  const out = { frame: value.frame }
  const fit = TARGETS.includes(value?.fit) ? value.fit : null
  for (const [key, { min, max, def }] of Object.entries(PATH_LIMITS)) {
    const n = value?.[key]
    if (!fit && (key === 'x' || key === 'y') && TARGETS.includes(n)) out[key] = n
    else out[key] = round4(typeof n === 'number' && Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : def)
  }
  if (fit) {
    const f = value.fill
    out.fit = fit
    out.fill = round4(typeof f === 'number' && Number.isFinite(f) ? Math.min(FILL.max, Math.max(FILL.min, f)) : FILL.def)
    const w = value.window
    if (Array.isArray(w) && w.length === 2 && w.every(Number.isSafeInteger) && w[0] <= w[1] && w[1] - w[0] <= WINDOW_MAX) {
      out.window = [w[0], w[1]]
    }
  }
  return out
}

/** The keyframe after one of its numbers was set by hand: a hand-set x, y or distance ends a fit (it would solve
 * them again), and a number replaces the fighter that x or y followed. */
export function withKeyframeValue(keyframe, key, value) {
  const { fit, fill, window, ...rest } = keyframe
  const keepsFit = fit && !['x', 'y', 'distance'].includes(key)
  return { ...rest, ...(keepsFit ? { fit, fill, ...(window ? { window } : {}) } : {}), [key]: value }
}

/** True when a keyframe's numbers come from the replay (a fit, or x or y following a fighter). */
export const keyframeFollows = (k) => !!k?.fit || TARGETS.includes(k?.x) || TARGETS.includes(k?.y)

/** Keyframes as stored: sorted by frame, one per frame (the later wins), at most MAX_KEYFRAMES. */
export function cleanKeyframes(list) {
  const byFrame = new Map()
  for (const item of Array.isArray(list) ? list : []) {
    if (item && Number.isSafeInteger(item.frame)) byFrame.set(item.frame, cleanKeyframe(item))
  }
  return [...byFrame.keys()].sort((a, b) => a - b).slice(0, MAX_KEYFRAMES).map((frame) => byFrame.get(frame))
}

/** A clip's own camera as saved (the backend's camera_settings): null when
 * it sets none (the project's style). A fixed camera holds its start framing. */
export function cameraSettings(value) {
  if (!value || Array.isArray(value)) return null
  if (value.mode === 'game') return { mode: 'game' }
  if (value.mode === 'path') {
    const keyframes = cleanKeyframes(value.keyframes)
    return keyframes.length ? { mode: 'path', keyframes } : null
  }
  if (TRACKED.includes(value.mode)) {
    const out = { mode: value.mode }
    if (value.freeze === true) out.freeze = true
    if (Number.isInteger(value.port) && value.port >= 1 && value.port <= 4) out.port = value.port
    return out
  }
  if (!['fixed', 'move'].includes(value.mode)) return null
  const start = clampFraming(value.start)
  const end = value.mode === 'move' ? clampFraming(value.end) : { ...start }
  if (sameFraming(start, defaultFraming()) && sameFraming(end, start)) return null
  return { mode: value.mode, start, end }
}

/** The camera a clip renders with: its own, else the project's style (never
 * with a freeze). null is the game's camera. */
export function effectiveCamera(camera, style) {
  const own = cameraSettings(camera)
  if (!own) return cameraStyle(style) === 'game' ? null : { mode: cameraStyle(style) }
  return own.mode === 'game' ? null : own
}

/** The frames a clip's own freeze adds to it. */
export const freezeFrames = (camera) => (cameraSettings(camera)?.freeze ? FREEZE_FRAMES : 0)

/** The camera with its freeze on the last hit on or off (tracked presets only). */
export function withFreeze(camera, on) {
  const own = cameraSettings(camera)
  if (!isTracked(own)) return camera
  const { freeze: _freeze, ...rest } = own
  return on ? { ...rest, freeze: true } : rest
}

/** The camera after a change of mode: a new move starts and ends where the
 * fixed framing was; a tracked preset keeps the freeze; a new path starts with
 * one keyframe, `seed` (cleanKeyframe); '' is the project's style ([]), 'game'
 * the game's own camera. */
export function withMode(camera, mode, seed = null) {
  if (!mode) return []
  if (mode === 'game') return { mode: 'game' }
  if (mode === 'path') {
    const own = cameraSettings(camera)
    if (own?.mode === 'path') return own
    return { mode: 'path', keyframes: [cleanKeyframe(seed || { frame: 0 })] }
  }
  if (TRACKED.includes(mode)) {
    const own = cameraSettings(camera)
    return { mode, ...(own?.freeze ? { freeze: true } : {}), ...(own?.port ? { port: own.port } : {}) }
  }
  const current = camera && !Array.isArray(camera) && ['fixed', 'move'].includes(camera.mode) ? camera : null
  // A camera picked fresh starts somewhere visibly not the game's own.
  const start = current ? clampFraming(current.start)
    : { ...defaultFraming(), ...(mode === 'fixed' ? { zoom: 0.7 } : {}) }
  const end = mode !== 'move' ? { ...start }
    : current?.mode === 'move' ? clampFraming(current.end) : { ...start, zoom: 0.6, yaw: start.yaw + 20 }
  return { mode, start, end }
}

/** The camera after one control moved: `which` is 'start' or 'end'. */
export function withFraming(camera, which, key, value) {
  const next = withMode(camera, camera?.mode || 'fixed')
  next[which] = clampFraming({ ...next[which], [key]: value })
  if (next.mode === 'fixed') next.end = { ...next.start }
  return next
}

export const ease = (t) => {
  const x = Math.min(1, Math.max(0, t))
  return x * x * (3 - 2 * x)
}

/** The framing on one frame of the clip (`local` of `frames`), or null for
 * the game camera: what the hook applies on that frame. */
export function framingAt(camera, local, frames) {
  const cam = cameraSettings(camera)
  if (!cam || !['fixed', 'move'].includes(cam.mode)) return null
  const u = ease(frames > 1 ? local / (frames - 1) : 0)
  return Object.fromEntries(Object.keys(CAMERA_LIMITS).map((key) =>
    [key, cam.start[key] + (cam.end[key] - cam.start[key]) * u]))
}

/** The light preview's 2D camera with a framing's zoom and pan (it cannot
 * orbit or raise the eye). `cam` is litePaint's {cx, cy, sc}. */
export function framedLiteCamera(cam, framing) {
  if (!framing) return cam
  return { ...cam, cx: cam.cx + framing.pan_x, cy: cam.cy + framing.pan_y, sc: cam.sc / framing.zoom }
}

export function cameraSummary(camera, style) {
  const cam = cameraSettings(camera)
  if (!cam) return cameraStyle(style) === 'game' ? 'Game camera' : `${modeLabel(cameraStyle(style))} (project)`
  if (cam.mode === 'game') return 'Game camera'
  if (cam.mode === 'path') return `Path · ${cam.keyframes.length} keyframe${cam.keyframes.length === 1 ? '' : 's'}`
  if (isTracked(cam)) return `${modeLabel(cam.mode)}${cam.freeze ? ' + freeze' : ''}`
  const f = (x) => `×${x.zoom.toFixed(2)}${x.yaw ? `, ${Math.round(x.yaw)}°` : ''}`
  return cam.mode === 'move' ? `Move ${f(cam.start)} → ${f(cam.end)}` : `Fixed ${f(cam.start)}`
}

// ---------------------------------------------------------------- paths

/** The path with `keyframe` set at its frame (added, or replacing the one there). */
export function withKeyframe(camera, keyframe) {
  const own = cameraSettings(camera)
  const keyframes = own?.mode === 'path' ? own.keyframes.filter((k) => k.frame !== keyframe.frame) : []
  return { mode: 'path', keyframes: cleanKeyframes([...keyframes, keyframe]) }
}

/** The path without its keyframe at `frame`; the last keyframe stays (a path needs one). */
export function withoutKeyframe(camera, frame) {
  const own = cameraSettings(camera)
  if (own?.mode !== 'path' || own.keyframes.length < 2) return own || camera
  return { mode: 'path', keyframes: own.keyframes.filter((k) => k.frame !== frame) }
}

/** The path with its keyframe at `from` moved to `to`, or as it was when another keyframe is there. */
export function movedKeyframe(camera, from, to) {
  const own = cameraSettings(camera)
  const moving = own?.mode === 'path' && own.keyframes.find((k) => k.frame === from)
  if (!moving || !Number.isSafeInteger(to) || own.keyframes.some((k) => k.frame === to)) return own || camera
  const others = own.keyframes.filter((k) => k !== moving)
  return { mode: 'path', keyframes: cleanKeyframes([...others, { ...moving, frame: to }]) }
}

const LITE_HEIGHT = 480          // the light preview's view is 640x480 units of `sc` pixels (litePaint viewFromCam)
const tanHalf = (fov) => Math.tan((fov * Math.PI) / 360)

/** A table row ([eye xyz, interest xyz, fov], /camera-path) as the light preview's 2D camera: centred on what it
 * looks at, as tall as the view at that distance. Like a framing's, it shows pan and zoom, not the angle. */
export function liteViewOfCamera(row) {
  const [ex, ey, ez, ix, iy, iz, fov] = row
  const distance = Math.hypot(ex - ix, ey - iy, ez - iz)
  return { cx: ix, cy: iy, sc: LITE_HEIGHT / (2 * distance * tanHalf(fov)) }
}

/** The keyframe of a table row at `frame`: the numbers that give that camera (camera_path.camera, inverted). */
export function keyframeFromCamera(frame, row) {
  const [ex, ey, ez, ix, iy, iz, fov] = row
  const distance = Math.hypot(ex - ix, ey - iy, ez - iz)
  const deg = 180 / Math.PI
  return cleanKeyframe({ frame, x: ix, y: iy, distance, yaw: Math.atan2(ex - ix, ez - iz) * deg,
    pitch: Math.asin(Math.max(-1, Math.min(1, (ey - iy) / distance))) * deg, fov })
}

/** A keyframe that films what the light preview shows (`view`: its {cx, cy, sc}): aimed at its centre, at the
 * distance that shows its height. Orbit, height and field of view are `base`'s (else the defaults). */
export function keyframeFromView(frame, view, base = {}) {
  const { fit: _fit, fill: _fill, window: _window, ...own } = base     // aimed by hand now: no longer a fit
  const kept = cleanKeyframe({ ...own, frame })
  if (!view || !(view.sc > 0)) return kept
  return cleanKeyframe({ ...kept, x: view.cx, y: view.cy, distance: LITE_HEIGHT / (2 * view.sc * tanHalf(kept.fov)) })
}

/** The row of a table (`{first, cameras}`) on replay frame `frame`, held at its ends. */
export function pathCameraAt(table, frame) {
  if (!table?.cameras?.length) return null
  const i = Math.max(0, Math.min(table.cameras.length - 1, Math.round(frame) - table.first))
  return table.cameras[i]
}

/** The light preview's camera on one frame of a laid-out clip: a path draws its table's camera (`entry.cameraPath`,
 * the backend's), a fixed framing or move reframes the preview's own camera `cam`, anything else is `cam`. */
export function clipLiteCamera(cam, entry, localFrame, replayFrame) {
  if (cameraSettings(entry.camera)?.mode === 'path') {
    const row = pathCameraAt(entry.cameraPath, replayFrame)
    return row ? liteViewOfCamera(row) : cam
  }
  return framedLiteCamera(cam, framingAt(entry.camera, localFrame, entry.frames))
}

/** What a path clip's table is asked for (its keyframes, trim and game: a fit or a followed fighter is read from
 * the replay), or null for any other camera. */
export function pathRequest(entry) {
  const cam = cameraSettings(entry.camera)
  return cam?.mode === 'path' ? JSON.stringify([cam.keyframes, entry.start_frame, entry.end_frame, entry.game_id]) : null
}

/** One path clip's table from the backend (camera_path.table over its trim) -> {key, first, cameras}. */
export async function fetchPathTable(api, key, options = {}) {
  const [keyframes, start, end, gameId] = JSON.parse(key)
  const { first, cameras } = await api.post('/api/nucleome/combo-video/camera-path',
    { camera: { mode: 'path', keyframes }, start_frame: start, end_frame: end, game_id: gameId }, options)
  return { key, first, cameras }
}

/** Every path clip's table, for an export: clip id -> table (a clip whose table fails draws the preview's camera). */
export async function fetchPathTables(api, entries) {
  const out = {}
  await Promise.all(entries.map(async (entry) => {
    const key = pathRequest(entry)
    if (key) out[entry.id] = await fetchPathTable(api, key).catch(() => undefined)
  }))
  return Object.fromEntries(Object.entries(out).filter(([, table]) => table))
}
