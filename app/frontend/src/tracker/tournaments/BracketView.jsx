import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import BracketCanvas, { MAX_ZOOM, MIN_ZOOM } from './BracketCanvas'
import RoundRobinGrid from './RoundRobinGrid'
import { advancesFrom, layoutElimination } from './bracketLayout'
import {
  buildEvent, eventEntrants, groupForEntrant, initialGroupId, key, latestSetFor, pickerChips,
} from './bracketModel'

// In-app bracket, organised the way start.gg's brackets page is: phase tabs
// (pools -> top 64 -> top 8), a pool picker with your own pools first, and one
// bracket at a time (winners above losers, rounds as columns, connectors).
// Round-robin pools show a results grid instead. Hovering a name traces that
// entrant's path; "Find me" and the player search jump to a set. Data comes
// from bracketLoading.js (credited to start.gg): with the event's phase list
// every phase and pool is listed, and a pool's sets load when it is picked.

const STATE_NAMES = { 1: 'not started', 2: 'in progress', 3: 'done' }
const NO_GROUP_IDS = []

export default function BracketView({
  sets, myEntrantId, replayMap, onOpenSet, loading = false, phases = null, loaded = 'all', status = null,
  poolStatus = null, onLoadGroup = null, onLoadPhasePools = null, preferGroupId = null, myGroupIds = NO_GROUP_IDS,
}) {
  const event = useMemo(() => buildEvent(sets, { myEntrantId, phases, loaded, myGroupIds }),
    [sets, myEntrantId, phases, loaded, myGroupIds])
  const [groupId, setGroupId] = useState(null)
  const [allPools, setAllPools] = useState(false)
  const [hoverId, setHoverId] = useState(null)
  const [traced, setTraced] = useState(null)
  const [focus, setFocus] = useState(null)
  const [query, setQuery] = useState('')
  const [miss, setMiss] = useState('')
  const [zoom, setZoom] = useState(1)
  const canvas = useRef(null)
  const listId = useId()

  const current = event.groups.get(groupId) || event.groups.get(initialGroupId(event, preferGroupId)) || null
  const phase = current?.phase || null
  const layout = useMemo(() => (current?.kind === 'elim' && current.sets.length
    ? layoutElimination(current.sets, { exitLabel: current.phase.next?.name || null })
    : null), [current])
  const groupStatus = current ? status?.get(current.id) : undefined

  // a picked pool whose sets aren't loaded yet loads now (once the first load
  // is done; errors wait for Try again)
  useEffect(() => {
    if (!loading && current && !current.loaded && !groupStatus && onLoadGroup) onLoadGroup(current.id)
  }, [loading, current, groupStatus, onLoadGroup])
  const entrants = useMemo(() => eventEntrants(event), [event])
  const playerInEvent = event.me != null && entrants.some((e) => e.id === event.me)

  const jumpTo = useCallback((entrantId, trace) => {
    const gid = groupForEntrant(event, entrantId, phase?.key)
    if (!gid) return false
    const group = event.groups.get(gid)
    const target = latestSetFor(group, entrantId)
    setGroupId(gid)
    setFocus({ setId: key(target?.id), entrantId: key(entrantId), nonce: Date.now() })
    setTraced(trace ? key(entrantId) : null)
    return true
  }, [event, phase])

  // open on your own latest set once the bracket has finished loading
  const opened = useRef(false)
  useEffect(() => {
    if (opened.current || loading || !playerInEvent) return
    opened.current = true
    jumpTo(event.me, false)
  }, [loading, playerInEvent, event, jumpTo])

  if (!current) return null

  const selectPhase = (p) => {
    const own = p.groups.find((g) => g.mine)
    if (own || p.groups[0]) setGroupId((own || p.groups[0]).id)
    setAllPools(false)
  }
  const showAllPools = () => {
    setAllPools(true)
    if (phase.id != null && phase.groups.length < phase.groupTotal) onLoadPhasePools?.(phase.id)
  }
  const findPlayer = (submitted) => {
    const text = submitted.trim().toLowerCase()
    if (!text) return
    const hit = entrants.find((e) => e.name.toLowerCase() === text)
      || entrants.find((e) => e.name.toLowerCase().startsWith(text))
      || entrants.find((e) => e.name.toLowerCase().includes(text))
    if (hit && jumpTo(hit.id, true)) setMiss('')
    else if ([...event.groups.values()].some((g) => !g.loaded)) {
      setMiss(`No one called “${submitted.trim()}” in the pools loaded so far.`)
    } else setMiss(`No one called “${submitted.trim()}” in this bracket.`)
  }

  const { chips, hidden } = pickerChips(phase, current, { expanded: allPools })
  const listStatus = phase.id != null ? poolStatus?.get(phase.id) : undefined
  const highlight = hoverId ?? traced
  const tracedName = traced && entrants.find((e) => e.id === traced)?.name
  const where = current.name === phase.name ? phase.name : `${phase.name} · ${current.name}`

  const openSet = (set) => onOpenSet(set, {
    where,
    advances: layout ? advancesFrom(layout, set.id).map((a) => ({
      outcome: a.outcome,
      round: [a.set.round_text, a.set.identifier && `(${a.set.identifier})`].filter(Boolean).join(' '),
    })) : [],
  })

  return (
    <div className="tgb">
      {event.phases.length > 1 && (
        <div className="tgb-phases" role="tablist" aria-label="Phases">
          {event.phases.map((p) => (
            <button key={p.key} type="button" role="tab" aria-selected={p === phase}
                    className={`tgb-phase${p === phase ? ' is-active' : ''}${p.mine ? ' tgb-phase--mine' : ''}`}
                    onClick={() => selectPhase(p)}>
              <strong>{p.name}</strong>
              <small>
                {p.groupTotal > 1 ? `${p.groupTotal} pools`
                  : p.groups[0]?.label && p.groups[0].label !== '1' ? p.groups[0].name : '1 bracket'}
                {p.state === 'CREATED' && ' · not started'}
                {p.mine && <span className="tgb-you">You</span>}
              </small>
            </button>
          ))}
        </div>
      )}

      {phase.groupTotal > 1 && (
        <div className="tgb-pools" role="group" aria-label={`Pools in ${phase.name}`}>
          <span className="tgb-pools-label">Pools</span>
          {chips.map((g) => (
            <button key={g.id} type="button" aria-pressed={g === current}
                    className={`tgb-pool${g === current ? ' is-active' : ''}${g.mine ? ' tgb-pool--mine' : ''}${g.state === 1 ? ' tgb-pool--idle' : ''}`}
                    title={[g.name, g.entrants.size ? `${g.entrants.size} entrants` : null, STATE_NAMES[g.state],
                      g.mine ? 'your pool' : null].filter(Boolean).join(' · ')}
                    onClick={() => setGroupId(g.id)}>
              {g.label || g.name}
              {g.mine && <span className="tgb-you">You</span>}
            </button>
          ))}
          {hidden > 0 && !allPools && (
            <button type="button" className="tgb-pool tgb-pool--more" onClick={showAllPools}>
              All {Math.max(phase.groupTotal, phase.groups.length)} pools
            </button>
          )}
          {hidden > 0 && allPools && listStatus !== 'error' && (
            <span className="tgb-pools-label" role="status">Loading {hidden} more pools…</span>
          )}
          {listStatus === 'error' && (
            <span className="tgb-pools-label" role="alert">
              The rest of the pool list didn't load.{' '}
              <button type="button" className="tg-link" onClick={() => onLoadPhasePools?.(phase.id)}>Try again</button>
            </span>
          )}
        </div>
      )}

      <div className="tgb-toolbar">
        <div className="tgb-where">
          <strong>{where}</strong>
          <span>
            {current.sets.length > 0 && `${current.entrants.size} entrants · `}
            {current.kind === 'rr' ? 'Round robin'
              : current.bracketType === 'DOUBLE_ELIMINATION' || current.sets.some((s) => (s.round ?? 0) < 0)
                ? 'Double elimination' : 'Single elimination'}
            {current.mine && ' · your pool'}
          </span>
        </div>
        {layout && (
          <div className="tgb-zoom" role="group" aria-label="Zoom">
            <button type="button" className="tgb-btn" aria-label="Zoom out" disabled={zoom <= MIN_ZOOM}
                    onClick={() => canvas.current?.zoomBy(1 / 1.25)}>−</button>
            <button type="button" className="tgb-btn tgb-zoom-level" aria-label="Reset zoom" title="Back to 100%"
                    onClick={() => canvas.current?.reset()}>{Math.round(zoom * 100)}%</button>
            <button type="button" className="tgb-btn" aria-label="Zoom in" disabled={zoom >= MAX_ZOOM}
                    onClick={() => canvas.current?.zoomBy(1.25)}>+</button>
            <button type="button" className="tgb-btn" title="Fit the bracket's width" onClick={() => canvas.current?.fit()}>Fit</button>
          </div>
        )}
        {playerInEvent && (
          <button type="button" className="tgb-btn tgb-btn--accent" onClick={() => jumpTo(event.me, false)}>Find me</button>
        )}
        <form className="tgb-search" onSubmit={(e) => { e.preventDefault(); findPlayer(query) }}>
          <input type="search" list={listId} value={query} aria-label="Find a player in this event"
                 placeholder="Find a player" onChange={(e) => { setQuery(e.target.value); setMiss('') }} />
          <datalist id={listId}>
            {entrants.map((e) => <option key={e.id} value={e.name} />)}
          </datalist>
          <button type="submit" className="tgb-btn">Go</button>
        </form>
        {tracedName && (
          <button type="button" className="tgb-trace" onClick={() => setTraced(null)} title="Stop tracing">
            Tracing {tracedName} ✕
          </button>
        )}
      </div>
      {miss && <p className="tgb-miss" role="status">{miss}</p>}
      {groupStatus === 'error' && current.sets.length > 0 && (
        <p className="tgb-miss" role="alert">The rest of {current.name} didn't load.{' '}
          <button type="button" className="tg-link" onClick={() => onLoadGroup?.(current.id)}>Try again</button>
        </p>
      )}

      {!current.sets.length ? (
        <div className="tgb-empty">
          {groupStatus === 'error' ? (
            <p role="alert">Couldn't load {current.name} from start.gg.{' '}
              <button type="button" className="tg-link" onClick={() => onLoadGroup?.(current.id)}>Try again</button>
            </p>
          ) : !current.loaded || groupStatus === 'loading' || loading ? (
            <p role="status">Loading {current.name} from start.gg…</p>
          ) : current.state === 1 || current.phase.state === 'CREATED' ? (
            <p role="status">{current.name} hasn't started yet.</p>
          ) : (
            <p role="status">No sets reported in {current.name} yet.</p>
          )}
        </div>
      ) : current.kind === 'rr'
        ? <RoundRobinGrid group={current} me={event.me} highlight={highlight} onHover={setHoverId}
                          replayMap={replayMap} onOpenSet={openSet} focus={focus} />
        : <BracketCanvas ref={canvas} layout={layout} groupKey={current.id} me={event.me} highlight={highlight}
                         onHover={setHoverId} replayMap={replayMap} onOpenSet={openSet} focus={focus} onZoom={setZoom} />}
    </div>
  )
}
