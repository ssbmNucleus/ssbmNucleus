import { freezeFrames } from './camera.js'
import { impactEvents } from './effects.js'

export const FPS = 60
export const FIRST_FRAME = -123
export const DEFAULT_MUSIC = { offset: 0, volume: 100, fade_out: 0 }
const FADE_FRAMES = 12

// The transition into a clip (backend combo_video/transitions.py). The preview draws cut and fade; the exports
// draw them all (the light export's mux blends the rest). `custom` is an ffmpeg expression only the user's AI
// sets (over MCP); the editor shows it and can replace or remove it.
export const TRANSITIONS = [
  ['cut', 'Cut'], ['fade', 'Fade through black'], ['fadewhite', 'Fade through white'], ['crossfade', 'Crossfade'],
  ['wipeleft', 'Wipe left'], ['wiperight', 'Wipe right'], ['wipeup', 'Wipe up'], ['wipedown', 'Wipe down'],
  ['slideleft', 'Slide left'], ['slideright', 'Slide right'], ['slideup', 'Slide up'], ['slidedown', 'Slide down'],
  ['circleopen', 'Circle open'], ['circleclose', 'Circle close'], ['pixelize', 'Pixelize'],
]
const LABELS = Object.fromEntries([...TRANSITIONS, ['custom', 'Custom (from your AI)']])
export const transitionLabel = (clip) => LABELS[clip.transition] || clip.transition
export const previewDraws = (clip) => clip.transition === 'cut' || clip.transition === 'fade'

/** The clip with another transition into it; a built-in drops a custom expression. */
export function withTransition(clip, transition) {
  const { transition_expr: _expr, ...rest } = clip
  return transition === 'custom' ? { ...clip, transition } : { ...rest, transition }
}

/** What the light export's mux needs to blend the transitions the window does not draw. */
export function muxClips(layout) {
  return layout.entries.map(({ frames, transition, transition_frames, transition_expr }) => (
    { frames, transition, transition_frames, transition_expr }))
}

// Speed (backend combo_video/timeline.py, the same arithmetic so every frame agrees): a clip plays its replay
// frames at `speed` (0.25x-2x), in runs nudged further by the beat sync's `warp` ([[replay frame, nudge], ...]).
// Slow motion repeats frames evenly; a freeze's hold always plays at 1x. A clip's footage (`raw`) is its replay
// frames with the hold, as Dolphin records them.
export const SPEED_MIN = 0.25
export const SPEED_MAX = 2
export const CUT_AFTER = { def: 34, min: 10, max: 120 }
export const EFFECTS = [['off', 'Off'], ['subtle', 'Subtle'], ['strong', 'Strong']]

export function clipSpeed(clip) {
  const speed = clip.speed
  return typeof speed === 'number' && speed >= SPEED_MIN && speed <= SPEED_MAX ? speed : 1
}

const outLen = (frames, rate) => Math.max(1, Math.floor(frames / rate + 0.5))

function runs(clip) {
  const start = clip.start_frame, end = clip.end_frame
  const base = clipSpeed(clip)
  const marks = new Map([[start, 1]])
  for (const [frame, nudge] of clip.warp || []) if (frame >= start && frame <= end) marks.set(frame, nudge)
  const keys = [...marks.keys()].sort((a, b) => a - b)
  return keys.map((first, i) => [first, i + 1 < keys.length ? keys[i + 1] - 1 : end, base * marks.get(first)])
}

/** The frames of a clip's footage: replay frames plus its freeze's hold. */
export const rawFrames = (clip) => clip.end_frame - clip.start_frame + 1 + freezeFrames(clip.camera)

/** A clip's length in the video: its replay frames at its speed, plus its freeze on the last hit (camera.js). */
export const clipFrames = (clip) => runs(clip).reduce((sum, [first, last, rate]) =>
  sum + outLen(last - first + 1, rate), 0) + freezeFrames(clip.camera)

const holdAt = (clip, freezeAt) => (Number.isInteger(freezeAt) && freezeAt >= clip.start_frame
  && freezeAt <= clip.end_frame ? freezeAt : clip.end_frame)

/** The clip's video frames as pieces of its footage: [raw from, raw count, video count]. */
export function pieces(clip, freezeAt) {
  const start = clip.start_frame
  const hold = freezeFrames(clip.camera)
  const at = holdAt(clip, freezeAt)
  const out = []
  for (const [first, last, rate] of runs(clip)) {
    const n = last - first + 1, total = outLen(n, rate)
    if (hold && first <= at && at < last) {
      const n1 = at - first + 1
      const o1 = Math.min(total, outLen(n1, rate))
      out.push([first - start, n1, o1], [at - start + 1, hold, hold], [at - start + 1 + hold, n - n1, total - o1])
    } else {
      out.push([first - start + (hold && first > at ? hold : 0), n, total])
      if (hold && last === at) out.push([at - start + 1, hold, hold])
    }
  }
  return out
}

/** The footage frame shown on video frame `local` of a laid-out clip. */
export function rawLocal(entry, local) {
  let at = 0
  for (const [rawFrom, rawCount, count] of pieces(entry, entry.freezeAt)) {
    if (count && local < at + count) return rawFrom + Math.min(rawCount - 1, Math.floor((local - at) * rawCount / count))
    at += count
  }
  return rawFrames(entry) - 1
}

/** The playback rate of the footage at video frame `local` (the preview's <video>). */
export function rateAt(entry, local) {
  let at = 0
  for (const [, rawCount, count] of pieces(entry, entry.freezeAt)) {
    if (count && local < at + count) return rawCount / count
    at += count
  }
  return 1
}

/** The replay frame shown on frame `local` of a laid-out clip: a freeze holds
 * `freezeAt` (the backend finds the last hit; until it answers, the clip's
 * last frame) for its frames. */
export function sourceFrame(entry, local) {
  const raw = rawLocal(entry, local)
  const hold = freezeFrames(entry.camera)
  if (!hold) return entry.start_frame + raw
  const at = holdAt(entry, entry.freezeAt)
  if (raw <= at - entry.start_frame) return entry.start_frame + raw
  return raw <= at - entry.start_frame + hold ? at : entry.start_frame + raw - hold
}

/** The first video frame of the clip showing replay frame `frame` (or a later one). */
export function videoLocal(entry, frame) {
  const hold = freezeFrames(entry.camera)
  const at = holdAt(entry, entry.freezeAt)
  const raw = frame - entry.start_frame + (hold && frame > at ? hold : 0)
  let out = 0
  for (const [rawFrom, rawCount, count] of pieces(entry, entry.freezeAt)) {
    if (raw < rawFrom + rawCount && count) {
      const first = Math.ceil(Math.max(0, raw - rawFrom) * count / rawCount)
      // skipped (faster than 1x) past this piece's last video frame: the next piece shows a later one
      if (first < count) return out + first
    }
    out += count
  }
  return Math.max(0, out - 1)
}

/** The clip at another speed (1 drops the field). */
export function withSpeed(clip, speed) {
  const { speed: _old, ...rest } = clip
  const value = Math.round(Math.min(SPEED_MAX, Math.max(SPEED_MIN, Number(speed))) * 1000) / 1000
  return Number.isFinite(value) && value !== 1 ? { ...rest, speed: value } : rest
}

/** The clip ended `after` replay frames after its last hit (`lastHit`), keeping the option on it. */
export function cutAfterHit(clip, lastHit, after = CUT_AFTER.def) {
  if (!Number.isInteger(lastHit)) return clip
  const { warp: _warp, ...rest } = clip
  const end = Math.max(clip.start_frame, Math.min(clip.source_end ?? lastHit + after, lastHit + after))
  return { ...rest, end_frame: end, cut_after_hit: after }
}

/** The clip with its own impact effects, or the project's (`null`). */
export function withEffects(clip, effects) {
  const { effects: _old, ...rest } = clip
  return effects ? { ...rest, effects } : rest
}

export const clipEffects = (clip, projectEffects) => clip.effects || projectEffects || 'off'
const side = (clip) => Math.floor((clip.transition_frames || 2 * FADE_FRAMES) / 2)
const fadeFrames = (clip, into) => Math.min(side(into), Math.floor((clipFrames(clip) - 1) / 2))

export function newClip(source) {
  return { ...source, id: crypto.randomUUID(), transition: 'cut', camera: [] }
}

export function duplicateClip(entries, id) {
  const index = entries.findIndex((clip) => clip.id === id)
  if (index < 0) return entries
  // The copy keeps the clip's skins and camera: often it is the same moment
  // from another angle.
  return entries.toSpliced(index + 1, 0, { ...entries[index], id: crypto.randomUUID() })
}

export function moveClip(entries, id, target) {
  const from = entries.findIndex((clip) => clip.id === id)
  if (from < 0 || target < 0 || target >= entries.length || from === target) return entries
  return entries.toSpliced(from, 1).toSpliced(target, 0, entries[from])
}

export function trimClip(clip, edge, value) {
  if (!Number.isInteger(value)) return clip
  const low = edge === 'start_frame' ? FIRST_FRAME : clip.start_frame
  const high = edge === 'start_frame' ? clip.end_frame : clip.source_end
  // A hand-set Out replaces the cut after the last hit.
  const { cut_after_hit: _cut, ...rest } = clip
  return { ...(edge === 'end_frame' ? rest : clip), [edge]: Math.max(low, Math.min(high, value)) }
}

/** The clips on the video's clock. `freezeAt` maps a clip id to the replay
 * frame its freeze holds (the clip-render status' `freeze_at`); `impacts` a
 * clip id to the hits its impact effects land on (status `impacts`), drawn
 * at the clip's own or the project's `effects` (effects.js); `paths` a clip id
 * to its camera path's table (useCameraPaths: `cameraPath`, what the preview draws). */
export function layoutTimeline(clips, freezeAt = {}, impacts = {}, projectEffects = 'off', paths = {}) {
  let total = 0
  const entries = clips.map((clip, i) => {
    const frames = clipFrames(clip)
    const held = freezeAt[clip.id]
    const entry = {
      ...clip, offset: total, frames,
      ...(freezeFrames(clip.camera) && Number.isInteger(held)
        ? { freezeAt: Math.max(clip.start_frame, Math.min(clip.end_frame, held)) } : {}),
      fadeIn: i > 0 && clip.transition === 'fade' ? fadeFrames(clip, clip) : 0,
      fadeOut: clips[i + 1]?.transition === 'fade' ? fadeFrames(clip, clips[i + 1]) : 0,
      ...(paths[clip.id] ? { cameraPath: paths[clip.id] } : {}),
    }
    entry.impacts = impactEvents(entry, impacts[clip.id], clipEffects(clip, projectEffects))
    total += frames
    return entry
  })
  return { entries, total }
}

export function fadeOpacity(entry, localFrame) {
  const inOpacity = entry.fadeIn ? 1 - localFrame / entry.fadeIn : 0
  const outOpacity = entry.fadeOut ? 1 - (entry.frames - 1 - localFrame) / entry.fadeOut : 0
  return Math.max(0, inOpacity, outOpacity)
}

export function editTime(frames) {
  const seconds = Math.floor(frames / FPS)
  const minutes = Math.floor(seconds / 60)
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}.${String(frames % FPS).padStart(2, '0')}`
}
