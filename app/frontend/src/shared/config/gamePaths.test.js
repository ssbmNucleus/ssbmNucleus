import assert from 'node:assert/strict'
import test from 'node:test'
import { deferred, flush, loadModule } from '../../../../../tests/frontend/hookHarness.mjs'

const ISO = '/settings/vanilla-iso'
const SLIPPI = '/settings/slippi-path'

function fixture(records = {}, legacy = {}) {
  const storage = new Map(Object.entries(legacy))
  const changes = [], writes = []
  const window = new EventTarget()
  const paths = loadModule(new URL('./gamePaths.js', import.meta.url), {
    react: {}, '../transport/api': { api: {
      get: async url => ({ ...records[url] }),
      post: (url, body) => {
        const reply = deferred()
        writes.push({ url, body, ...reply })
        return reply.promise
      },
      delete: async url => { writes.push({ url, clear: true }); return {} },
    } },
  }, {
    localStorage: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value),
      removeItem: key => storage.delete(key) },
    window,
  })
  window.addEventListener(paths.GAME_PATHS_EVENT, () => changes.push([paths.readIsoPath(), paths.readSlippiPath()]))
  return { ...paths, changes, writes, storage, window }
}

test('the backend resolves legacy settings and both browser values remain recoverable', async () => {
  const f = fixture({},
    { vanilla_iso_path: 'older.iso', slippi_dolphin_path: 'legacy netplay' })
  const loaded = f.loadGamePaths()
  await flush()
  assert.deepEqual(f.writes.map(({ url, body }) => [url, body]), [
    [ISO, { legacyPath: 'older.iso' }], [SLIPPI, { legacyPath: 'legacy netplay' }],
  ])
  f.writes[0].resolve({ configured: true, path: 'recorded.iso', alternatePath: 'older.iso' })
  f.writes[1].resolve({ configured: true, path: 'legacy netplay' })
  await loaded
  assert.deepEqual(f.changes, [['recorded.iso', ''], ['recorded.iso', 'legacy netplay']])
  const restored = f.restoreAlternateGamePath('iso')
  await flush()
  assert.deepEqual(f.writes[2].body, { isoPath: 'older.iso' })
  f.writes[2].resolve({ valid: true })
  assert.equal(await restored, true)
  assert.equal(f.readIsoPath(), 'older.iso')
  assert.deepEqual(Object.fromEntries(f.storage),
    { vanilla_iso_path: 'older.iso', slippi_dolphin_path: 'legacy netplay' })
})

test('a failed migration cannot block an explicit save of a valid replacement', async () => {
  const f = fixture({}, { slippi_dolphin_path: 'old netplay' })
  const save = f.saveGamePath('slippi', 'replacement netplay')
  await flush()
  f.writes[0].reject(new Error('Migration failed'))
  await flush()
  assert.deepEqual(f.writes[1].body, { slippiPath: 'replacement netplay' })
  f.writes[1].resolve({ valid: true })
  await save
  assert.equal(f.readSlippiPath(), 'replacement netplay')
  assert.equal(f.storage.get('slippi_dolphin_path'), 'old netplay')
})

test('window focus refreshes both settings and notifies subscribers after another writer saves', async () => {
  const records = { [ISO]: { path: 'old.iso' }, [SLIPPI]: { path: 'old netplay' } }
  const f = fixture(records)
  const stop = f.watchGamePaths()
  await f.loadGamePaths()
  records[ISO] = { path: 'play.iso' }
  records[SLIPPI] = { path: 'mcp netplay' }
  assert.equal(f.readIsoPath(), 'old.iso')
  assert.equal(f.readSlippiPath(), 'old netplay')
  f.window.dispatchEvent(new Event('focus'))
  await f.loadGamePaths()
  assert.deepEqual(f.changes.slice(-2), [['play.iso', 'old netplay'], ['play.iso', 'mcp netplay']])
  stop()
  records[ISO] = { path: 'later.iso' }
  f.window.dispatchEvent(new Event('focus'))
  await f.loadGamePaths()
  assert.equal(f.readIsoPath(), 'play.iso')
})

test('pending writes settle in order and detection cannot overwrite a later clear', async () => {
  const f = fixture({ [SLIPPI]: { configured: true, path: 'old netplay' } })
  await f.loadGamePaths()
  const save = f.saveGamePath('slippi', 'new netplay')
  const clear = f.saveGamePath('slippi', '')
  await flush()
  assert.equal(f.readSlippiPath(), 'old netplay')
  assert.equal(f.writes.length, 1)
  f.writes[0].resolve({ valid: true })
  await Promise.all([save, clear])
  assert.deepEqual(f.changes, [['', 'old netplay'], ['', 'new netplay'], ['', '']])
  assert.equal(await f.saveGamePath('slippi', 'detected netplay', { onlyIfUnset: true }), null)
  assert.equal(f.writes.length, 2)
})
