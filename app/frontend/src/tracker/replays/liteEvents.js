// The Watch Lite side list: the game's combos and kills in play order. Built
// from what the viewer already holds, so it costs no request: the 1v1
// conversion sidecar (bundle.conversions, the rows the timeline strip paints)
// and the stock track (frames.stk) for stock losses, which doubles and FFA
// games have too. A conversion that ends in a stock loss is that kill's entry;
// a stock lost with no conversion on it (a self-destruct, or a hit the victim
// escaped before dying) gets its own row. Pure: no DOM, no network.

export const LEAD_IN = 30          // frames shown before a combo when jumping to it
export const DEATH_LEAD_IN = 120   // a stock loss on its own: show what led up to it
const KILL_MATCH = 3               // frames between a killing conversion's end and the stock drop

export function gameEvents(bundle) {
  const meta = bundle && bundle.meta, f = bundle && bundle.frames
  if (!meta || !f || !(meta.n > 0)) return []
  const n = meta.n, sf0 = meta.start_frame
  const toIdx = (sf) => Math.max(0, Math.min(n - 1, sf - sf0))
  const pctAt = (i, idx) => (f.pct && f.pct[i] ? f.pct[i][Math.max(0, Math.min(n - 1, idx))] : null)

  const events = []
  for (const key of Object.keys(bundle.conversions || {})) {
    const actor = Number(key)
    for (const c of bundle.conversions[key] || []) {
      const ev = c.evidence || {}
      const killed = !!ev.killed
      if (!killed && (ev.hits || 0) < 2) continue          // a lone poke, not a combo
      const target = c.roles && c.roles.target_port != null ? c.roles.target_port : 1 - actor
      const idx = toIdx(c.start_frame), endIdx = toIdx(c.end_frame)
      const startPct = pctAt(target, idx - 1)
      events.push({
        kind: killed ? 'kill' : 'combo', actor, target, idx, endIdx,
        damage: Number(ev.damage) || 0, hits: ev.hits || 0,
        moves: ev.move_chain || ev.opener || '', killMove: ev.kill_move || null,
        startPct, endPct: startPct == null ? null : startPct + (Number(ev.damage) || 0),
      })
    }
  }

  // Stock losses: each one a killing conversion explains is already listed.
  for (let i = 0; i < meta.players.length; i++) {
    const stk = f.stk && f.stk[i]
    if (!stk) continue
    for (let k = 1; k < n; k++) {
      if (!(stk[k] < stk[k - 1])) continue
      const kill = events.find((e) => e.kind === 'kill' && e.target === i && !e.death
        && Math.abs(e.endIdx - k) <= KILL_MATCH)
      const pct = pctAt(i, k - 1)
      if (kill) { kill.death = k; kill.endPct = pct; continue }
      events.push({ kind: 'death', actor: null, target: i, idx: k, endIdx: k, death: k, endPct: pct })
    }
  }
  return events.sort((a, b) => a.idx - b.idx || (a.actor ?? a.target) - (b.actor ?? b.target))
}

// Where a click on an entry puts the playhead.
export function jumpIndex(event) {
  return Math.max(0, event.idx - (event.kind === 'death' ? DEATH_LEAD_IN : LEAD_IN))
}

// The entry playing at frame row `idx` (the latest-starting one whose lead-in
// has begun and which has not finished), or -1.
export function activeEvent(events, idx) {
  let hit = -1
  for (let k = 0; k < events.length; k++) {
    const e = events[k]
    if (jumpIndex(e) <= idx && idx <= e.endIdx) hit = k
  }
  return hit
}

// Game clock for a Slippi frame: elapsed time from GO, m:ss.
export function gameClock(slippiFrame) {
  const sec = Math.max(0, slippiFrame) / 60
  return `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`
}
