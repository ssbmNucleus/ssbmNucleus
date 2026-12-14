import test from 'node:test'
import assert from 'node:assert/strict'
import { finalRenderView } from './finalRenderJob.js'

test('a reopened render follows the latest render and ignores Watch or other jobs', () => {
  const render = { id: 'r', kind: 'combo_video_render', status: 'running', params: { clip_total: 3 }, extra: { clip_done: 2 } }
  const view = finalRenderView([{ kind: 'replay_watch', status: 'done' }, render,
    { kind: 'combo_video_render', status: 'done', result: { output: 'old.mp4' } }])
  assert.equal(view.job, render); assert.equal(view.busy, true); assert.equal(view.done, false)
  assert.equal(finalRenderView([]).job, null)
})

test('starting hides a previous success or error until the start request settles', () => {
  for (const status of ['done', 'failed', 'interrupted']) {
    const view = finalRenderView([{ kind: 'combo_video_render', status, error: 'old' }], true)
    assert.equal(view.busy, true); assert.equal(view.done, false); assert.equal(view.failed, null)
  }
})

test('every terminal render releases busy, exposes its outcome, and keeps the output in result', () => {
  const saved = { id: 'mine', kind: 'combo_video_render', status: 'done', result: { output: 'final.mp4' } }
  const done = finalRenderView([saved], false, saved.id)
  assert.equal(done.busy, false); assert.equal(done.done, true); assert.equal(done.job.result.output, 'final.mp4')
  assert.equal(finalRenderView([saved]).job, null)
  for (const [status, error] of [['failed', 'disk full'], ['interrupted', 'Nucleus closed'], ['cancelled', 'Cancelled.']]) {
    const view = finalRenderView([{ id: 'mine', kind: 'combo_video_render', status, error }], false, 'mine')
    assert.equal(view.busy, false); assert.equal(view.done, false); assert.equal(view.failed, error)
  }
})
