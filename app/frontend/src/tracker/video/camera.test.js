import test from 'node:test'
import assert from 'node:assert/strict'
import {
  FREEZE_FRAMES, cameraSettings, cameraStyle, cameraSummary, clipLiteCamera, ease, effectiveCamera, fetchPathTables,
  framedLiteCamera, framingAt, freezeFrames, keyframeFromCamera, keyframeFromView, liteViewOfCamera, movedKeyframe,
  keyframeFollows, pathCameraAt, pathRequest, withFraming, withFreeze, withKeyframe, withKeyframeValue, withMode,
  withoutKeyframe,
} from './camera.js'
import { clipRenderState, clipSignature } from './clipRenders.js'
import { layoutTimeline } from './timeline.js'

test('a camera round-trips like the backend stores it, and the game camera is []', () => {
  const fixed = withMode([], 'fixed')
  assert.equal(fixed.start.zoom, 0.7)                      // visibly not the game's own
  assert.deepEqual(fixed.end, fixed.start)
  const orbit = withFraming(fixed, 'start', 'yaw', 25)
  assert.equal(cameraSettings(orbit).end.yaw, 25)          // a fixed camera holds its framing
  assert.deepEqual(cameraSettings({ mode: 'fixed', start: { zoom: 9, yaw: -200 } }).start,
    { zoom: 3, yaw: -80, lift: 0, pan_x: 0, pan_y: 0 })
  assert.equal(cameraSettings({ mode: 'move', start: {}, end: {} }), null)
  assert.equal(cameraSettings([]), null)
  const move = withMode(orbit, 'move')
  assert.deepEqual(move.start, orbit.start)                // the move starts where the framing was
  assert.equal(move.end.zoom, 0.6)
  assert.deepEqual(withMode(move, ''), [])
  assert.match(cameraSummary(move), /^Move ×0\.70, 25° → ×0\.60, 45°$/)
})

test('the frame math eases from start to end over the clip, like the hook', () => {
  const move = { mode: 'move', start: { zoom: 1, yaw: -30 }, end: { zoom: 0.5, yaw: 30, lift: 20 } }
  assert.deepEqual(framingAt(move, 0, 241), { zoom: 1, yaw: -30, lift: 0, pan_x: 0, pan_y: 0 })
  assert.deepEqual(framingAt(move, 240, 241), { zoom: 0.5, yaw: 30, lift: 20, pan_x: 0, pan_y: 0 })
  const mid = framingAt(move, 120, 241)
  assert.equal(mid.zoom, 0.75)
  assert.equal(mid.yaw, 0)
  assert.equal(ease(0.25), 0.15625)
  assert.equal(framingAt([], 10, 100), null)
  // the light preview shows zoom and pan only
  const cam = { cx: 10, cy: 20, sc: 2 }
  assert.deepEqual(framedLiteCamera(cam, { zoom: 0.5, pan_x: 5, pan_y: -4, yaw: 40, lift: 9 }), { cx: 15, cy: 16, sc: 4 })
  assert.equal(framedLiteCamera(cam, null), cam)
})

test('a camera change leaves the last status untrusted until the backend answers again', () => {
  const entry = { id: 'a', game_id: 7, start_frame: 10, end_frame: 70, camera: [] }
  const status = { state: 'rendered', key: 'k', url: '/r/a.mp4', sig: clipSignature(entry, {}) }
  assert.equal(clipRenderState(entry, status, [], 1, {}).kind, 'rendered')
  const framed = { ...entry, camera: { mode: 'fixed', start: { zoom: 0.5 } } }
  assert.equal(clipRenderState(framed, status, [], 1, {}).kind, 'checking')
})

test('tracked presets keep a freeze and a port; the project style fills clips without their own camera', () => {
  assert.deepEqual(cameraSettings({ mode: 'close', freeze: true, port: 2 }), { mode: 'close', freeze: true, port: 2 })
  assert.deepEqual(cameraSettings({ mode: 'sweep', freeze: 'yes', port: 7 }), { mode: 'sweep' })
  assert.deepEqual(cameraSettings({ mode: 'game' }), { mode: 'game' })
  assert.equal(effectiveCamera([], 'game'), null)                   // existing projects: as before
  assert.deepEqual(effectiveCamera([], 'follow'), { mode: 'follow' })  // never a freeze from the style
  assert.equal(effectiveCamera({ mode: 'game' }, 'follow'), null)
  const frozen = withFreeze(withMode([], 'finisher'), true)
  assert.deepEqual(frozen, { mode: 'finisher', freeze: true })
  assert.deepEqual(withMode(frozen, 'follow'), { mode: 'follow', freeze: true })   // the freeze stays with a preset
  assert.equal(freezeFrames(frozen), FREEZE_FRAMES)
  assert.equal(freezeFrames(withFreeze(frozen, false)), 0)
  assert.equal(withFreeze(withMode([], 'fixed'), true).freeze, undefined)          // presets only
  assert.equal(framingAt(frozen, 0, 100), null)                                    // the light preview cannot draw it
  assert.equal(cameraSummary(frozen), 'Finisher + freeze')
  assert.equal(cameraSummary([], 'sweep'), 'Sweep (project)')
  assert.equal(cameraStyle('bogus'), 'game')
})

test('a style change leaves clips without their own camera checking until the backend answers', () => {
  const entry = { id: 'a', game_id: 7, start_frame: 10, end_frame: 70, camera: [] }
  const status = { state: 'rendered', sig: clipSignature(entry, {}, 'game'), bytes: 1, url: '/x' }
  assert.equal(clipRenderState(entry, status, [], 1, {}, 'game').kind, 'rendered')
  assert.equal(clipRenderState(entry, status, [], 1, {}, 'follow').kind, 'checking')
  const own = { ...entry, camera: { mode: 'game' } }                               // its own camera wins
  assert.equal(clipSignature(own, {}, 'follow'), clipSignature(own, {}, 'game'))
})

/** The backend's camera_path.camera: the eye orbits the point it looks at. */
function backendCamera(k) {
  const ya = (k.yaw * Math.PI) / 180, pa = (k.pitch * Math.PI) / 180
  return [k.x + k.distance * Math.cos(pa) * Math.sin(ya), k.y + k.distance * Math.sin(pa),
    k.distance * Math.cos(pa) * Math.cos(ya), k.x, k.y, 0, k.fov]
}

test('a path keeps its keyframes like the backend stores them', () => {
  const path = cameraSettings({ mode: 'path', keyframes: [
    { frame: 300, x: 999, pitch: 89, fov: 'wide' }, { frame: 120, distance: 5 }, { frame: 300, x: 10 },
    { frame: 1.5 }, 'junk', { x: 3 }] })
  assert.deepEqual(path, { mode: 'path', keyframes: [
    { frame: 120, x: 0, y: 20, distance: 20, yaw: 0, pitch: 8, fov: 34 },
    { frame: 300, x: 10, y: 20, distance: 140, yaw: 0, pitch: 8, fov: 34 }] })
  assert.equal(cameraSettings({ mode: 'path', keyframes: [] }), null)
  assert.equal(cameraSummary(path), 'Path · 2 keyframes')
  assert.equal(freezeFrames(path), 0)
  assert.deepEqual(effectiveCamera(path, 'follow'), path)
  // picking Path starts it with one keyframe (what the preview shows), and keeps a path it already has
  const fresh = withMode({ mode: 'move', start: {}, end: { zoom: 0.5 } }, 'path', { frame: 40, x: 12 })
  assert.deepEqual(fresh.keyframes, [{ frame: 40, x: 12, y: 20, distance: 140, yaw: 0, pitch: 8, fov: 34 }])
  assert.deepEqual(withMode(path, 'path', { frame: 1 }), path)
  assert.deepEqual(withMode(path, ''), [])
})

test('keyframes are added, changed, moved and deleted by frame', () => {
  let path = withMode([], 'path', { frame: 100 })
  path = withKeyframe(path, { frame: 160, x: 30 })
  path = withKeyframe(path, { frame: 130, x: -30 })
  assert.deepEqual(path.keyframes.map((k) => [k.frame, k.x]), [[100, 0], [130, -30], [160, 30]])
  path = withKeyframe(path, { ...path.keyframes[1], fov: 50 })                   // changed in place
  assert.deepEqual(path.keyframes.map((k) => k.fov), [34, 50, 34])
  assert.deepEqual(movedKeyframe(path, 130, 145).keyframes.map((k) => k.frame), [100, 145, 160])
  assert.deepEqual(movedKeyframe(path, 130, 160), path)                         // another keyframe is there
  assert.deepEqual(movedKeyframe(path, 130, 90).keyframes.map((k) => [k.frame, k.fov]),
    [[90, 50], [100, 34], [160, 34]])
  path = withoutKeyframe(withoutKeyframe(path, 100), 130)
  assert.deepEqual(path.keyframes.map((k) => k.frame), [160])
  assert.deepEqual(withoutKeyframe(path, 160), path)                             // a path keeps one keyframe
})

test('the preview draws the backend table: centred on what it looks at, as tall as the view there', () => {
  const k = { frame: 50, x: 12, y: 30, distance: 120, yaw: 25, pitch: 15, fov: 40 }
  const row = backendCamera(k)
  const view = liteViewOfCamera(row)
  assert.equal(view.cx, 12)
  assert.equal(view.cy, 30)
  assert.ok(Math.abs(view.sc - 480 / (2 * 120 * Math.tan((20 * Math.PI) / 180))) < 1e-9)
  // a table row back into a keyframe (Add keyframe never moves the camera)
  const back = keyframeFromCamera(50, row)
  for (const key of ['x', 'y', 'distance', 'yaw', 'pitch', 'fov']) assert.ok(Math.abs(back[key] - k[key]) < 1e-3, key)
  // Frame the fighters: a keyframe that shows what the preview's own camera shows, keeping its angles
  const framed = keyframeFromView(70, { cx: -20, cy: 35, sc: 3 }, { ...k, frame: 70 })
  assert.equal(framed.yaw, 25)
  const shown = liteViewOfCamera(backendCamera(framed))
  assert.ok(Math.abs(shown.cx + 20) < 1e-3 && Math.abs(shown.cy - 35) < 1e-3 && Math.abs(shown.sc - 3) < 1e-3)
  // the clip's camera on a frame: its table's row by replay frame, held at the ends
  const table = { key: 'k', first: 100, cameras: [backendCamera({ ...k, x: 0 }), backendCamera({ ...k, x: 10 })] }
  assert.equal(pathCameraAt(table, 101)[3], 10)
  assert.equal(pathCameraAt(table, 500)[3], 10)
  assert.equal(pathCameraAt(null, 100), null)
  const cam = { cx: 1, cy: 2, sc: 3 }
  const entry = { camera: { mode: 'path', keyframes: [k] }, frames: 2, cameraPath: table }
  assert.equal(clipLiteCamera(cam, entry, 0, 100).cx, 0)
  assert.equal(clipLiteCamera(cam, { ...entry, cameraPath: undefined }, 0, 100), cam)   // until the table arrives
  const move = { camera: { mode: 'fixed', start: { zoom: 0.5, pan_x: 4 } }, frames: 10 }
  assert.deepEqual(clipLiteCamera(cam, move, 0, 100), { cx: 5, cy: 2, sc: 6 })        // Move's own preview
})

test('a path clip asks for its table by keyframes and trim, and the layout carries it', async () => {
  const clip = { id: 'a', game_id: 7, start_frame: 100, end_frame: 160, transition: 'cut',
    camera: { mode: 'path', keyframes: [{ frame: 120 }] } }
  const plain = { id: 'b', game_id: 7, start_frame: 0, end_frame: 10, transition: 'cut', camera: [] }
  assert.equal(pathRequest(plain), null)
  const key = pathRequest(clip)
  assert.deepEqual(JSON.parse(key)[1], 100)
  assert.notEqual(pathRequest({ ...clip, end_frame: 161 }), key)
  const asked = []
  const api = {
    post: async (url, body) => { asked.push([url, body]); return { first: 100, cameras: [[0, 0, 1, 0, 0, 0, 34]] } },
  }
  const tables = await fetchPathTables(api, [clip, plain])
  assert.deepEqual(asked, [['/api/nucleome/combo-video/camera-path', {
    camera: { mode: 'path', keyframes: cameraSettings(clip.camera).keyframes }, start_frame: 100, end_frame: 160,
    game_id: 7 }]])
  const { entries } = layoutTimeline([clip, plain], {}, {}, 'off', tables)
  assert.equal(entries[0].cameraPath.key, key)
  assert.equal(entries[1].cameraPath, undefined)
})

test('a keyframe an AI set to fit or follow the fighters survives the editor, until a hand sets its numbers', () => {
  const path = cameraSettings({ mode: 'path', keyframes: [
    { frame: 100, x: 'me', y: 'both', distance: 90 },
    { frame: 200, fit: 'both', fill: 0.7, window: [180, 220], x: -12.5, y: 30, distance: 150, yaw: -20 },
    { frame: 300, x: 'nobody', fit: 'everyone', fill: 3 }] })
  assert.deepEqual(path.keyframes, [
    { frame: 100, x: 'me', y: 'both', distance: 90, yaw: 0, pitch: 8, fov: 34 },
    { frame: 200, x: -12.5, y: 30, distance: 150, yaw: -20, pitch: 8, fov: 34, fit: 'both', fill: 0.7, window: [180, 220] },
    { frame: 300, x: 0, y: 20, distance: 140, yaw: 0, pitch: 8, fov: 34 }])
  assert.ok(keyframeFollows(path.keyframes[0]) && keyframeFollows(path.keyframes[1]))
  assert.ok(!keyframeFollows(path.keyframes[2]))
  // an angle set by hand keeps the fit; a pan or distance set by hand ends it (it would solve them again)
  assert.equal(withKeyframeValue(path.keyframes[1], 'yaw', 10).fit, 'both')
  const panned = withKeyframeValue(path.keyframes[1], 'x', 4)
  assert.equal(panned.fit, undefined)
  assert.equal(panned.window, undefined)
  assert.equal(panned.x, 4)
  // a number replaces the fighter x followed; Frame the fighters aims it by hand
  assert.equal(withKeyframeValue(path.keyframes[0], 'x', 4).x, 4)
  const framed = keyframeFromView(200, { cx: -20, cy: 35, sc: 3 }, path.keyframes[1])
  assert.equal(framed.fit, undefined)
  assert.equal(framed.yaw, -20)
})
