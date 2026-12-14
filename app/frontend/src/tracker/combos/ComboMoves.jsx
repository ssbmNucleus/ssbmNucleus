import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { moveName } from '../../shared/data/meleeNames'
import { createWheelGestures, NO_EDGES, sameEdges, scrollEdges, wheelScrollDelta } from './comboMovesScroll'

// A mouse press only becomes a drag past this distance.
const DRAG_THRESHOLD_PX = 4

// One passive capture listener for every strip: records which strip (if any)
// each wheel gesture started over. Capture on window runs before the strip's
// own listener sees the event.
const gestures = createWheelGestures()
let trackingWheel = false
function trackWheelGestures() {
  if (trackingWheel) return
  trackingWheel = true
  window.addEventListener('wheel', (e) => {
    gestures.note(e.target instanceof Element ? e.target.closest('.combo-seq') : null, e.timeStamp)
  }, { capture: true, passive: true })
}

// A combo's moves as a chip chain: [Dair] → [Down B] → [Dair ×2]. A chain too
// long for the row scrolls sideways inside its own box (mouse wheel, drag,
// trackpad) with a fade on each clipped side; one that fits is left as is.
export default function ComboMoves({ moves, title }) {
  const ref = useRef(null)
  const trackRef = useRef(null)
  const drag = useRef(null)
  const [edges, setEdges] = useState(NO_EDGES)
  const [dragging, setDragging] = useState(false)

  const measure = useCallback(() => {
    const el = ref.current
    if (!el) return
    const next = scrollEdges(el)
    setEdges((prev) => (sameEdges(prev, next) ? prev : next))
  }, [])

  // The box (row width) and the chips (late fonts) can each change size.
  useLayoutEffect(() => {
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(measure)
    observer.observe(ref.current)
    observer.observe(trackRef.current)
    return () => observer.disconnect()
  }, [measure, moves])

  // Non-passive, so a vertical wheel can be turned into a sideways scroll.
  useEffect(() => {
    const el = ref.current
    trackWheelGestures()
    const onWheel = (e) => {
      if (!gestures.owns(el)) return
      const delta = wheelScrollDelta(e, el)
      if (!delta) return
      e.preventDefault()
      el.scrollLeft += delta
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [])

  // Mouse drag to scroll; touch already pans the overflow natively.
  const onPointerDown = (e) => {
    if (e.pointerType !== 'mouse' || e.button !== 0 || !edges.scrollable) return
    drag.current = { id: e.pointerId, x: e.clientX, left: ref.current.scrollLeft, moved: false }
  }
  const onPointerMove = (e) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    const dx = e.clientX - d.x
    if (!d.moved) {
      if (Math.abs(dx) < DRAG_THRESHOLD_PX) return
      d.moved = true
      ref.current.setPointerCapture(e.pointerId)
      setDragging(true)
    }
    ref.current.scrollLeft = d.left - dx
  }
  const endDrag = (e) => {
    if (drag.current?.id !== e.pointerId) return
    drag.current = null
    setDragging(false)
  }

  const className = ['combo-seq', 'hide-scrollbar',
    edges.scrollable && 'is-scrollable',
    edges.start && 'is-clipped-start',
    edges.end && 'is-clipped-end',
    dragging && 'is-dragging',
  ].filter(Boolean).join(' ')

  return (
    <div ref={ref} className={className} title={title} onScroll={measure}
         onPointerDown={onPointerDown} onPointerMove={onPointerMove}
         onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag}>
      <div ref={trackRef} className="combo-seq-track">
        {(moves || []).map((m, k) => (
          <Fragment key={k}>
            {k > 0 && <span className="combo-seq-arrow">→</span>}
            <span className="combo-move">
              {moveName(m.move_id)}
              {m.hits > 1 && <span className="combo-move-hits">×{m.hits}</span>}
            </span>
          </Fragment>
        ))}
      </div>
    </div>
  )
}
