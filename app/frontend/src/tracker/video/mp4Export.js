/** Render the Watch Lite timeline at 60 fps and encode it with WebCodecs.
 * Clips with an up-to-date real render (`footage`: clip id -> its URL) are
 * drawn from that footage, frame by frame, instead of the light drawing. */
import { Muxer, ArrayBufferTarget } from 'mp4-muxer'
import { createFootage } from './footage'
import { clipFootage } from './clipRenders'
import { createBundleCache } from './liteBundleCache'
import { paintFootageFrame, paintTimelineFrame, timelineRenderer } from './paintTimeline'
import { FPS, rawLocal, sourceFrame } from './timeline'

const W = 1280
const H = 720
const CODECS = [
  { codec: 'avc1.4d0028', kind: 'avc' },
  { codec: 'avc1.424028', kind: 'avc' },
  { codec: 'vp09.00.40.08', kind: 'vp9' },
]
const encodeSettings = { width: W, height: H, framerate: FPS, bitrate: 12_000_000 }

export function mp4ExportSupported() {
  return typeof window !== 'undefined' && 'VideoEncoder' in window
}

async function pickCodec() {
  for (const candidate of CODECS) {
    try {
      const { supported } = await VideoEncoder.isConfigSupported({
        ...encodeSettings, codec: candidate.codec,
      })
      if (supported) return candidate
    } catch { /* Try the next codec. */ }
  }
  throw new Error('No supported video codec')
}

export async function renderLiteMp4({ layout, footage = {}, onProgress }) {
  if (!mp4ExportSupported()) throw new Error('Video encoding is unavailable')
  const chosen = await pickCodec()
  const renderer = await timelineRenderer()
  const cache = createBundleCache()
  const real = createFootage()
  const muxer = new Muxer({
    target: new ArrayBufferTarget(),
    video: { codec: chosen.kind, width: W, height: H },
    fastStart: 'in-memory',
  })
  let encodeError = null
  const encoder = new VideoEncoder({
    output: (chunk, meta) => muxer.addVideoChunk(chunk, meta),
    error: (error) => { encodeError = error },
  })
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  const state = {}
  const { entries, total } = layout
  try {
    encoder.configure({ ...encodeSettings, codec: chosen.codec })
    for (const entry of entries) {
      const { url, atSpeed } = clipFootage(entry, footage[entry.id])
      for (let local = 0; local < entry.frames; local++) {
        if (encodeError) throw encodeError
        const i = entry.offset + local
        if (url) {
          paintFootageFrame(ctx, await real.seek(url, atSpeed ? local : rawLocal(entry, local)), entry, local)
        } else {
          paintTimelineFrame(ctx, renderer, await cache.get(entry, sourceFrame(entry, local)), entry, local, state)
        }
        const timestamp = Math.round(i * 1e6 / FPS)
        const frame = new VideoFrame(canvas, {
          timestamp, duration: Math.round((i + 1) * 1e6 / FPS) - timestamp,
        })
        try {
          encoder.encode(frame, { keyFrame: local === 0 || i % (FPS * 2) === 0 })
        } finally {
          frame.close()
        }
        if (i % 20 === 0) onProgress?.({ pct: Math.round(i / total * 100), phase: 'encode' })
        if (encoder.encodeQueueSize > 30) await encoder.flush()
      }
    }
    onProgress?.({ pct: 100, phase: 'finalize' })
    await encoder.flush()
    if (encodeError) throw encodeError
    muxer.finalize()
  } finally {
    if (encoder.state !== 'closed') encoder.close()
    real.dispose()
  }
  return { blob: new Blob([muxer.target.buffer], { type: 'video/mp4' }), codecKind: chosen.kind }
}
