/**
 * watchSeek.js — the plain Watch's seek bar, as numbers. Pure, so
 * `node --test` covers it; WatchSeekBar.jsx draws it.
 *
 * `position` is the backend's answer (tracker/replays/seek.py): Slippi frames
 * `{first, last, frame, seeking, live}`. A replay starts at frame -123 and
 * plays 60 frames a second; `frame` is null until Dolphin reports one.
 */

export const FPS = 60
export const KEY_STEP_FRAMES = 5 * FPS
const UNKNOWN = '–:––'

/** m:ss of `frames` frames (h:mm:ss from an hour). */
export function clock(frames) {
  const seconds = Math.max(0, Math.floor(frames / FPS))
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const ss = String(seconds % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

/** A position the bar can draw: the replay's length is known. */
export function canSeek(position) {
  return !!position && Number.isInteger(position.last) && position.last > position.first
}

/** The frame inside the replay closest to `frame`. */
export function clampFrame(position, frame) {
  return Math.min(position.last, Math.max(position.first, Math.round(frame)))
}

/** The frame at `fraction` (0..1, clamped) of the way through the replay. */
export function frameAt(position, fraction) {
  const f = Math.min(1, Math.max(0, fraction))
  return Math.round(position.first + f * (position.last - position.first))
}

/** What the bar shows. `held` (the frame under a held pointer or arrow key)
 * wins over Dolphin's own frame. */
export function seekView(position, held = null) {
  const seeking = !!position?.seeking
  if (!canSeek(position)) {
    return { ready: false, frame: null, fraction: 0, elapsed: UNKNOWN, total: UNKNOWN, seeking }
  }
  const span = position.last - position.first
  const raw = held ?? position.frame
  const frame = raw == null ? null : clampFrame(position, raw)
  return {
    ready: true,
    frame,
    fraction: frame == null ? 0 : (frame - position.first) / span,
    elapsed: frame == null ? UNKNOWN : clock(frame - position.first),
    total: clock(span),
    seeking,
  }
}

/** The frame an arrow key (or Home/End) moves `from` to, or null for any
 * other key. */
export function keyFrame(position, from, key) {
  const at = from ?? position.first
  switch (key) {
    case 'ArrowLeft': case 'ArrowDown': return clampFrame(position, at - KEY_STEP_FRAMES)
    case 'ArrowRight': case 'ArrowUp': return clampFrame(position, at + KEY_STEP_FRAMES)
    case 'Home': return position.first
    case 'End': return position.last
    default: return null
  }
}
