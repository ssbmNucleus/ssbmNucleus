import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate } from 'node:timers/promises'
import { explainAppControl } from '../../shared/lib/appControl.js'
import { recoverFailedDownload } from './downloadQueueRecovery.js'
import { deferred, flush, hookHarness, loadModule } from '../../../../../tests/frontend/hookHarness.mjs'

function websiteQueue() {
  const harness = hookHarness()
  const checked = deferred()
  const requests = []
  const transport = loadModule(new URL('../../shared/transport/api.js', import.meta.url), {
    '../config/config.js': { BACKEND_URL: 'http://127.0.0.1:5000', API_URL: 'http://127.0.0.1:5000/api/mex' },
    './projectGeneration.js': { getProjectGeneration: () => null },
    '../lib/appControl.js': { explainAppControl },
  }, {
    fetch(url, init) {
      const path = new URL(url)
      assert.equal(path.origin, 'http://127.0.0.1:5000')
      requests.push({ path, body: init.body })
      if (path.pathname === '/api/mex/import/website-archive') return checked.promise
      assert.equal(path.pathname, '/api/mex/import/file')
      return Promise.resolve(Response.json({ type: 'effect' }))
    },
  })
  const { useDownloadQueue } = loadModule(new URL('./useDownloadQueue.js', import.meta.url), {
    react: harness.react,
    './downloadQueueRecovery.js': { recoverFailedDownload },
    '../../shared/transport/api': transport,
  }, { console: { error() {} } })
  const render = () => harness.render(useDownloadQueue)
  const download = { url: 'https://ssbmnucleus.net/api/posts/123/export-nucleus/42',
    type: 'effect', effectType: 'Taunt', name: 'Young Link_Default' }
  render().queueDownload(download)
  return { checked, download, requests, render }
}

test('website effects upload the checked archive and preserve the effect tag', async () => {
  const { checked, download, requests, render } = websiteQueue()
  const url = requests[0].path
  assert.equal(url.pathname, '/api/mex/import/website-archive')
  assert.equal(url.searchParams.get('url'), download.url)
  assert.equal(url.searchParams.get('type'), 'effect')
  assert.equal(url.searchParams.get('filename'), `${download.name}.zip`)
  assert.equal(requests.length, 1)
  checked.resolve(new Response('checked zip', { headers: { 'Content-Type': 'application/zip' } }))
  await flush()
  assert.equal(requests[1].path.pathname, '/api/mex/import/file')
  assert.equal(await requests[1].body.get('file').text(), 'checked zip')
  assert.equal(requests[1].body.get('effect_type'), 'Taunt')
  await setImmediate()
  assert.equal(render().phase, 'complete')
})

const websiteRefusals = {
  oversized: 'Mod archive exceeds the website import safety limit. Nothing was imported.',
  unsafe: 'This archive is not safe to extract: the entry "../PlCl.dat" walks up out of the destination folder. '
    + "Nucleus only writes a mod's own files inside its own folder. Re-export it from Nucleus, "
    + 'or ask whoever published it for a clean package.',
}

for (const [reason, error] of Object.entries(websiteRefusals)) {
  test(`website archive rejection displays the reason for an ${reason} archive`, async () => {
    const { checked, requests, render } = websiteQueue()
    checked.resolve(Response.json({ success: false, error }, { status: 400 }))
    await flush()
    assert.equal(requests.length, 1)
    assert.equal(render().phase, 'error')
    assert.equal(render().error, error)
  })
}

const failedState = (overrides = {}) => ({
  phase: 'error',
  recoveryAvailable: true,
  current: { name: 'failed' },
  pending: [{ name: 'next' }, { name: 'last' }],
  ...overrides
})

test('failed queue recovery returns the exact next work for retry, skip, and cancel', () => {
  const failed = { name: 'failed' }
  const pending = [{ name: 'next' }, { name: 'last' }]
  const state = failedState({ current: failed, pending })

  assert.deepEqual(recoverFailedDownload(state, 'retry'), { accepted: true, pending: [failed, ...pending] })
  assert.deepEqual(recoverFailedDownload(state, 'skip'), { accepted: true, pending })
  assert.deepEqual(recoverFailedDownload(state, 'cancel'), { accepted: true, pending: [] })
  assert.deepEqual(pending, [{ name: 'next' }, { name: 'last' }])
})

test('stale and repeated recovery actions cannot alter pending work', () => {
  const pending = [{ name: 'active-next' }]
  assert.deepEqual(
    recoverFailedDownload(failedState({ phase: 'downloading', pending }), 'retry'),
    { accepted: false, pending }
  )
  assert.deepEqual(
    recoverFailedDownload(failedState({ recoveryAvailable: false, pending }), 'skip'),
    { accepted: false, pending }
  )
})

test('last-item recovery remains bounded and invalid actions fail explicitly', () => {
  const state = failedState({ pending: [] })
  assert.deepEqual(recoverFailedDownload(state, 'retry'), {
    accepted: true,
    pending: [state.current]
  })
  assert.deepEqual(recoverFailedDownload(state, 'skip'), { accepted: true, pending: [] })
  assert.throws(() => recoverFailedDownload(state, 'unknown'), /Unknown download recovery action/)
})
