import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'esbuild'
import { deferred, flush, hookHarness, loadModule } from '../../../../../tests/frontend/hookHarness.mjs'
import { jobOutcome } from '../../shared/jobs/jobOutcome.js'

const jsx = (type, props) => typeof type === 'function' ? type(props) : { type, props }
const sounds = { playSound() {}, playHoverSound() {} }
const config = { API_URL: 'http://localhost/api/mex', backendMediaUrl: url => url }

function loadJsx(file, dependencies, globals = {}) {
  const { code } = transformSync(readFileSync(new URL(file, import.meta.url), 'utf8'),
    { loader: 'jsx', format: 'cjs', jsx: 'automatic' })
  const module = { exports: {} }
  const stubs = { 'react/jsx-runtime': { jsx, jsxs: jsx, Fragment: 'Fragment' }, ...dependencies }
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)(name => {
    assert.ok(name in stubs, `Unstubbed dependency: ${name}`)
    return stubs[name]
  }, module, module.exports, ...Object.values(globals))
  return module.exports.default
}

function mountChooser() {
  const harness = hookHarness()
  const selection = loadModule(new URL('./skinChooserSelection.js', import.meta.url), { react: harness.react })
  const chooser = loadJsx('./VaultSkinChooser.jsx', {
    '../../shared/audio/sounds': sounds, './skinChooserSelection': selection,
    '../ModeButtons.css': {}, '../BulkCapture.css': {},
  })
  return {
    harness, selection,
    common: {
      react: harness.react, './VaultSkinChooser': chooser, './skinChooserSelection': selection,
      '../../shared/audio/sounds': sounds, '../../shared/config/config': config,
    },
  }
}

function* nodes(node) {
  if (Array.isArray(node)) for (const child of node) yield* nodes(child)
  else if (node && typeof node === 'object') { yield node; yield* nodes(node.props?.children) }
}
const text = node => Array.isArray(node) ? node.map(text).join('')
  : node && typeof node === 'object' ? text(node.props?.children) : node == null || node === false ? '' : String(node)
const find = (tree, match) => [...nodes(tree)].find(match)
const button = (tree, label) => find(tree, node => node.type === 'button' && text(node).trim() === label)
const groupButton = (tree, label) => find(tree, node => node.props['aria-label'] === label)
const cards = tree => [...nodes(tree)].filter(node => node.props.role === 'checkbox')
const checked = tree => cards(tree).map(node => node.props['aria-checked'])

const exportEndpoint = '/storage/costumes/export-selection'

test('skin export uses the shared cards and keeps the save, progress, cancel, and skipped-skin flow', async () => {
  const { harness, common } = mountChooser()
  const posts = [], destinations = []
  const destination = 'C:\\Backups\\skins.zip'
  const saveReplies = [null, destination, destination]
  const window = { electron: { saveVaultBackupDialog: async kind => {
    destinations.push(kind)
    return saveReplies.shift()
  } } }
  let job, closeCount = 0
  const skin = (id, name) => ({ id, name, portrait: `/storage/${name}.png` })
  const Dialog = loadJsx('./SkinExportDialog.jsx', {
    ...common,
    '../../shared/jobs/useJobs': {
      useJob: id => job?.id === id ? job : null,
      async cancelJob(id) {
        if (id === 'export-1') {
          job = { id, status: 'cancelled' }
          return { stopping: true }
        }
        assert.equal(id, 'export-2')
        job = { id, status: 'running', detail: 'Saving ZIP…', extra: { saving: true } }
        return { stopping: false }
      },
    },
    '../../shared/jobs/jobOutcome': { jobOutcome },
    '../../shared/transport/api': { api: {
      async get(path) {
        assert.equal(path, exportEndpoint)
        return { characters: [
          { key: 'Marth', name: 'Marth', skins: [skin('blue', 'Ocean')] },
          { key: 'Fox', name: 'Fox', skins: [skin('blue', 'Blue'), skin('red', 'Red')] },
        ] }
      },
      post(path, body) { const reply = deferred(); posts.push({ path, body, ...reply }); return reply.promise },
    } },
  }, { window })
  const render = () => harness.render(() => Dialog({ onClose: () => { closeCount++ } }))

  let tree = render()
  await flush(); tree = render()
  assert.equal(button(tree, 'Export').props.disabled, true)
  assert.match(text(tree), /Fox.*Blue.*Red.*Marth.*Ocean/)
  assert.ok(find(tree, node => node.type === 'img' && node.props.src === '/storage/Blue.png'))

  button(tree, 'Select all (3)').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [true, true, true])
  groupButton(tree, 'Deselect all Fox skins').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [false, false, true])
  groupButton(tree, 'Select all Fox skins').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [true, true, true])
  button(tree, 'Clear').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [false, false, false])
  groupButton(tree, 'Select all Marth skins').props.onClick(); tree = render()
  cards(tree)[0].props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [true, false, true])

  await button(tree, 'Export').props.onClick(); tree = render()
  assert.deepEqual(posts, [])
  assert.match(text(tree), /2 selected/)
  button(tree, 'Export').props.onClick()
  await flush(); tree = render()
  assert.match(text(tree), /Exporting skins… 0 of 2/)
  assert.equal(button(tree, 'Cancel').props.disabled, true)
  assert.ok(cards(tree).every(card => card.props.disabled))
  tree.props.onCancel({ preventDefault() {} })
  assert.equal(closeCount, 0)
  assert.deepEqual(destinations, ['skins', 'skins'])
  assert.equal(posts[0].path, exportEndpoint)
  assert.deepEqual(posts[0].body, {
    destination, skins: [{ character: 'Fox', skinId: 'blue' }, { character: 'Marth', skinId: 'blue' }],
  })

  posts[0].resolve({ job_id: 'export-1' })
  job = { id: 'export-1', status: 'running', detail: 'Exporting skins… 1 of 2' }
  await flush(); tree = render()
  assert.match(text(tree), /Exporting skins… 1 of 2/)
  await button(tree, 'Cancel').props.onClick(); tree = render()
  assert.match(text(tree), /Skin export cancelled/)
  assert.equal(button(tree, 'Export').props.disabled, false)
  assert.deepEqual(checked(tree), [true, false, true])

  button(tree, 'Export').props.onClick()
  await flush()
  posts[1].resolve({ job_id: 'export-2' })
  job = { id: 'export-2', status: 'running', detail: 'Exporting skins… 2 of 2' }
  await flush(); tree = render()
  await button(tree, 'Cancel').props.onClick(); tree = render()
  assert.match(text(tree), /Saving ZIP…/)
  assert.doesNotMatch(text(tree), /Stopping|cancelled/)
  assert.equal(button(tree, 'Cancel').props.disabled, true)
  job = { id: 'export-2', status: 'done', result: { exported: 1, path: destination,
    skipped: [{ character: 'Marth', characterName: 'Marth', id: 'blue', name: 'blue', reason: 'Costume files are missing.' }] } }
  tree = render()
  assert.match(text(tree), /1 skin exported/)
  assert.match(text(tree), /Skipped 1 skin.*Marth · Ocean.*Costume files are missing/)
  button(tree, 'Close').props.onClick()
  assert.equal(closeCount, 1)
})

test('bulk portrait retake goes from shared selection through retaking and review to apply', async () => {
  const { harness, common, selection } = mountChooser()
  const posts = [], discarded = [], applied = [], blobs = []
  const start = deferred()
  const make = (id, extra = {}) => ({ id, name: id, ...extra })
  const characters = {
    Marth: { skins: [make('Ocean', { has_csp: true, has_hd_csp: true })] },
    Fox: { skins: [make('Blue'), make('Red', { has_csp: true, active_csp_id: 'active',
      alternate_csps: [{ id: 'active', filename: 'red-active.png' }] }),
    make('Folder', { type: 'folder' }), make('Hidden', { visible: false })] },
  }
  let job, closed = false
  const api = {
    post(path, body) {
      posts.push({ path, body })
      return path.endsWith('batch-retake-csp') ? start.promise : Promise.resolve({ success: true })
    },
    async blob(url) { blobs.push(url); return 'preview-bytes' },
  }
  class FileReader {
    readAsDataURL(blob) { this.result = `data:image/png;base64,${blob}`; this.onload() }
  }
  const hook = loadModule(new URL('../hooks/useBulkCharacterCsp.js', import.meta.url), {
    ...common, '../characters/skinChooserSelection': selection,
    '../../shared/jobs/useJobs': { useJob: id => job?.id === id ? job : null },
    '../../shared/jobs/discardPreviews': { discardPreviews: (...args) => discarded.push(args) },
    '../../shared/transport/api': { api },
  }, { FileReader })
  const Modal = loadJsx('./BulkCharacterCspModal.jsx', { ...common, '../hooks/useBulkCharacterCsp': hook })
  const render = () => harness.render(() => Modal({ show: true, characters,
    onApplied: count => applied.push(count), onClose: () => { closed = true },
  }))

  let tree = render()
  assert.match(text(tree), /Fox.*Blue.*Red.*Marth.*Ocean/)
  assert.doesNotMatch(text(tree), /Folder|Hidden/)
  assert.equal(button(tree, 'Retake  selected').props.disabled, true)
  const portrait = 'http://localhost/storage/Fox/red-active.png'
  assert.ok(find(tree, node => node.type === 'img' && node.props.src === portrait))
  button(tree, 'Select all missing CSP (1)').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [true, false, false])
  button(tree, 'Select all missing HD (1)').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [true, true, false])
  cards(tree)[0].props.onClick(); tree = render()
  groupButton(tree, 'Select all Marth skins').props.onClick(); tree = render()
  assert.deepEqual(checked(tree), [false, true, true])
  button(tree, 'Retake 2 selected').props.onClick(); tree = render()
  assert.match(text(tree), /Retaking 0\/2/)
  assert.deepEqual(posts, [{ path: '/storage/costumes/batch-retake-csp', body: {
    items: [{ character: 'Fox', skinId: 'Red' }, { character: 'Marth', skinId: 'Ocean' }],
  } }])
  assert.equal(cards(tree).length, 0)

  start.resolve({ job_id: 'retake-1' })
  const items = [
    { character: 'Fox', skinId: 'Red', ok: true, previewUrl: '/preview/red.png', poseName: 'Active' },
    { character: 'Marth', skinId: 'Ocean', ok: true, previewUrl: '/preview/ocean.png' },
  ]
  job = { id: 'retake-1', status: 'done', params: { total: 2 }, result: { items } }
  await flush(); tree = render()
  assert.match(text(tree), /Bulk Retake CSPs — Review.*2 \/ 2 kept/)
  assert.equal(find(tree, node => node.type === 'img' && node.props.alt === 'before').props.src, portrait)
  const keep = [...nodes(tree)].filter(node => node.type === 'input' && node.props.type === 'checkbox')
  keep[1].props.onChange(); tree = render()
  await button(tree, 'Apply 1').props.onClick()
  assert.deepEqual(blobs, ['/preview/red.png'])
  assert.deepEqual(posts[1], { path: '/storage/costumes/generate-csp', body: {
    character: 'Fox', skinId: 'Red', apply: true, imageData: 'data:image/png;base64,preview-bytes',
  } })
  assert.deepEqual(applied, [1])
  assert.deepEqual(discarded, [['retake-1', '/storage/costumes/batch-retake-csp/retake-1']])
  assert.equal(closed, true)
})
