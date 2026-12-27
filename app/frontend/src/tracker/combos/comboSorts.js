// Sort metrics rendered as the Combos tab's toggle-button row. `defDir` is the
// direction a button lands on when first picked (the natural one for that
// metric); clicking the active button flips it. The chosen sort+direction also
// drives the "Play" playlist, so a marathon plays in whatever order you're
// browsing. `best` is the backend's highlight score (tracker/combos/highlight.py);
// each combo then carries `score_why`, the short reasons shown under it.
export const DEFAULT_SORT = 'recent'

export const SORTS = [
  { value: 'recent', label: 'Recent', defDir: 'desc' },
  { value: 'damage', label: 'Damage', defDir: 'desc' },
  { value: 'moves', label: 'Moves', defDir: 'desc' },
  { value: 'start_percent', label: 'Start %', defDir: 'asc' },
  { value: 'duration', label: 'Length', defDir: 'desc' },
  {
    value: 'best', label: 'Best', defDir: 'desc',
    hint: 'Best first: the picks for a combo video (kills, then many different moves)',
  },
]

export function sortTitle(sort, active) {
  if (active) return 'Click to flip direction'
  return sort.hint || `Sort by ${sort.label.toLowerCase()}`
}
