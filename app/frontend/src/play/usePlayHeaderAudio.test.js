import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deferred, flush, hookHarness, loadModule } from '../../../../tests/frontend/hookHarness.mjs'

function setup(t) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const harness = hookHarness()
  t.after(() => harness.unmount())
  const window = new EventTarget()
  const audio = { volume: 6, music: 100, music_muted: 0 }
  const calls = []
  const writes = []
  const api = {
    async get(path) {
      calls.push(['GET', path])
      return { ...audio }
    },
    patch(path, changes) {
      calls.push(['PATCH', path, changes])
      const result = deferred()
      writes.push(result)
      return result.promise
    },
  }
  const { usePlayHeaderAudio } = loadModule(new URL('./usePlayHeaderAudio.js', import.meta.url),
    { react: harness.react, '../shared/transport/api': { api } }, { window })
  const render = () => harness.render(() => usePlayHeaderAudio(true))
  render()
  return { audio, calls, writes, render, focus: () => window.dispatchEvent(new Event('focus')) }
}

const path = '/api/play/audio'
const busy = () => Object.assign(new Error('The game is saving. Try again.'), { status: 409 })

test('focus refreshes the game’s saved audio and the Music switch keeps its level', async t => {
  const { audio, calls, writes, render, focus } = setup(t)
  await flush()
  audio.volume = 54
  audio.music = 78
  focus()
  await flush()
  assert.deepEqual(render().audio, audio)
  render().toggleMusic()
  await flush()
  assert.deepEqual(calls.at(-1), ['PATCH', path, { music_muted: 1 }])
  writes[0].resolve({ ...audio, music_muted: 1 })
  await flush()
  assert.equal(render().audio.music_muted, 1)
  assert.equal(render().audio.music, 78)
})

test('focus waits for a volume draft, its save, and the end of the drag', async t => {
  const { audio, calls, writes, render, focus } = setup(t)
  await flush()
  const bar = render()
  bar.beginVolumeDrag()
  bar.changeVolume(65)
  focus()
  t.mock.timers.tick(199)
  await flush()
  assert.deepEqual(calls, [['GET', path]])
  assert.equal(render().audio.volume, 65)

  t.mock.timers.tick(1)
  await flush()
  assert.deepEqual(calls.at(-1), ['PATCH', path, { volume: 65 }])
  focus()
  assert.equal(calls.length, 2)
  writes[0].resolve({ volume: 65, music_muted: 0 })
  await flush()
  audio.volume = 23
  assert.equal(calls.length, 2)
  assert.equal(render().audio.volume, 65)

  render().endVolumeDrag()
  await flush()
  assert.deepEqual(calls.slice(2), [['GET', path]])
  assert.equal(render().audio.volume, 23)
})

for (const succeeds of [true, false]) {
  test(`a busy write retries once and focus waits for the ${succeeds ? 'successful' : 'failed'} retry`, async t => {
    const { audio, calls, writes, render, focus } = setup(t)
    await flush()
    render().toggleMusic()
    await flush()
    writes[0].reject(busy())
    focus()
    await flush()
    t.mock.timers.tick(149)
    await flush()
    const patch = ['PATCH', path, { music_muted: 1 }]
    assert.deepEqual(calls, [['GET', path], patch])
    assert.equal(render().audio.music_muted, 1)

    t.mock.timers.tick(1)
    await flush()
    assert.deepEqual(calls.slice(2), [patch])
    if (succeeds) {
      audio.music_muted = 1
      writes[1].resolve({ ...audio })
    } else {
      writes[1].reject(busy())
    }
    await flush()
    assert.deepEqual(calls.slice(3), [['GET', path]])
    assert.equal(render().audio.music_muted, Number(succeeds))
    focus()
    t.mock.timers.tick(1000)
    await flush()
    assert.equal(writes.length, 2)
    assert.equal(render().message, succeeds ? '' : 'The game is saving. Try again.')
  })
}

test('a newer queued save clears an older retry error after it succeeds', async t => {
  const { audio, writes, render } = setup(t)
  await flush()
  render().changeVolume(30)
  render().endVolumeDrag()
  await flush()
  writes[0].reject(busy())
  await flush()

  render().changeVolume(45)
  render().endVolumeDrag()
  t.mock.timers.tick(150)
  await flush()
  writes[1].reject(busy())
  await flush()
  assert.equal(render().message, 'The game is saving. Try again.')
  assert.equal(writes.length, 3)

  audio.volume = 45
  writes[2].resolve({ ...audio })
  await flush()
  assert.equal(render().message, '')
  assert.equal(render().audio.volume, 45)
})

test('a save warning keeps the confirmed volume and needs no retry', async t => {
  const { audio, writes, render } = setup(t)
  await flush()
  render().changeVolume(62)
  render().endVolumeDrag()
  await flush()

  const warning = "Your change was saved. Closing the project's game may restore the earlier value."
  writes[0].resolve({ ...audio, volume: 62, warning })
  t.mock.timers.tick(1000)
  await flush()
  assert.equal(writes.length, 1)
  assert.equal(render().audio.volume, 62)
  assert.equal(render().message, warning)
})
