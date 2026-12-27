// Compressed cloud replays: .slpz bytes (github.com/AlexanderHarrison/slpz,
// version 0) back to the .slp they came from. The same rules and limits as the
// app's tracker/store/slpz.py, which writes them; that file describes the format.
//
// Browsers have no zstd in DecompressionStream, so the decoder is the small
// wasm build of the reference library that comes with three.js (40 KB).
import { ZSTDDecoder } from 'three/addons/libs/zstddec.module.js'

const HEADER = [123, 85, 3, 114, 97, 119, 91, 36, 85, 35, 108]  // {U\x03raw[$U#l
const FIELDS = 24                       // version, four section offsets, unpacked size
const MAX_SLP_BYTES = 256 * 1024 * 1024
const MAX_EVENTS = 5_000_000

const damaged = (why) => new Error(`damaged replay (${why})`)

/** Version 0 and a 24-byte header: no .slp, gzip or JSON file starts like this. */
export const isSlpz = (bytes) => bytes.length >= FIELDS && bytes[7] === FIELDS
  && [0, 1, 2, 3, 4, 5, 6].every((i) => bytes[i] === 0)

/** The .slp in a .slpz, byte for byte. Rejects on anything damaged; nothing is
 * unpacked past the size limit, and zstd gets a buffer of the declared size. */
export async function unpackSlpz(bytes) {
  if (!isSlpz(bytes)) throw damaged('not a slpz file')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const [tableAt, startAt, metaAt, eventsAt, unpacked] = [4, 8, 12, 16, 20].map((i) => view.getUint32(i))
  if (!(tableAt + 2 <= startAt && startAt < metaAt && metaAt <= eventsAt && eventsAt <= bytes.length)) {
    throw damaged('cut off')
  }
  if (bytes[tableAt] !== 0x35 || bytes[startAt] !== 0x36) throw damaged('no game start')
  if (unpacked < 4 || unpacked + eventsAt > MAX_SLP_BYTES) throw damaged('bad size')
  const sizes = new Uint16Array(256)
  const tableEnd = tableAt + 1 + bytes[tableAt + 1]
  if (tableEnd > startAt) throw damaged('payload sizes cut off')
  for (let p = tableAt + 2; p + 3 <= tableEnd; p += 3) sizes[bytes[p]] = view.getUint16(p + 1)

  const zstd = new ZSTDDecoder()
  await zstd.init()
  // A failed decode comes back as some other length, never as an exception.
  const block = zstd.decode(bytes.subarray(eventsAt), unpacked)
  if (block.length !== unpacked) throw damaged('events do not decompress')

  const total = new DataView(block.buffer, block.byteOffset).getUint32(0)
  if (total > MAX_EVENTS || 4 + total > unpacked) throw damaged('bad event count')
  const order = block.subarray(4, 4 + total)
  const counts = new Uint32Array(256)
  for (let i = 0; i < total; i++) counts[order[i]]++
  let payloads = 0
  for (let cmd = 0; cmd < 256; cmd++) {
    if (counts[cmd] && !sizes[cmd]) throw damaged('event with no payload size')
    payloads += counts[cmd] * sizes[cmd]
  }
  if (4 + total + payloads !== unpacked) throw damaged('events do not match their sizes')

  const head = HEADER.length + 4, rawLength = metaAt - tableAt + total + payloads
  const out = new Uint8Array(head + rawLength + eventsAt - metaAt)
  out.set(HEADER)
  new DataView(out.buffer).setInt32(HEADER.length, rawLength)
  out.set(bytes.subarray(tableAt, metaAt), head)
  out.set(bytes.subarray(metaAt, eventsAt), head + rawLength)

  // Where each command's events begin, then its payloads column by column.
  const starts = Array.from(counts, (n) => new Uint32Array(n)), seen = new Uint32Array(256)
  let pos = head + metaAt - tableAt
  for (let i = 0; i < total; i++) {
    const cmd = order[i]
    out[pos] = cmd
    starts[cmd][seen[cmd]++] = pos + 1
    pos += 1 + sizes[cmd]
  }
  let from = 4 + total
  for (let cmd = 0; cmd < 256; cmd++) {
    const at = starts[cmd]
    if (!at.length) continue
    for (let i = 0; i < sizes[cmd]; i++) {
      for (let k = 0; k < at.length; k++) out[at[k] + i] = block[from++]
    }
  }
  return out
}
