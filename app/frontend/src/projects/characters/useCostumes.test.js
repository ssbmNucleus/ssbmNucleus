import test from 'node:test'
import assert from 'node:assert/strict'
import { loadModule, hookHarness, deferred, flush } from '../../../../../tests/frontend/hookHarness.mjs'

// useCostumes with its transport stubbed: every api call waits until the test
// answers it, so a test can let the user move to another fighter mid-request.
function fixture() {
  const h = hookHarness(), gets = [], posts = []
  const api = {
    get: path => { const reply = deferred(); gets.push({ path, ...reply }); return reply.promise },
    post: (path, body) => { const reply = deferred(); posts.push({ path, body, ...reply }); return reply.promise },
  }
  const { default: useCostumes } = loadModule(new URL('./useCostumes.js', import.meta.url), {
    react: h.react,
    '../../shared/audio/sounds': { playSound() {} },
    '../../shared/transport/api': { api },
    '../../shared/ui/appDialogs': { appConfirm: async () => true },
    './installedCostumeSelection': {
      installedCostumeKey: (name, index) => `${name}:${index}`, parseInstalledCostumeKey: () => null,
      selectionAfterRemove: selected => selected,
    },
    './useCostumeTeamColors': {
      EMPTY_TEAM: { red: null, blue: null, green: null },
      useCostumeTeamColors: () => ({ setSelectedTeamColor() {}, fetchTeamColors() {} }),
    },
    './useCostumeReorder': { useCostumeReorder: () => ({ syncingOrder: false }) },
  }, {
    window: { addEventListener() {}, removeEventListener() {} },
    setTimeout: () => 0,
    console: { log() {}, error() {}, warn() {} },
    alert() {},
  })
  let props = { fighters: [], storageCostumes: [], selectedFighter: { name: 'Fox' }, onRefresh() {} }
  const render = () => h.render(() => useCostumes(props))
  const select = name => { props = { ...props, selectedFighter: { name } }; return render() }
  const answer = async (path, body) => {
    const call = gets.find(g => g.path === path && !g.answered)
    assert.ok(call, `no pending request for ${path}`)
    call.answered = true
    call.resolve(body)
    await flush()
  }
  return { render, select, answer, gets, posts }
}

// `renders` is the backend's answer to the install's own check (GET /install-portrait).
async function replacing(f, costume, renders = false) {
  f.render()
  await f.answer('/fighters/Fox/costumes', { costumes: ['fox-a'] })
  f.render().beginReplacement('Fox', 0, {})
  await f.answer('/replace-vanilla/Fox/0', { version: 'v1', target: { color: 'Or' } })
  const done = f.render().replaceWithCostume(costume)  // in flight until the test answers it
  await f.answer(`/install-portrait?costumePath=${encodeURIComponent(costume.zipPath)}`, { success: true, renders })
  f.render()
  return { done }   // wrapped: returning the promise itself would wait for it
}

test('a costume list for a fighter no longer on screen is dropped', async () => {
  const f = fixture()
  const { done } = await replacing(f, { zipPath: 'storage/Fox/a.zip', cspUrl: null }, true)
  // The portrait renders for ~20 s; meanwhile the user moves on to Marth.
  f.select('Marth')
  await f.answer('/fighters/Marth/costumes', { costumes: ['marth-a'] })
  assert.deepEqual(f.render().mexCostumes, ['marth-a'])
  f.posts[0].resolve({ success: true }); await flush()
  // The Replace's own refresh of Fox's list lands now, while Marth is shown.
  await f.answer('/fighters/Fox/costumes', { costumes: ['fox-a', 'fox-b'] }); await done
  assert.deepEqual(f.render().mexCostumes, ['marth-a'])
  assert.equal(f.render().loadingFighter, false)
})

test('the refresh still lands while its fighter is on screen', async () => {
  const f = fixture()
  const { done } = await replacing(f, { zipPath: 'storage/Fox/a.zip', cspUrl: '/storage/Fox/a_csp.png' })
  f.posts[0].resolve({ success: true }); await flush()
  await f.answer('/fighters/Fox/costumes', { costumes: ['fox-b'] }); await done
  assert.deepEqual(f.render().mexCostumes, ['fox-b'])
})

test('the bar says a portrait is being made only when the install will render one', async () => {
  // No card picture, but a csp.png in its zip: the install's check says nothing renders.
  const zipped = fixture()
  const { done: doneZipped } = await replacing(zipped, { zipPath: 'storage/Fox/a.zip', cspUrl: null }, false)
  assert.equal(zipped.render().replacementBusy, true)
  assert.equal(zipped.render().replacementRenders, false)
  zipped.posts[0].resolve({ success: true }); await flush()
  await zipped.answer('/fighters/Fox/costumes', { costumes: [] }); await doneZipped

  const bare = fixture()
  const { done: doneBare } = await replacing(bare, { zipPath: 'storage/Fox/b.zip', cspUrl: null }, true)
  assert.equal(bare.render().replacementRenders, true)
  assert.equal(bare.posts[0].body.costumePath, 'storage/Fox/b.zip')
  bare.posts[0].resolve({ success: true }); await flush()
  await bare.answer('/fighters/Fox/costumes', { costumes: [] }); await doneBare
  assert.equal(bare.render().replacementRenders, false)
})
