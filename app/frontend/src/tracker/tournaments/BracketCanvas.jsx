import { memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { key } from './bracketModel'
import { CARD_H, CARD_W, LANE_GAP, pathEdges, visibleItems, wirePath } from './bracketLayout'
import { upsetFactor } from './tournamentMath'

// One elimination bracket on a pannable, zoomable canvas. Only the cards and
// wires near the viewport are mounted (a 1,024-entrant bracket is ~2,000
// sets), round headers stick to the top of the viewport per lane, and the
// whole canvas pans by dragging. Geometry comes from bracketLayout.js; the
// zoom buttons live in BracketView's toolbar and drive this through `ref`.

export const MIN_ZOOM = 0.2
export const MAX_ZOOM = 1.6
const BAND = 160 // re-render only when the viewport crosses a 160px band
const clampZoom = (z) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z))

function splitName(name) {
  const text = name || ''
  const cut = text.lastIndexOf(' | ')
  return cut > 0 ? [text.slice(0, cut), text.slice(cut + 3)] : [null, text]
}

const scoreText = (score) => (score === -1 ? 'DQ' : score ?? '–')

const SetCard = memo(function SetCard({ box, mine, hot, flash, replays, onOpen, onHover }) {
  const s = box.set
  const done = s.winner_id != null
  const slots = s.slots || []
  const winner = slots.find((sl) => sl.entrant_id != null && key(sl.entrant_id) === key(s.winner_id))
  const loser = slots.find((sl) => sl !== winner)
  const dq = slots.some((sl) => sl.score === -1)
  const uf = done && !dq && winner && loser ? upsetFactor(winner.seed, loser.seed) : 0
  const label = `${s.round_text || 'Set'} ${s.identifier || ''}: ${slots.map((sl) =>
    `${sl.name || 'TBD'} ${scoreText(sl.score)}`).join(', ')}${replays ? `, ${replays} local replays` : ''}`
  return (
    <button
      type="button"
      className={`tgb-set tgb-set--watch${mine ? ' tgb-set--mine' : ''}${done ? '' : ' tgb-set--open'}${flash ? ' tgb-set--flash' : ''}`}
      style={{ left: box.x, top: box.y }}
      data-set-id={box.id}
      aria-label={label}
      title={replays ? `${replays} local replay${replays > 1 ? 's' : ''} — open set details` : 'Open set details'}
      onClick={() => onOpen(s)}
    >
      {s.identifier && <span className="tgb-id" aria-hidden="true">{s.identifier}</span>}
      {[0, 1].map((i) => {
        const sl = slots[i]
        const won = done && sl && sl === winner
        const [prefix, tag] = splitName(sl?.name)
        return (
          <span
            key={i}
            className={`tgb-slot${won ? ' tgb-slot--win' : ''}${done && !won ? ' tgb-slot--lose' : ''}${hot === i ? ' tgb-slot--hover' : ''}`}
            onMouseEnter={() => onHover(key(sl?.entrant_id))}
            onMouseLeave={() => onHover(null)}
          >
            <span className="tgb-seed">{sl?.seed ?? ''}</span>
            <span className="tgb-name">
              {prefix && <span className="tgb-prefix">{prefix}</span>}
              {sl?.entrant_id != null ? tag : <span className="tgb-tbd">TBD</span>}
            </span>
            <span className={`tgb-score${sl?.score === -1 ? ' tgb-score--dq' : ''}`}>{scoreText(sl?.score)}</span>
          </span>
        )
      })}
      {uf > 0 && <span className="tgb-uf" title={`Upset factor ${uf}: seed ${winner.seed} beat seed ${loser.seed}`}>UF {uf}</span>}
      {replays > 0 && <span className="tgb-play" aria-hidden="true">▶</span>}
    </button>
  )
})

export default function BracketCanvas({ ref, layout, groupKey, me, highlight, onHover, replayMap, onOpenSet, focus, onZoom }) {
  const viewport = useRef(null)
  const zoomRef = useRef(1)
  const [zoom, setZoom] = useState(1)
  const [view, setView] = useState({ x: 0, y: 0, w: 1600, h: 960 })
  const [flash, setFlash] = useState(null)
  const [dragging, setDragging] = useState(false)
  const pending = useRef(null)
  const frame = useRef(0)
  const drag = useRef(null)
  const swallowClick = useRef(false)

  const measure = useCallback(() => {
    const el = viewport.current
    if (!el) return
    const z = zoomRef.current
    const next = {
      x: Math.floor(el.scrollLeft / z / BAND) * BAND,
      y: Math.floor(el.scrollTop / z / BAND) * BAND,
      w: (Math.ceil(el.clientWidth / z / BAND) + 1) * BAND,
      h: (Math.ceil(el.clientHeight / z / BAND) + 1) * BAND,
    }
    setView((prev) => (prev.x === next.x && prev.y === next.y && prev.w === next.w && prev.h === next.h ? prev : next))
  }, [])

  const onScroll = () => {
    if (frame.current) return
    frame.current = requestAnimationFrame(() => { frame.current = 0; measure() })
  }
  useEffect(() => () => cancelAnimationFrame(frame.current), [])

  useEffect(() => {
    const el = viewport.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(() => measure())
    observer.observe(el)
    return () => observer.disconnect()
  }, [measure])

  // another pool starts at its top-left corner; later pages of the same
  // pool (progressive loading) keep the scroll position
  useLayoutEffect(() => {
    const el = viewport.current
    if (el) { el.scrollLeft = 0; el.scrollTop = 0 }
  }, [groupKey])
  useLayoutEffect(() => { measure() }, [layout, measure])

  const userZoomed = useRef(false)
  const applyZoom = useCallback((value, anchor) => {
    const el = viewport.current
    if (!el) return
    const old = zoomRef.current
    const z = clampZoom(Math.round(value * 100) / 100)
    if (z === old) return
    const ax = anchor?.x ?? el.clientWidth / 2
    const ay = anchor?.y ?? el.clientHeight / 2
    pending.current = {
      left: ((el.scrollLeft + ax) / old) * z - ax,
      top: ((el.scrollTop + ay) / old) * z - ay,
    }
    zoomRef.current = z
    setZoom(z)
  }, [])

  useLayoutEffect(() => {
    const el = viewport.current
    if (el && pending.current) {
      el.scrollLeft = pending.current.left
      el.scrollTop = pending.current.top
      pending.current = null
    }
    measure()
    onZoom?.(zoom)
  }, [zoom, measure, onZoom])

  useImperativeHandle(ref, () => ({
    zoomBy: (factor) => { userZoomed.current = true; applyZoom(zoomRef.current * factor) },
    reset: () => { userZoomed.current = true; applyZoom(1) },
    fit: () => {
      const el = viewport.current
      userZoomed.current = true
      if (el && layout.width) applyZoom(Math.min(1, (el.clientWidth - 4) / layout.width), { x: 0, y: 0 })
    },
  }), [applyZoom, layout])

  // a bracket that is only a little wider than the window (a local, a pool)
  // opens shrunk to fit; big ones open at 100% until the user picks a zoom
  useLayoutEffect(() => {
    const el = viewport.current
    if (!el || userZoomed.current || !layout.width) return
    const fits = (el.clientWidth - 4) / layout.width
    applyZoom(fits >= 0.75 ? Math.min(1, fits) : 1, { x: 0, y: 0 })
  }, [groupKey, layout.width, applyZoom])

  useEffect(() => {
    const el = viewport.current
    if (!el) return undefined
    const onWheel = (event) => {
      if (!event.ctrlKey) return
      event.preventDefault()
      const rect = el.getBoundingClientRect()
      userZoomed.current = true
      applyZoom(zoomRef.current * (event.deltaY < 0 ? 1.1 : 1 / 1.1),
        { x: event.clientX - rect.left, y: event.clientY - rect.top })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [applyZoom])

  // "Find me" / "find a player": centre their set and flash it (once per
  // request; a request waits for the page that holds the set)
  const applied = useRef(null)
  const flashTimer = useRef(0)
  useEffect(() => () => clearTimeout(flashTimer.current), [])
  useEffect(() => {
    const el = viewport.current
    const box = focus && applied.current !== focus.nonce && layout.boxes.get(focus.setId)
    if (!el || !box) return undefined
    applied.current = focus.nonce
    const z = zoomRef.current
    el.scrollLeft = (box.x + CARD_W / 2) * z - el.clientWidth / 2
    el.scrollTop = (box.lane.top + box.y + CARD_H / 2) * z - el.clientHeight / 2
    measure()
    setFlash(box.id)
    clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => setFlash(null), 1800)
    return undefined
  }, [focus, layout, measure])

  const onPointerDown = (event) => {
    if (event.button !== 0 || event.pointerType === 'touch') return
    const el = viewport.current
    drag.current = { x: event.clientX, y: event.clientY, left: el.scrollLeft, top: el.scrollTop, moved: false, id: event.pointerId }
  }
  const onPointerMove = (event) => {
    const d = drag.current
    if (!d) return
    const dx = event.clientX - d.x
    const dy = event.clientY - d.y
    if (!d.moved) {
      if (Math.abs(dx) + Math.abs(dy) < 6) return
      d.moved = true
      setDragging(true)
      viewport.current.setPointerCapture?.(d.id)
    }
    viewport.current.scrollLeft = d.left - dx
    viewport.current.scrollTop = d.top - dy
  }
  const endDrag = () => {
    const d = drag.current
    drag.current = null
    if (d?.moved) {
      swallowClick.current = true
      setDragging(false)
      setTimeout(() => { swallowClick.current = false }, 0)
    }
  }

  const visible = useMemo(() => visibleItems(layout, view, 320), [layout, view])
  const contentHeight = Math.ceil(layout.height * zoom) + 20

  return (
    <div className="tgb-frame">
      <div
        ref={viewport}
        className={`tgb-viewport${dragging ? ' is-dragging' : ''}`}
        style={{ height: contentHeight }}
        tabIndex={0}
        aria-label="Bracket. Drag or scroll to pan, Ctrl and scroll to zoom."
        onScroll={onScroll}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onClickCapture={(event) => {
          if (!swallowClick.current) return
          swallowClick.current = false
          event.stopPropagation()
          event.preventDefault()
        }}
      >
        <div className="tgb-canvas" style={{ zoom, width: layout.width, height: layout.height }}>
          {visible.map(({ lane, boxes, edges, exits }) => {
            const hot = highlight ? pathEdges(lane, edges, highlight) : []
            const own = me ? pathEdges(lane, edges, me) : []
            return (
              <section
                key={lane.name}
                className={`tgb-lane tgb-lane--${lane.name}`}
                style={{ width: layout.width, height: lane.height, marginBottom: LANE_GAP }}
                aria-label={lane.name === 'losers' ? 'Losers bracket' : 'Winners bracket'}
              >
                <div className="tgb-lane-head" style={{ width: layout.width }}>
                  {lane.columns.map((c) => (
                    <span key={c.index} className="tgb-col-head" style={{ left: c.x, width: CARD_W }}>
                      <strong>{c.title}</strong>
                      {c.bestOf && <small>{c.bestOf}</small>}
                    </span>
                  ))}
                </div>
                <svg className="tgb-wires" width={lane.width} height={lane.height} aria-hidden="true">
                  <path d={wirePath(edges)} />
                  {own.length > 0 && <path className="tgb-wire--mine" d={wirePath(own)} />}
                  {hot.length > 0 && <path className="tgb-wire--hot" d={wirePath(hot)} />}
                </svg>
                {exits.map((x) => (
                  <span key={x.id} className="tgb-exit" style={{ left: x.x, top: x.y }}>{x.label}</span>
                ))}
                {boxes.map((b) => {
                  const hotSlot = highlight == null ? -1 : b.entrants.indexOf(highlight)
                  return (
                    <SetCard
                      key={b.id}
                      box={b}
                      mine={me != null && b.entrants.includes(me)}
                      hot={hotSlot}
                      flash={flash === b.id}
                      replays={replayMap?.get(b.id)?.length || 0}
                      onOpen={onOpenSet}
                      onHover={onHover}
                    />
                  )
                })}
              </section>
            )
          })}
        </div>
      </div>
    </div>
  )
}
