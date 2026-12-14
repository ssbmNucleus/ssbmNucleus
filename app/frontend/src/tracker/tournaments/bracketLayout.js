// Geometry for one elimination phase group, laid out the way start.gg draws
// brackets: winners lane above losers lane, one column per round, every set
// vertically centred on the sets that feed it (a set with one feeder sits
// level with it; sets without feeders take the next free row in tree order),
// elbow connectors from feeder to set, and a pill where a pool's winners
// leave for the next phase. Pure and unit tested; BracketCanvas only draws it
// and asks visibleItems() for what is on screen.
import { idCmp, key } from './bracketModel.js'

export const CARD_W = 190
export const CARD_H = 46
export const COL_GAP = 40
export const ROW_GAP = 12
export const HEAD_H = 34
export const PAD = 14
export const LANE_GAP = 18
export const EXIT_W = 96
export const PITCH_X = CARD_W + COL_GAP
export const PITCH_Y = CARD_H + ROW_GAP

const sideOf = (s) => ((s.round ?? 0) < 0 ? 'losers' : 'winners')
const entrantsOf = (s) => (s.slots || []).map((sl) => key(sl.entrant_id))

/** Per set, per slot: the set that fed it ({ id, cross } — cross = it came
 * over from the other lane, a losers drop or the grand final), or null for a
 * seed / bye. Uses the proxy's prereq ids; without them (old caches, partial
 * data) it follows the entrant back to their previous set. */
export function resolveFeeders(sets) {
  const byId = new Map(sets.map((s) => [key(s.id), s]))
  const byEntrant = new Map()
  for (const s of sets) {
    for (const e of entrantsOf(s)) {
      if (e == null) continue
      if (!byEntrant.has(e)) byEntrant.set(e, [])
      byEntrant.get(e).push(s)
    }
  }
  const infer = (s, e) => {
    const r = Math.abs(s.round ?? 0)
    const side = sideOf(s)
    const lost = (p) => p.winner_id != null && key(p.winner_id) !== e
    let previous = null // their latest earlier set in this lane
    let dropped = null // the winners set they lost
    let lostEarlier = false
    let lastLosers = null
    for (const p of byEntrant.get(e) || []) {
      if (p === s) continue
      const pr = Math.abs(p.round ?? 0)
      const pSide = sideOf(p)
      if (pSide === side && pr < r && (!previous || pr > Math.abs(previous.round ?? 0))) previous = p
      if (pSide === 'winners' && lost(p)) {
        dropped = p
        if (side === 'winners' && pr < r) lostEarlier = true
      }
      if (pSide === 'losers' && (!lastLosers || pr > Math.abs(lastLosers.round ?? 0))) lastLosers = p
    }
    if (previous && !lost(previous)) return { id: key(previous.id), cross: false }
    // a losers set's entrant dropped from the winners set they lost; a grand
    // final's losers-side entrant came up from their last losers set
    if (side === 'losers' && !previous && dropped) return { id: key(dropped.id), cross: true }
    if (side === 'winners' && lostEarlier && lastLosers) return { id: key(lastLosers.id), cross: true }
    return null
  }
  const out = new Map()
  for (const s of sets) {
    out.set(key(s.id), (s.slots || []).map((sl) => {
      if (sl.prereq_type === 'set') {
        const f = byId.get(key(sl.prereq_id))
        return f ? { id: key(f.id), cross: sideOf(f) !== sideOf(s) } : null
      }
      if (sl.prereq_type) return null // seed / bye
      const e = key(sl.entrant_id)
      return e == null ? null : infer(s, e)
    }))
  }
  return out
}

function columnTitle(list, laneName, round) {
  const counts = new Map()
  for (const s of list) if (s.round_text) counts.set(s.round_text, (counts.get(s.round_text) || 0) + 1)
  let best = null
  for (const [text, n] of counts) if (!best || n > counts.get(best)) best = text
  return best || (laneName === 'losers' ? `Losers Round ${round}` : `Round ${round}`)
}

/** "Bo3" / "Bo5" when every finished, non-DQ set in the round was won with
 * the same game count; null when it can't be told. */
export function inferBestOf(list) {
  let wins = null
  for (const s of list) {
    if (s.winner_id == null) continue
    const scores = (s.slots || []).map((sl) => sl.score)
    if (scores.some((v) => v == null || v < 0)) continue
    const top = Math.max(...scores)
    if (top < 1) continue
    if (wins == null) wins = top
    else if (wins !== top) return null
  }
  return wins ? `Bo${wins * 2 - 1}` : null
}

function layoutLane(name, laneSets, feeders, exitLabel) {
  const ids = new Set(laneSets.map((s) => key(s.id)))
  const byId = new Map(laneSets.map((s) => [key(s.id), s]))
  const sameFeeders = new Map()
  for (const s of laneSets) {
    const list = []
    for (const f of feeders.get(key(s.id)) || []) {
      if (f && !f.cross && ids.has(f.id) && f.id !== key(s.id) && !list.includes(f.id)) list.push(f.id)
    }
    sameFeeders.set(key(s.id), list)
  }
  const fed = new Set([...sameFeeders.values()].flat())
  const rounds = [...new Set(laneSets.map((s) => Math.abs(s.round ?? 0)))].sort((a, b) => a - b)
  const colOf = new Map(rounds.map((r, i) => [r, i]))

  // roots (sets nothing in this lane continues from) in the order of the
  // first-round sets under them, so partial brackets keep top-to-bottom order
  const firstLeaf = new Map()
  const leafOf = (id, seen = new Set()) => {
    if (firstLeaf.has(id)) return firstLeaf.get(id)
    if (seen.has(id)) return byId.get(id)?.identifier || ''
    seen.add(id)
    const fs = sameFeeders.get(id)
    let best = byId.get(id)?.identifier || ''
    if (fs.length) {
      best = null
      for (const f of fs) {
        const leaf = leafOf(f, seen)
        if (best == null || idCmp(leaf, best) < 0) best = leaf
      }
    }
    firstLeaf.set(id, best)
    return best
  }
  const roots = laneSets.filter((s) => !fed.has(key(s.id)))
    .sort((a, b) => idCmp(leafOf(key(a.id)), leafOf(key(b.id))) || idCmp(a.identifier, b.identifier))

  const row = new Map()
  let next = 0
  const visit = (id) => {
    if (row.has(id)) return row.get(id)
    row.set(id, NaN) // cycle guard for malformed data
    const ys = sameFeeders.get(id).map(visit).filter(Number.isFinite)
    const y = ys.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : next++
    row.set(id, y)
    return y
  }
  for (const r of roots) visit(key(r.id))
  for (const s of laneSets) if (!Number.isFinite(row.get(key(s.id)))) row.set(key(s.id), next++)

  // never let two sets of one column overlap (only malformed data gets here)
  const byCol = new Map()
  for (const s of laneSets) {
    const c = colOf.get(Math.abs(s.round ?? 0))
    if (!byCol.has(c)) byCol.set(c, [])
    byCol.get(c).push(s)
  }
  for (const list of byCol.values()) {
    list.sort((a, b) => row.get(key(a.id)) - row.get(key(b.id)))
    for (let i = 1; i < list.length; i += 1) {
      const prev = row.get(key(list[i - 1].id))
      if (row.get(key(list[i].id)) < prev + 1) row.set(key(list[i].id), prev + 1)
    }
  }

  const maxRow = Math.max(0, ...row.values())
  const lastCol = rounds.length - 1
  const columns = rounds.map((round, i) => {
    const list = byCol.get(i) || []
    return { index: i, round, x: PAD + i * PITCH_X, title: columnTitle(list, name, round), bestOf: inferBestOf(list) }
  })
  const boxes = laneSets.map((s) => {
    const col = colOf.get(Math.abs(s.round ?? 0))
    return {
      id: key(s.id),
      set: s,
      col,
      x: PAD + col * PITCH_X,
      y: HEAD_H + PAD + row.get(key(s.id)) * PITCH_Y,
      entrants: entrantsOf(s),
    }
  })
  const boxOf = new Map(boxes.map((b) => [b.id, b]))
  const edges = []
  for (const b of boxes) {
    for (const f of sameFeeders.get(b.id)) {
      const from = boxOf.get(f)
      edges.push({
        from: f,
        to: b.id,
        x1: from.x + CARD_W,
        y1: from.y + CARD_H / 2,
        x2: b.x,
        y2: b.y + CARD_H / 2,
      })
    }
  }
  const exits = exitLabel
    ? boxes.filter((b) => !fed.has(b.id) && b.col === lastCol)
      .map((b) => ({ id: b.id, x: b.x + CARD_W + 12, y: b.y + CARD_H / 2, label: exitLabel }))
    : []
  const width = PAD * 2 + rounds.length * PITCH_X - COL_GAP + (exits.length ? EXIT_W + 12 : 0)
  const height = HEAD_H + PAD * 2 + (maxRow + 1) * PITCH_Y - ROW_GAP
  return { name, columns, boxes, edges, exits, width, height }
}

/** Lay out an elimination group. `exitLabel` names the next phase for the
 * pills on a pool's exit sets (null in the final phase). */
export function layoutElimination(sets, { exitLabel = null } = {}) {
  const feeders = resolveFeeders(sets)
  const lanes = []
  for (const name of ['winners', 'losers']) {
    const laneSets = sets.filter((s) => sideOf(s) === name)
    if (laneSets.length) lanes.push(layoutLane(name, laneSets, feeders, exitLabel))
  }
  let top = 0
  for (const lane of lanes) {
    lane.top = top
    top += lane.height + LANE_GAP
  }
  const width = Math.max(0, ...lanes.map((l) => l.width))
  const boxes = new Map()
  for (const lane of lanes) for (const b of lane.boxes) boxes.set(b.id, { ...b, lane })
  return { lanes, width, height: Math.max(0, top - LANE_GAP), boxes, feeders, setCount: sets.length }
}

/** What intersects the canvas rectangle (canvas units, unzoomed), padded by
 * `overscan`, per lane: the only cards and wires the canvas mounts. */
export function visibleItems(layout, rect, overscan = 300) {
  const x0 = rect.x - overscan
  const x1 = rect.x + rect.w + overscan
  return layout.lanes.map((lane) => {
    const y0 = rect.y - overscan - lane.top
    const y1 = rect.y + rect.h + overscan - lane.top
    if (y1 < 0 || y0 > lane.height) return { lane, boxes: [], edges: [], exits: [] }
    const boxes = lane.boxes.filter((b) => b.x + CARD_W >= x0 && b.x <= x1 && b.y + CARD_H >= y0 && b.y <= y1)
    const edges = lane.edges.filter((e) => Math.max(e.x1, e.x2) >= x0 && Math.min(e.x1, e.x2) <= x1
      && Math.max(e.y1, e.y2) >= y0 && Math.min(e.y1, e.y2) <= y1)
    const exits = lane.exits.filter((e) => e.x <= x1 && e.x + EXIT_W >= x0 && e.y >= y0 && e.y <= y1)
    return { lane, boxes, edges, exits }
  })
}

/** SVG path data for a list of connectors: feeder edge -> mid gap -> set. */
export function wirePath(edges) {
  let d = ''
  for (const e of edges) {
    const mid = e.x1 + (e.x2 - e.x1) / 2
    d += `M${e.x1} ${e.y1}H${mid}V${e.y2}H${e.x2}`
  }
  return d
}

/** Connectors an entrant travelled along (both ends are their sets). */
export function pathEdges(lane, edges, entrantId) {
  const e = key(entrantId)
  if (e == null) return []
  const byId = new Map(lane.boxes.map((b) => [b.id, b]))
  return edges.filter((edge) => byId.get(edge.from)?.entrants.includes(e) && byId.get(edge.to)?.entrants.includes(e))
}

/** Where each set's winner and loser go next ("Advances to" in set details). */
export function advancesFrom(layout, setId) {
  const id = key(setId)
  const out = []
  for (const [toId, slots] of layout.feeders) {
    slots.forEach((f, i) => {
      if (!f || f.id !== id) return
      const to = layout.boxes.get(toId)?.set
      const from = layout.boxes.get(id)?.set
      if (!to || !from) return
      const entrant = key(to.slots?.[i]?.entrant_id)
      const outcome = entrant != null && from.winner_id != null
        ? (key(from.winner_id) === entrant ? 'Winner' : 'Loser')
        : (f.cross && sideOf(from) === 'winners' ? 'Loser' : 'Winner')
      if (!out.some((o) => o.outcome === outcome && o.set === to)) out.push({ outcome, set: to })
    })
  }
  return out.sort((a, b) => (a.outcome === 'Winner' ? -1 : 1) - (b.outcome === 'Winner' ? -1 : 1))
}
