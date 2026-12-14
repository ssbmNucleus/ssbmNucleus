import test from 'node:test'
import assert from 'node:assert/strict'
import {
  badgeLabel, clipFootage, clipRenderState, clipSignature, formatBytes, realFootage, reusedCount,
  slowMotionControl, staleReason,
} from './clipRenders.js'

const PROJECT = 4
const look = { characters: { 2: 'fox-blue' }, stages: {} }
const clip = (id, start = 10, end = 70, own) => ({ id, game_id: 7, start_frame: start, end_frame: end, ...(own ? { look: own } : {}) })
const status = (entry, state, extra = {}) => ({ state, key: `k-${entry.id}-${entry.end_frame}`, sig: clipSignature(entry, look), ...extra })
const job = (entry, status, extra = {}) => ({ id: `job-${entry.id}-${status}`, kind: 'combo_video_clip_render', status,
  params: { timeline_id: PROJECT, clip_id: entry.id, key: `k-${entry.id}-${entry.end_frame}` }, ...extra })

test('a clip shows rendering with its percent, queued, or the footage state for its current trim and skins', () => {
  const a = clip('a')
  assert.deepEqual(clipRenderState(a, status(a, 'light'), [], PROJECT, look), { kind: 'light' })
  const running = job(a, 'running', { progress: 0.426 })
  assert.equal(clipRenderState(a, status(a, 'light'), [running], PROJECT, look).pct, 43)
  assert.equal(badgeLabel(clipRenderState(a, status(a, 'light'), [running], PROJECT, look)), 'Rendering 43%')
  const waiting = job(a, 'running', { extra: { queued: true } })
  assert.equal(clipRenderState(a, undefined, [waiting], PROJECT, look).kind, 'queued')
  // another project's job for a clip with the same id is not this clip's
  assert.equal(clipRenderState(a, status(a, 'light'), [{ ...running, params: { ...running.params, timeline_id: 9 } }],
    PROJECT, look).kind, 'light')
  const done = status(a, 'rendered', { url: '/r/a.mp4', bytes: 2048 })
  assert.deepEqual(clipRenderState(a, done, [job(a, 'done')], PROJECT, look),
    { kind: 'rendered', url: '/r/a.mp4', bytes: 2048, key: done.key })
})

test('a status asked for another trim or skin is not trusted until the next one arrives', () => {
  const a = clip('a')
  const rendered = status(a, 'rendered', { url: '/r/a.mp4' })
  const trimmed = clip('a', 10, 90)
  assert.equal(clipRenderState(trimmed, rendered, [], PROJECT, look).kind, 'checking')
  assert.equal(clipRenderState(clip('a', 10, 70, { characters: { 2: '' } }), rendered, [], PROJECT, look).kind, 'checking')
  assert.equal(clipRenderState(a, rendered, [], PROJECT, { characters: {}, stages: {} }).kind, 'checking')
  const stale = { ...status(trimmed, 'stale', { url: '/r/old.mp4', bytes: 10, changed: ['trim'] }) }
  assert.deepEqual(clipRenderState(trimmed, stale, [], PROJECT, look),
    { kind: 'stale', url: '/r/old.mp4', bytes: 10, changed: ['trim'] })
  assert.equal(staleReason(['trim', 'skins']), 'The trim and skins changed since it was rendered.')
})

test('a failed render sticks with its reason, also after the trim or skins changed, until it renders', () => {
  const a = clip('a')
  const failed = status(a, 'failed', { error: 'Dolphin never started dumping', failed_here: true })
  assert.deepEqual(clipRenderState(a, failed, [], PROJECT, look), { kind: 'failed', reason: 'Dolphin never started dumping' })
  assert.equal(badgeLabel(clipRenderState(a, failed, [], PROJECT, look)), 'Failed')
  // the page reloaded the saved project without the skins the render used
  const elsewhere = status(a, 'failed', { error: 'Dolphin never started dumping', failed_here: false })
  assert.match(clipRenderState(a, elsewhere, [], PROJECT, look).reason, /another trim or other skins/)
  // old footage stays reachable (Delete render) while it shows the failure
  const withFootage = status(a, 'failed', { error: 'x', failed_here: true, url: '/r/old.mp4', bytes: 9 })
  assert.equal(clipRenderState(a, withFootage, [], PROJECT, look).url, '/r/old.mp4')
  // Try again: a running render shows instead of the failure
  assert.equal(clipRenderState(a, failed, [job(a, 'running', { progress: 0.1 })], PROJECT, look).kind, 'rendering')
  // a cancelled job is not a failure
  assert.equal(clipRenderState(a, status(a, 'light'), [job(a, 'cancelled')], PROJECT, look).kind, 'light')
})

test('only up-to-date renders play as real footage and count as reused by Render for real', () => {
  const entries = [clip('a'), clip('b'), clip('c'), clip('d')]
  const states = {
    a: { kind: 'rendered', url: '/r/a.mp4' },
    b: { kind: 'stale', url: '/r/b-old.mp4', changed: ['trim'] },
    c: { kind: 'light' },
    d: { kind: 'rendering', pct: 40 },
  }
  assert.deepEqual(realFootage(entries, states), { a: '/r/a.mp4' })
  assert.equal(reusedCount(entries, states), 1)
  assert.equal(formatBytes(12.4 * 1024 * 1024), '12 MB')
  assert.equal(formatBytes(3.25 * 1024 * 1024), '3.3 MB')
  assert.equal(formatBytes(0), '0 MB')
})

test('real slow motion is off by default and requires a slow clip, capability and compatible settings', () => {
  const slow = { ...clip('a'), speed: 0.5 }
  const ready = clipRenderState(slow, status(slow, 'light', { unlocked_block: null }), [], PROJECT, look)
  assert.deepEqual(slowMotionControl(slow, true, ready), { checked: false, reason: null })
  assert.equal(slowMotionControl({ ...slow, speed: 1 }, true, ready), null)
  assert.equal(slowMotionControl(slow, false, ready), null)
  for (const reason of ['Real slow motion requires the game camera.', 'Real slow motion requires the vanilla look.']) {
    const blocked = clipRenderState(slow, status(slow, 'light', { unlocked_block: reason }), [], PROJECT, look)
    assert.deepEqual(slowMotionControl(slow, true, blocked), { checked: false, reason })
  }
})

test('Unlocked footage plays at its recorded speed and stale timing is dropped', () => {
  const slow = { ...clip('a'), speed: 0.5, recorder: 'unlocked', warp: [[20, 0.95]] }
  const rendered = status(slow, 'rendered', { recorder: 'unlocked', url: '/r/a.mp4' })
  const state = clipRenderState(slow, rendered, [], PROJECT, look)
  const media = realFootage([slow], { a: state }).a
  assert.deepEqual(clipFootage(slow, media), { url: '/r/a.mp4', atSpeed: true })
  const faster = { ...slow, speed: 0.75 }
  assert.equal(clipRenderState(faster, rendered, [], PROJECT, look).kind, 'checking')
  assert.deepEqual(clipFootage({ ...slow, warp: [] }, media), {})

  const fallback = clipRenderState(slow, status(slow, 'rendered', {
    fallback: 'Nucleus Unlocked refused this replay. Used Dolphin with frame-repeat slow motion.', url: '/r/b.mp4',
  }), [], PROJECT, look)
  assert.match(fallback.fallback, /refused this replay/)
  assert.equal(badgeLabel(fallback), 'Dolphin fallback')
  assert.equal(reusedCount([slow], { a: fallback }), 0)
  assert.deepEqual(clipFootage(slow, realFootage([slow], { a: fallback }).a), { url: '/r/b.mp4', atSpeed: false })
})
