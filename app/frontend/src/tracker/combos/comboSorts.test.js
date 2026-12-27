import assert from 'node:assert/strict'
import test from 'node:test'
import { DEFAULT_SORT, SORTS, sortTitle } from './comboSorts.js'

test('Best is one more sort after the others, and the default is still Recent', () => {
  assert.deepEqual(SORTS.map((s) => [s.value, s.label, s.defDir]), [
    ['recent', 'Recent', 'desc'],
    ['damage', 'Damage', 'desc'],
    ['moves', 'Moves', 'desc'],
    ['start_percent', 'Start %', 'asc'],
    ['duration', 'Length', 'desc'],
    ['best', 'Best', 'desc'],
  ])
  assert.equal(DEFAULT_SORT, 'recent')
})

test('sort buttons explain themselves until picked', () => {
  const best = SORTS.find((s) => s.value === 'best')
  assert.match(sortTitle(best, false), /combo video/)
  assert.equal(sortTitle(SORTS[1], false), 'Sort by damage')
  assert.equal(sortTitle(best, true), 'Click to flip direction')
})
