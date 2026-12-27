// Synthetic bytes only. The writer here follows the format's own description
// (github.com/AlexanderHarrison/slpz, Readme.md) and Node's zstd, so neither
// half of the reader is checked against itself.
import test from 'node:test'
import assert from 'node:assert/strict'
import { zstdCompressSync, gzipSync, constants } from 'node:zlib'
import { isSlpz, unpackSlpz } from './slpz.js'

const ascii = (s) => Uint8Array.from(Buffer.from(s, 'latin1'))
const u32 = (...n) => { const b = Buffer.alloc(4 * n.length); n.forEach((v, i) => b.writeUInt32BE(v, i * 4)); return b }

function wrap(table, start, meta, block, { unpacked = block.length, version = 0, level = 3 } = {}) {
  const at = [24, 24 + table.length, 24 + table.length + start.length, 24 + table.length + start.length + meta.length]
  const packed = zstdCompressSync(block, { params: { [constants.ZSTD_c_compressionLevel]: level } })
  return new Uint8Array(Buffer.concat([u32(version, ...at, unpacked), table, start, meta, packed]))
}

const TABLE = Buffer.from([0x35, 13, 0x36, 0, 1, 0x40, 0, 4, 0x41, 0, 3, 0x42, 0, 2])
const START = ascii('\x36!'), META = ascii('meta')

/** A replay of `n` events and the same thing as slpz sections. */
function game(n) {
  const sizes = { 0x40: 4, 0x41: 3, 0x42: 2 }, order = [], rows = { 0x40: [], 0x41: [], 0x42: [] }, stream = []
  for (let i = 0; i < n; i++) {
    const cmd = 0x40 + (i * 7 % 5 % 3), row = Array.from({ length: sizes[cmd] }, (_, k) => (i * 31 + k * i) & 255)
    order.push(cmd); rows[cmd].push(row); stream.push(cmd, ...row)
  }
  const columns = [0x40, 0x41, 0x42].flatMap((cmd) => Array.from({ length: sizes[cmd] }, (_, k) => rows[cmd].map((r) => r[k])).flat())
  const raw = Buffer.concat([TABLE, START, Buffer.from(stream)])
  return {
    slp: new Uint8Array(Buffer.concat([ascii('{U\x03raw[$U#l'), u32(raw.length), raw, META])),
    block: Buffer.concat([u32(n), Buffer.from(order), Buffer.from(columns)]),
  }
}

test("the readme's own example unpacks", async () => {
  const block = Buffer.concat([u32(5), Buffer.from([0x40, 0x41, 0x40, 0x42, 0x41]), ascii('AABBCCDDEEFFGGHI')])
  const raw = Buffer.concat([TABLE, START, ascii('\x40ABCD\x41EFG\x40ABCD\x42HI\x41EFG')])
  assert.deepEqual(Buffer.from(await unpackSlpz(wrap(TABLE, START, META, block))),
    Buffer.concat([ascii('{U\x03raw[$U#l'), u32(raw.length), raw, META]))
})

for (const level of [1, 3, 9, 19, 22]) {
  test(`every event comes back in place at zstd level ${level}, also from inside a larger buffer`, async () => {
    const { slp, block } = game(20000)
    const packed = wrap(TABLE, START, META, block, { level })
    assert.deepEqual(await unpackSlpz(packed), slp)
    const inside = new Uint8Array(packed.length + 13)
    inside.set(packed, 7)
    assert.deepEqual(await unpackSlpz(inside.subarray(7, 7 + packed.length)), slp)
  })
}

test('only .slpz bytes are taken for .slpz', () => {
  const { slp, block } = game(3)
  assert.equal(isSlpz(wrap(TABLE, START, META, block)), true)
  for (const other of [slp, gzipSync(slp), ascii('{"meta":{"n":1},"frames":{}}'), new Uint8Array(0),
    new Uint8Array(40), wrap(TABLE, START, META, block, { version: 1 }), wrap(TABLE, START, META, block).subarray(0, 23)]) {
    assert.equal(isSlpz(other), false)
  }
})

test('a file cut off anywhere is refused', async () => {
  const good = wrap(TABLE, START, META, game(200).block)
  for (let end = 0; end < good.length; end++) await assert.rejects(unpackSlpz(good.slice(0, end)), /damaged replay/)
})

test('sections, sizes and counts that lie are refused', async () => {
  const { block } = game(50), good = wrap(TABLE, START, META, block)
  const field = (i, v) => { const b = good.slice(); new DataView(b.buffer).setUint32(i * 4, v); return b }
  const edit = (change) => { const b = Buffer.from(block); change(b); return wrap(TABLE, START, META, b) }
  const cases = {
    'start before table': field(2, 24), 'metadata before start': field(3, 25), 'events before metadata': field(4, 30),
    'events past the end': field(4, good.length + 1), 'no events': field(5, 0), 'size one short': field(5, block.length - 1),
    'size one over': field(5, block.length + 1), 'size past the limit': field(5, 0xffffffff),
    'just past the limit': field(5, 256 * 1024 * 1024), 'no payload table': wrap(Buffer.from([0x34, 1]), START, META, block),
    'table longer than its section': wrap(Buffer.from([0x35, 200, 0x36, 0, 1]), START, META, block),
    'more events than the block': edit((b) => b.writeUInt32BE(5_000_000)), 'too many events': edit((b) => b.writeUInt32BE(0xffffffff)),
    'unknown command': edit((b) => { b[4] = 0x99 }), 'commands do not fit': edit((b) => { b[4] = b[4] === 0x40 ? 0x41 : 0x40 }),
    'gzip inside': new Uint8Array(Buffer.concat([good.subarray(0, 24 + TABLE.length + 6), gzipSync(block)])),
  }
  for (const [name, bytes] of Object.entries(cases)) await assert.rejects(unpackSlpz(bytes), /damaged replay/, name)
})

test('a small file that unpacks to far more than it says is stopped at what it says', async () => {
  const bomb = wrap(TABLE, START, META, Buffer.alloc(200 * 1024 * 1024), { unpacked: 5000 })
  assert.ok(bomb.length < 100_000)
  const before = process.memoryUsage().rss
  await assert.rejects(unpackSlpz(bomb), /damaged replay/)
  assert.ok(process.memoryUsage().rss - before < 64 * 1024 * 1024)
})

test('flipped bytes never throw anything but a damaged replay, or change its length', async () => {
  const { slp, block } = game(2000), good = wrap(TABLE, START, META, block)
  for (let i = 24; i < good.length; i += 7) {
    const bad = good.slice()
    bad[i] ^= 0x55
    const out = await unpackSlpz(bad).catch((e) => { assert.match(e.message, /damaged replay/); return null })
    if (out) assert.equal(out.length, slp.length)
  }
  assert.deepEqual(await unpackSlpz(good), slp)       // and the decoder is still fit for use
})
