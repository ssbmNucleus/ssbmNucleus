import { deriveBundle, parseSlp } from '../../../app/frontend/src/tracker/replays/liteDeriver/index.js'

// The worker and main-thread fallback share one parse. Conversions are in
// true frames inside the bundle. Only cloud combo links need the row map.
export function deriveClip(bytes) {
  const parsed = parseSlp(bytes)
  const bundle = deriveBundle(parsed)
  return { bundle, rowFids: parsed.rowFids, firstFrame: parsed.firstFrame }
}

if (typeof WorkerGlobalScope !== 'undefined' && globalThis instanceof WorkerGlobalScope) {
  globalThis.onmessage = ({ data }) => {
    try {
      const result = deriveClip(data)
      globalThis.postMessage(result, [result.rowFids.buffer])
    } catch (error) {
      globalThis.postMessage({ error: error.message || String(error) })
    }
  }
}
