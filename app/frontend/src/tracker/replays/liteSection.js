// A chosen section of a Watch Lite clip, for exporting part of a game. The
// section is two frame rows {a, b} (either may be unset while picking);
// helpers here keep it ordered and in range, loop playback inside it, and
// name and label the export. Pure: no DOM.

export const NO_SECTION = Object.freeze({ a: null, b: null })

// Set one edge at the playhead. An edge set past the other one clears the
// other, so the user picks it again rather than getting a section they did
// not mean.
export function setSectionEdge(sel, edge, idx) {
  const cur = sel || NO_SECTION
  if (edge === 'a') return { a: idx, b: cur.b != null && cur.b <= idx ? null : cur.b }
  return { a: cur.a != null && cur.a >= idx ? null : cur.a, b: idx }
}

// A drag on the timeline, either direction.
export function sectionFromDrag(from, to) {
  return { a: Math.min(from, to), b: Math.max(from, to) }
}

// The usable section, clamped to the clip's n rows: {a, b} with a < b, or
// null when an edge is missing or it is under two frames.
export function sectionRange(sel, n) {
  if (!sel || sel.a == null || sel.b == null || !(n > 1)) return null
  const a = Math.max(0, Math.min(n - 1, Math.min(sel.a, sel.b)))
  const b = Math.max(0, Math.min(n - 1, Math.max(sel.a, sel.b)))
  return b > a ? { a, b } : null
}

// Playback steps `pos` by `frames`; inside a section it loops back to the
// start instead of running past the end. Outside one it wraps the clip.
export function advance(pos, frames, n, range) {
  const next = pos + frames
  if (range && pos >= range.a && pos < range.b + 1 && next >= range.b + 1) return range.a
  return next % n
}

// Frames between GIF frames: about 30 fps, wider for long stretches so the
// encode stays bounded (~900 frames).
export function gifStride(len) {
  return Math.max(len > 900 ? 3 : 2, Math.ceil(len / 900))
}

// m:ss.s game time of a frame row (tenths floored, so 59.97 s is 0:59.9,
// never 0:60.0).
export function rowClock(idx, startFrame) {
  const tenths = Math.floor(Math.max(0, startFrame + idx) / 6)
  const s = tenths % 600
  return `${Math.floor(tenths / 600)}:${String(Math.floor(s / 10)).padStart(2, '0')}.${s % 10}`
}

export function sectionLabel(range, startFrame) {
  const secs = ((range.b - range.a + 1) / 60).toFixed(1)
  return `${rowClock(range.a, startFrame)} – ${rowClock(range.b, startFrame)} · ${secs} s`
}

// clip title + the section's game time, e.g. Fox_vs_Marth_0m52s-1m00s.gif
export function gifFileName(title, range, startFrame) {
  const base = (title || 'clip').replace(/[^\w-]+/g, '_')
  if (!range) return `${base}.gif`
  const stamp = (idx) => {
    const sec = Math.floor(Math.max(0, startFrame + idx) / 60)
    return `${Math.floor(sec / 60)}m${String(sec % 60).padStart(2, '0')}s`
  }
  return `${base}_${stamp(range.a)}-${stamp(range.b)}.gif`
}
