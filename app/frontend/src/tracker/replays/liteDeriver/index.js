import { parseSlp } from './slpParse.js'
import { deriveBundle } from './deriveBundle.js'
import { frameWindow } from './window.js'

export { parseSlp, parseHeaderOnly, SlpError } from './slpParse.js'
export { deriveBundle } from './deriveBundle.js'
export { windowBundle, frameWindow, MAX_CLIP_FRAMES } from './window.js'

export function deriveFromSlp(bytes, { start, end, pad = 45, includeConversions = true } = {}) {
  const parsed = parseSlp(bytes)
  // Omitted bounds mean a whole game, without the clip length cap.
  const bounds = start == null && end == null ? {} : frameWindow(parsed, start, end, pad)
  return deriveBundle(parsed, { ...bounds, includeConversions })
}
