import { deriveBundle, parseSlp } from '../../../app/frontend/src/tracker/replays/liteDeriver/index.js'
import { isSlpz, unpackSlpz } from '../../../app/frontend/src/tracker/replays/slpz.js'

export { isSlpz }

// The worker and main-thread fallback share one parse. Conversions are in
// true frames inside the bundle. Only cloud combo links need the row map.
export function deriveClip(bytes) {
  const parsed = parseSlp(bytes)
  const bundle = deriveBundle(parsed)
  return { bundle, rowFids: parsed.rowFids, firstFrame: parsed.firstFrame }
}

/** deriveClip for a stored game: a .slpz is unpacked here, off the UI thread. */
export async function deriveStored(bytes) {
  return deriveClip(isSlpz(bytes) ? await unpackSlpz(bytes) : bytes)
}

if (typeof WorkerGlobalScope !== 'undefined' && globalThis instanceof WorkerGlobalScope) {
  globalThis.onmessage = async ({ data }) => {
    try {
      const result = await deriveStored(data)
      globalThis.postMessage(result, [result.rowFids.buffer])
    } catch (error) {
      globalThis.postMessage({ error: error.message || String(error) })
    }
  }
}
