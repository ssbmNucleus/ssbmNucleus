import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import MatchFilters from '../replays/MatchFilters'
import { replayName, comboName } from '../replays/replayLabel'
import { practiceParam } from '../replays/practiceGames'
import { stageName } from '../../shared/data/meleeNames'
import ComboPeek from './ComboPeek'
import EligibilityFilters, { dateFromDays } from './EligibilityFilters'
import { clipFrames, editTime, FIRST_FRAME } from './timeline'
import '../lib/ModsModal.css'

const CV = '/api/nucleome/combo-video'
const PAGE_SIZE = 20
export const EMPTY_SEARCH = {
  source: 'combos', offset: 0, month: '',
  filters: {
    my_char: '', opp_char: '', stage: '', min_moves: '', min_damage: '',
    kind: '', kills: false, date_days: '',
  },
}

function comboClip(row) {
  const game = row.game
  return {
    name: comboName(row), game_id: game.id,
    start_frame: row.start_frame, end_frame: row.end_frame, source_end: game.last_frame ?? row.end_frame,
  }
}

function rangeError(start, end, last) {
  if (start === '' || end === '' || !Number.isInteger(Number(start)) || !Number.isInteger(Number(end))) {
    return 'Enter whole frame numbers.'
  }
  if (Number(start) < FIRST_FRAME) return `The first frame is ${FIRST_FRAME}.`
  if (Number(end) < Number(start)) return 'Out comes after In.'
  if (last != null && Number(end) > last) return `This replay ends at frame ${last}.`
  return ''
}

function ReplayRange({ game, onRange }) {
  const last = game.last_frame
  const [start, setStart] = useState(String(Math.min(last ?? 0, 0)))
  const [end, setEnd] = useState(String(Math.min(last ?? 179, 179)))
  const error = rangeError(start, end, last)
  useEffect(() => {
    onRange(error ? null : {
      game_id: game.id, name: replayName(game),
      start_frame: Number(start), end_frame: Number(end), source_end: last ?? Number(end),
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [start, end, error])
  return (
    <div className="cv-source-range">
      <label>In frame <input type="number" required min={FIRST_FRAME} max={last ?? undefined}
                            value={start} onChange={(e) => setStart(e.target.value)} /></label>
      <label>Out frame <input type="number" required min={FIRST_FRAME} max={last ?? undefined}
                             value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      {error && <small className="cv-range-error">{error}</small>}
    </div>
  )
}

/** Combo search and replay ranges in one dialog, with a light preview of the
 * result in focus. The page keeps `search` (source, filters, month, page), so
 * the dialog reopens where it was left. */
export default function AddComboDialog({ search, onSearch, onAddToBin, onAddToTimeline, onClose }) {
  const { source, filters, month, offset } = search
  const [facets, setFacets] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [rangeGame, setRangeGame] = useState(null)
  // The preview shows the row under the pointer, else the one picked (clicked,
  // focused, or last pointed at when the pointer left the list). ComboPeek
  // waits for the pointer to settle before it loads anything.
  const [picked, setPicked] = useState(null)   // { id, clip }
  const [hovered, setHovered] = useState(null)
  const peek = hovered || picked
  const [added, setAdded] = useState('')
  const dialog = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    const scope = source === 'combos' ? 'browser' : 'library'
    api.get('/api/nucleome/replays/facets', { query: { scope, practice: practiceParam() }, signal: controller.signal })
      .then(setFacets).catch(() => {})
    return () => controller.abort()
  }, [source])

  useEffect(() => {
    dialog.current?.focus()
    // Escape closes an open filter or picker first, the dialog only after.
    const escape = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      if (document.querySelector('.icon-select.is-open, .gallery-panel')) return
      onClose()
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [onClose])

  useEffect(() => {
    const controller = new AbortController()
    const f = filters
    const query = source === 'combos' ? {
      offset, limit: PAGE_SIZE, mine: 'clips', sort: 'damage',
      char: f.my_char, opp_char: f.opp_char, stage: f.stage,
      min_moves: f.min_moves, min_damage: f.min_damage, kind: f.kind,
      kills: f.kills ? 1 : undefined, date_from: dateFromDays(f.date_days),
    } : { offset, month, my_char: f.my_char, opp_char: f.opp_char, stage: f.stage }
    setResult(null)
    setError('')
    setRangeGame(null)
    setPicked(null)
    setHovered(null)
    api.get(source === 'combos' ? '/api/nucleome/combos' : `${CV}/replays`,
      { query: { ...query, practice: practiceParam() }, signal: controller.signal })
      .then(setResult)
      .catch((e) => { if (e.name !== 'AbortError') setError(e.message) })
    return () => controller.abort()
  }, [source, filters, offset, month])

  const set = (values) => onSearch({ ...search, ...values })
  const rows = (source === 'combos' ? result?.combos : result?.games) || []

  function pick(id, clip) {
    setPicked(clip ? { id, clip } : null)
    setHovered(null)
  }

  function add(where, clip) {
    if (!clip) return
    if (where === 'bin') onAddToBin(clip)
    else onAddToTimeline(clip)
    setAdded(`Added ${clip.name} to the ${where === 'bin' ? 'bin' : 'timeline'}.`)
  }

  const current = peek?.clip
  return (
    <div className="watchmods-overlay cv-dialog-overlay" onClick={onClose}>
      <div ref={dialog} tabIndex={-1} className="cv-dialog" role="dialog" aria-modal="true"
           aria-label="Add combo" onClick={(e) => e.stopPropagation()}>
        <div className="cv-dialog-head">
          <h2>Add combo</h2>
          <div className="cv-source-tabs" aria-label="Clip source">
            {['combos', 'replays'].map((key) => (
              <button key={key} type="button" aria-pressed={source === key}
                      onClick={() => set({ source: key, offset: 0 })}>
                {key === 'combos' ? 'Combo search' : 'Replay ranges'}
              </button>
            ))}
          </div>
          <button type="button" className="cv-button cv-icon cv-dialog-close" aria-label="Close"
                  onClick={onClose}>×</button>
        </div>
        {source === 'combos' ? (
          <EligibilityFilters facets={facets} filters={filters}
            onChange={(next) => set({ filters: next, offset: 0 })} />
        ) : (
          <div className="cv-filters-row">
            <MatchFilters facets={facets} filters={filters} firstLabel="Any character"
                          setFilter={(key, value) => set({ filters: { ...filters, [key]: value }, offset: 0 })} />
            <label className="cv-month">Replay month
              <input type="month" value={month} onChange={(e) => set({ month: e.target.value, offset: 0 })} />
            </label>
          </div>
        )}
        <div className="cv-dialog-body">
          <div className="cv-dialog-results">
            <div className="cv-source-list" role="list"
                 onMouseLeave={() => { if (hovered) pick(hovered.id, hovered.clip) }}>
              {rows.map((row) => {
                const combo = source === 'combos'
                const game = combo ? row.game : row
                const clip = combo ? comboClip(row) : null
                const id = `${source}:${row.id}`
                const open = !combo && rangeGame?.id === game.id
                return (
                  <div key={row.id} role="listitem"
                       className={`cv-source-item ${peek?.id === id ? 'cv-peeking' : ''}`}
                       onMouseEnter={() => clip && setHovered({ id, clip })}
                       onFocus={() => clip && pick(id, clip)}>
                    <div className="cv-source-row">
                      <button type="button" className="cv-source-label"
                              onClick={() => (clip ? pick(id, clip) : setRangeGame(open ? null : game))}>
                        <strong>{combo ? clip.name : replayName(game)}</strong>
                        <small>{stageName(game.stage)} · {combo
                          ? `${row.moves} ${row.moves === 1 ? 'move' : 'moves'} · ${Math.round(row.damage)}%${row.did_kill ? ' · KO' : ''} · ${editTime(clipFrames(clip))}`
                          : game.start_at?.slice(0, 10) || `Replay ${game.id}`}</small>
                      </button>
                      {combo ? (
                        <>
                          <button type="button" className="cv-button" onClick={() => add('bin', clip)}>
                            Add to bin
                          </button>
                          <button type="button" className="cv-button" onClick={() => add('timeline', clip)}>
                            + Timeline
                          </button>
                        </>
                      ) : (
                        <button type="button" className="cv-button" aria-expanded={open}
                                onClick={() => setRangeGame(open ? null : game)}>Set range</button>
                      )}
                    </div>
                    {open && (
                      <ReplayRange key={game.id} game={game}
                                   onRange={(range) => pick(id, range)} />
                    )}
                  </div>
                )
              })}
              {!rows.length && <p className="cv-muted">{error || (!result ? 'Loading…' : source === 'combos'
                ? 'No matching combos. Scan combos in Tracker to add more.'
                : 'No matching replays. Scan a replay folder in Tracker.')}</p>}
            </div>
            {result?.total > PAGE_SIZE && (
              <div className="cv-pager">
                <button type="button" className="cv-button" disabled={!offset}
                        onClick={() => set({ offset: offset - PAGE_SIZE })}>Previous</button>
                <span>{offset + 1}–{Math.min(offset + PAGE_SIZE, result.total)} of {result.total}</span>
                <button type="button" className="cv-button" disabled={offset + PAGE_SIZE >= result.total}
                        onClick={() => set({ offset: offset + PAGE_SIZE })}>Next</button>
              </div>
            )}
          </div>
          <aside className="cv-dialog-peek">
            <ComboPeek clip={current} />
            <div className="cv-peek-info">
              <strong>{current?.name || 'Nothing selected'}</strong>
              <small>{current
                ? `Frames ${current.start_frame} to ${current.end_frame} · ${editTime(clipFrames(current))}`
                : 'Point at a combo, or set a replay range, to watch it here.'}</small>
              <small>Light preview: outlines in port colors, no skins.</small>
            </div>
            <div className="cv-action-row">
              <button type="button" className="cv-button" disabled={!current}
                      onClick={() => add('bin', current)}>Add to bin</button>
              <button type="button" className="cv-button cv-save" disabled={!current}
                      onClick={() => add('timeline', current)}>Add to timeline</button>
            </div>
          </aside>
        </div>
        <div className="cv-dialog-foot">
          <span className="cv-muted" role="status">{added}</span>
          <button type="button" className="cv-button" onClick={onClose}>Done</button>
        </div>
      </div>
    </div>
  )
}
