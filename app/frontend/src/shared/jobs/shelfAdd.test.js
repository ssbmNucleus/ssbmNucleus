import test from 'node:test'
import assert from 'node:assert/strict'
import { MAX_COVER_BYTES, coverProblem, shelfAddBody } from './shelfAdd.js'

test('without a cover the add is plain JSON, with one it is a form carrying the picture', () => {
  assert.deepEqual(shelfAddBody({ project: 'current', name: 'PokeMelee', description: '', kitPath: null }),
    { project: 'current', name: 'PokeMelee', description: '' })
  const picture = new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' })
  const form = shelfAddBody({ project: 'current', name: 'PokeMelee', gccBin: undefined }, picture)
  assert.ok(form instanceof FormData)
  assert.deepEqual([...form.keys()], ['project', 'name', 'cover'])
  assert.equal(form.get('name'), 'PokeMelee')
  assert.equal(form.get('cover').size, 4)
})

test('a cover picture is checked when it is chosen, with the backend limits', () => {
  assert.equal(coverProblem(null), null)
  assert.equal(coverProblem({ type: 'image/jpeg', size: 1024 }), null)
  assert.equal(coverProblem({ type: 'image/webp', size: MAX_COVER_BYTES }), null)
  assert.equal(coverProblem({ type: 'image/png', size: MAX_COVER_BYTES + 1 }), 'That picture is too large. The limit is 8 MB.')
  assert.equal(coverProblem({ type: 'image/svg+xml', size: 10 }), 'Choose a PNG, JPEG, GIF or WebP picture.')
  assert.equal(coverProblem({ type: '', size: 10 }), 'Choose a PNG, JPEG, GIF or WebP picture.')
})
