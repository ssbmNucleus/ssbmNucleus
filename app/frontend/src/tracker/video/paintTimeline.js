import { createRenderer } from '../replays/meleeRender'
import {
  getCharmaps, stepCamera, viewFromCam, paintFrame, drawRandall, paintHudCanvas,
} from '../replays/litePaint'
import { clipLiteCamera } from './camera'
import { effectAt, withEffect } from './effects'
import { fadeOpacity, sourceFrame as clipSourceFrame } from './timeline'

export async function timelineRenderer() {
  const charmaps = await getCharmaps().catch(() => null)
  return charmaps ? createRenderer(charmaps) : null
}

export function paintTimelineFrame(ctx, renderer, clip, entry, localFrame, state, dpr = 1) {
  const { bundle, anim } = clip
  const sourceFrame = clipSourceFrame(entry, localFrame)
  const index = sourceFrame - bundle.meta.start_frame
  if (index < 0 || index >= bundle.meta.n) {
    throw new Error(`Frame ${sourceFrame} is unavailable in ${entry.name}`)
  }
  const snap = state.id !== entry.id || sourceFrame < state.frame || sourceFrame > state.frame + 4
  if (snap) state.cam = {}
  state.id = entry.id
  state.frame = sourceFrame

  const { width, height } = ctx.canvas
  stepCamera(state.cam, bundle.frames, index, snap)
  // What the preview's own camera shows (a new path keyframe starts from it).
  state.view = { cx: state.cam.cx, cy: state.cam.cy, sc: state.cam.sc }
  // A clip's own camera, as far as a flat drawing can show it: zoom and pan.
  const cam = clipLiteCamera(state.cam, entry, localFrame, sourceFrame)
  const view = viewFromCam(cam, width / dpr, height / dpr)
  paintFrame(ctx, bundle, anim, renderer, index, view, dpr)
  if (bundle.meta.stage === 8) drawRandall(ctx, sourceFrame, view, dpr)
  paintHudCanvas(ctx, bundle, index, width, height)
  // Impact effects (effects.js), on the whole drawing like the render's on its picture.
  const fx = entry.impacts?.length ? effectAt(entry.impacts, localFrame) : null
  if (fx && (fx.zoom !== 1 || fx.flash)) {
    withEffect(ctx, [0, 0, width, height], fx, (x, y, w, h) => ctx.drawImage(ctx.canvas, 0, 0, width, height, x, y, w, h))
  }

  const opacity = fadeOpacity(entry, localFrame)
  if (opacity > 0) {
    ctx.fillStyle = `rgba(0, 0, 0, ${opacity})`
    ctx.fillRect(0, 0, width, height)
  }
}

/** One frame of a clip's real footage (a <video> showing that frame), fitted
 * inside the canvas like the final render pillarboxes it, with the same fades
 * and its impact effects. */
export function paintFootageFrame(ctx, video, entry, localFrame) {
  const { width, height } = ctx.canvas
  ctx.fillStyle = '#000'
  ctx.fillRect(0, 0, width, height)
  const vw = video.videoWidth || 4, vh = video.videoHeight || 3
  const scale = Math.min(width / vw, height / vh)
  const w = Math.round(vw * scale), h = Math.round(vh * scale)
  const fx = entry.impacts?.length ? effectAt(entry.impacts, localFrame) : null
  withEffect(ctx, [Math.round((width - w) / 2), Math.round((height - h) / 2), w, h], fx,
    (x, y, dw, dh) => ctx.drawImage(video, x, y, dw, dh))
  const opacity = fadeOpacity(entry, localFrame)
  if (opacity > 0) {
    ctx.fillStyle = `rgba(0, 0, 0, ${opacity})`
    ctx.fillRect(0, 0, width, height)
  }
}
