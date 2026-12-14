/**
 * effects.js — a clip's impact effects (backend combo_video/effects.py, the same numbers): on each impact (its
 * last hit and biggest others, from the clip-render status' `impacts`) a zoom punch, a white flash and a shake,
 * as the Pichu video's fx() did. `strong` is those strengths, `subtle` half, `off` none. The final render draws
 * them with ffmpeg; the preview and the quick export approximate them on the canvas (zoom about the centre, the
 * shake kept inside the zoomed picture, a white wash for the flash), which is close but not pixel-identical.
 */
import { freezeFrames } from './camera.js'
import { videoLocal } from './timeline.js'

const INTENSITY = { off: 0, subtle: 0.5, strong: 1 }
const LIFE = 40
const ZOOM = 0.085, ZOOM_DECAY = 5
const FLASH = 0.55, FLASH_DECAY = 2.6, FLASH_MAX = 0.85
const SHAKE = 14, SHAKE_SWING = 1.9
const UNFREEZE = 0.6
const GOLDEN = 2.399963229728653

const angle = (frame) => ((frame * GOLDEN) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI)
const round3 = (x) => Math.round(x * 1000) / 1000

/** A laid-out clip's impacts on its own video clock: [[video frame, strength, angle]]. */
export function impactEvents(entry, impacts, intensity) {
  const scale = INTENSITY[intensity] || 0
  if (!scale || !impacts?.length) return []
  const out = []
  for (const { frame, strength } of impacts) {
    if (frame >= entry.start_frame && frame <= entry.end_frame) {
      out.push([videoLocal(entry, frame), round3(strength * scale), angle(frame)])
    }
  }
  const at = entry.freezeAt
  if (freezeFrames(entry.camera) && Number.isInteger(at) && at >= entry.start_frame && at < entry.end_frame) {
    out.push([videoLocal(entry, at + 1), round3(UNFREEZE * scale), angle(at + 1)])
  }
  return out.sort((a, b) => a[0] - b[0])
}

/** { zoom, flash, x, y } on video frame `local` of the clip (shake in pixels of a 960x720 picture). */
export function effectAt(events, local) {
  let zoom = 1, flash = 0, x = 0, y = 0
  for (const [frame, strength, ang] of events || []) {
    const dt = local - frame
    if (dt < 0 || dt >= LIFE) continue
    zoom += ZOOM * strength * Math.exp(-dt / ZOOM_DECAY)
    flash += FLASH * strength * Math.exp(-dt / FLASH_DECAY)
    const swing = SHAKE * strength * Math.exp(-dt / ZOOM_DECAY) * Math.cos(dt * SHAKE_SWING)
    x += swing * Math.cos(ang)
    y += swing * Math.sin(ang)
  }
  return { zoom, flash: Math.min(FLASH_MAX, flash), x, y }
}

/** Draw `draw(x, y, w, h)` (the picture filling the rect) with the effect: zoomed about the centre and shaken
 * inside the zoomed picture, then washed white for the flash. */
export function withEffect(ctx, rect, fx, draw) {
  const [left, top, width, height] = rect
  if (!fx || (fx.zoom === 1 && !fx.flash)) {
    draw(left, top, width, height)
    return
  }
  const w = width * fx.zoom, h = height * fx.zoom
  const scale = width / 960
  const room = (w - width) / 2, roomY = (h - height) / 2
  const dx = Math.max(-room, Math.min(room, fx.x * scale)), dy = Math.max(-roomY, Math.min(roomY, fx.y * scale))
  ctx.save()
  ctx.beginPath()
  ctx.rect(left, top, width, height)
  ctx.clip()
  draw(left - room - dx, top - roomY - dy, w, h)
  if (fx.flash > 0.005) {
    ctx.fillStyle = `rgba(255, 255, 255, ${fx.flash})`
    ctx.fillRect(left, top, width, height)
  }
  ctx.restore()
}
