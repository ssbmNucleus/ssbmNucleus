// Sideways scrolling for a combo row's move chips (ComboMoves.jsx). Pure
// helpers, so the rules are testable without a DOM.

// Sub-pixel scroll offsets (zoom, fractional layout) count as "at the edge".
const EDGE_SLACK_PX = 1
const LINE_PX = 16

export const NO_EDGES = Object.freeze({ scrollable: false, start: false, end: false })

// Which sides of the strip hide chips. `scrollable` is false for a chain that
// fits, so a short combo gets no fade, cursor or scroll handling at all.
export function scrollEdges({ scrollLeft, scrollWidth, clientWidth }) {
  const max = scrollWidth - clientWidth
  if (!(max > EDGE_SLACK_PX)) return NO_EDGES
  return {
    scrollable: true,
    start: scrollLeft > EDGE_SLACK_PX,
    end: scrollLeft < max - EDGE_SLACK_PX,
  }
}

export const sameEdges = (a, b) =>
  a.scrollable === b.scrollable && a.start === b.start && a.end === b.end

// Pixels to move the strip for a vertical mouse wheel, or 0 to leave the
// event alone: sideways trackpad swipes and Shift+wheel scroll it natively,
// Ctrl+wheel is zoom, and at either end the page takes the wheel back.
export function wheelScrollDelta(
  { deltaX, deltaY, deltaMode, shiftKey, ctrlKey },
  { scrollLeft, scrollWidth, clientWidth },
) {
  if (ctrlKey || shiftKey) return 0
  if (Math.abs(deltaX) >= Math.abs(deltaY)) return 0
  const max = scrollWidth - clientWidth
  if (!(max > EDGE_SLACK_PX)) return 0
  const unit = deltaMode === 1 ? LINE_PX : deltaMode === 2 ? clientWidth : 1
  const delta = deltaY * unit
  if (delta < 0 && scrollLeft <= EDGE_SLACK_PX) return 0
  if (delta > 0 && scrollLeft >= max - EDGE_SLACK_PX) return 0
  return delta
}

// A wheel gesture belongs to whatever it started over: the first event after a
// pause picks the owner and later events keep it. Scrolling the page past a
// long combo then keeps scrolling the page instead of catching on the strip.
export function createWheelGestures(gapMs = 200) {
  let owner = null
  let lastAt = -Infinity
  return {
    note(target, at) {
      if (at - lastAt > gapMs) owner = target
      lastAt = at
    },
    owns: (target) => owner === target,
  }
}
