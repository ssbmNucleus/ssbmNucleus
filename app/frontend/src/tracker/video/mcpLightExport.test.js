import test from 'node:test'
import assert from 'node:assert/strict'
import { runLightExport } from './mcpLightExport.js'
import { layoutTimeline, muxClips, previewDraws, transitionLabel, withTransition } from './timeline.js'

const clip = (id, start_frame, end_frame, extra = {}) => ({
  id, game_id: 1, name: id, start_frame, end_frame, source_end: 900, transition: 'cut', camera: [], ...extra,
})

test('a built-in transition replaces a custom one and drops its expression', () => {
  const custom = clip('b', 0, 59, { transition: 'custom', transition_expr: 'if(gt(X,W*P),B,A)', transition_frames: 30 })
  const wiped = withTransition(custom, 'wipeleft')
  assert.equal(wiped.transition, 'wipeleft')
  assert.equal('transition_expr' in wiped, false)
  assert.equal(wiped.transition_frames, 30)
  assert.equal(transitionLabel(custom), 'Custom (from your AI)')
  assert.equal(previewDraws(custom), false)
  assert.equal(previewDraws(withTransition(custom, 'fade')), true)
})

test('the dip follows transition_frames and the mux gets every clip with its transition', () => {
  const layout = layoutTimeline([clip('a', 0, 99), clip('b', 0, 99, { transition: 'fade', transition_frames: 40 }),
    clip('c', 0, 9, { transition: 'fade' })])
  assert.deepEqual(layout.entries.map((e) => [e.fadeIn, e.fadeOut]), [[0, 20], [20, 12], [4, 0]])
  assert.deepEqual(muxClips(layout).map((c) => [c.frames, c.transition, c.transition_frames]),
    [[100, 'cut', undefined], [100, 'fade', 40], [10, 'fade', undefined]])
})

function fakeApi(project, { claim = true, stopAt = null } = {}) {
  const posts = []
  return {
    posts,
    get: async (url) => {
      assert.equal(url, `/api/nucleome/combo-video/timelines/${project.id}`)
      return project
    },
    post: async (url, body) => {
      posts.push([url, body])
      if (url.endsWith('/clip-renders/status')) return { clips: { b: { state: 'rendered', url: '/real/b.mp4' } } }
      if (url.endsWith('/export/mux')) return { path: 'C:/recordings/x_light.mp4' }
      if (body?.state === 'claim' && !claim) {
        throw Object.assign(new Error('taken'), { data: { stop: true } })
      }
      if (body?.state === 'progress' && stopAt != null && body.pct >= stopAt) return { ok: true, stop: true }
      return { ok: true, stop: false }
    },
  }
}

const project = { id: 7, name: 'Weekend', song_id: 3, version: 2, timeline: {
  entries: [clip('a', 0, 59), clip('b', 0, 59, { transition: 'custom', transition_expr: 'if(gt(X,W*P),B,A)' })],
  music: { offset: 0, volume: 100, fade_out: 0 }, look: {},
} }

test('the window claims the export, draws it with real footage, muxes it with the transitions and hands it back', async () => {
  const api = fakeApi(project)
  let drew = null
  const render = async ({ layout, footage, onProgress }) => {
    drew = { total: layout.total, footage }
    onProgress({ pct: 50, phase: 'encode' })
    return { blob: new Blob(['mp4']), codecKind: 'avc' }
  }
  assert.equal(await runLightExport({ job_id: 'job-1', timeline_id: 7 }, { api, render }), 'done')
  assert.deepEqual(drew, { total: 120, footage: { b: '/real/b.mp4' } })
  const states = api.posts.filter(([url]) => url.includes('/mcp-light/job-1')).map(([, body]) => body.state)
  assert.deepEqual([states[0], states.at(-1)], ['claim', 'done'])
  const mux = api.posts.find(([url]) => url.endsWith('/export/mux'))[1]
  assert.equal(mux.get('frames'), '120')
  assert.equal(mux.get('song_id'), '3')
  assert.deepEqual(JSON.parse(mux.get('clips')).map((c) => c.transition), ['cut', 'custom'])
  assert.equal(api.posts.at(-1)[1].path, 'C:/recordings/x_light.mp4')
})

test('another window has it: nothing is drawn', async () => {
  const api = fakeApi(project, { claim: false })
  let drew = false
  const render = async () => { drew = true }
  assert.equal(await runLightExport({ job_id: 'job-2', timeline_id: 7 }, { api, render }), 'taken')
  assert.equal(drew, false)
})

test('a stop from the backend ends the drawing and sends no file', async () => {
  const api = fakeApi(project, { stopAt: 100 })
  const render = async () => ({ blob: new Blob(['mp4']), codecKind: 'avc' })
  assert.equal(await runLightExport({ job_id: 'job-3', timeline_id: 7 }, { api, render }), 'stopped')
  assert.equal(api.posts.some(([url]) => url.endsWith('/export/mux')), false)
})

test('a failure is reported with its reason', async () => {
  const api = fakeApi(project)
  const render = async () => { throw new Error('No supported video codec') }
  assert.equal(await runLightExport({ job_id: 'job-4', timeline_id: 7 }, { api, render }), 'failed')
  assert.deepEqual(api.posts.at(-1)[1], { state: 'error', error: 'No supported video codec' })
})
