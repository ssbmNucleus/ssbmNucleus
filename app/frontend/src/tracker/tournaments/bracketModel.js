// Pure model behind the in-app start.gg bracket (BracketView): the proxy's
// flat `event-sets` list becomes phases -> phase groups (pools), each group
// typed as an elimination bracket or a round robin, plus the picks the view
// needs (which pool to open, the player's pools first, round-robin grid).
// No React, no network: everything here is unit tested.

const label = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })
export const key = (value) => (value == null ? null : String(value))

/** Bracket identifiers run A..Z then AA..: shorter sorts first, then lexical. */
export function idCmp(a, b) {
  const x = a || ''
  const y = b || ''
  return x.length - y.length || (x < y ? -1 : x > y ? 1 : 0)
}

/** 'elim' (single/double elimination) or 'rr' (round robin). A set-to-set
 * prereq or a losers round means elimination; otherwise an entrant who did
 * not win a set but plays a later round can only be round robin. */
export function groupKind(sets) {
  if (sets.some((s) => (s.round ?? 0) < 0)) return 'elim'
  if (sets.some((s) => (s.slots || []).some((sl) => sl.prereq_type === 'set'))) return 'elim'
  const ordered = sets.slice().sort((a, b) => (a.round ?? 0) - (b.round ?? 0))
  const notWon = new Map() // entrant -> earliest round they failed to win
  for (const s of ordered) {
    const r = s.round ?? 0
    for (const sl of s.slots || []) {
      const e = key(sl.entrant_id)
      if (e == null) continue
      if (notWon.has(e) && notWon.get(e) < r) return 'rr'
    }
    for (const sl of s.slots || []) {
      const e = key(sl.entrant_id)
      if (e != null && key(s.winner_id) !== e && !notWon.has(e)) notWon.set(e, r)
    }
  }
  return 'elim'
}

const RR_TYPES = new Set(['ROUND_ROBIN', 'SWISS'])
const ELIM_TYPES = new Set(['SINGLE_ELIMINATION', 'DOUBLE_ELIMINATION'])

/** Group the proxy's sets into ordered phases and phase groups. With the
 * event's phase list (`phases`, from event-phases) every phase and pool is
 * listed, sets or not; `loaded` ('all' or a set of pool ids) says which
 * pools' sets are complete, and `myGroupIds` marks the player's pools. */
export function buildEvent(sets, { myEntrantId = null, phases: listed = null, loaded = 'all', myGroupIds = [] } = {}) {
  const me = key(myEntrantId)
  const ownIds = new Set(myGroupIds.map(key))
  const phases = new Map()
  const groups = new Map()
  const addGroup = (phase, groupId, fields) => {
    const group = { id: groupId, label: '', phase, sets: [], entrants: new Map(), mine: false, ...fields }
    groups.set(groupId, group)
    phase.groups.push(group)
    return group
  }
  for (const p of listed || []) {
    const phase = {
      key: `id:${p.id}`, id: key(p.id), name: p.name || 'Bracket', order: p.order ?? 0, groups: [], mine: false,
      state: p.state ?? null, bracketType: p.bracket_type ?? null,
      groupTotal: Math.max(p.groups_total ?? 0, p.group_count ?? 0, (p.groups || []).length),
    }
    phases.set(phase.key, phase)
    for (const g of p.groups || []) {
      addGroup(phase, key(g.id), { label: g.label || '', state: g.state ?? null, bracketType: g.bracket_type ?? p.bracket_type ?? null })
    }
  }
  const listedPhase = (pg) => [...phases.values()].find((p) => p.id != null
    && (pg.order != null ? p.order === pg.order : p.name === pg.phase))
  for (const s of sets || []) {
    const pg = s.pg || {}
    const groupId = key(pg.id) ?? `phase:${pg.order ?? 0}|${pg.phase ?? ''}`
    let group = groups.get(groupId)
    if (!group) {
      const phaseKey = `${pg.order ?? 0}|${pg.phase ?? ''}`
      let phase = listedPhase(pg) || phases.get(phaseKey)
      if (!phase) {
        phase = { key: phaseKey, name: pg.phase || 'Bracket', order: pg.order ?? 0, groups: [], mine: false }
        phases.set(phaseKey, phase)
      }
      group = addGroup(phase, groupId, { label: pg.label || '' })
    }
    group.sets.push(s)
    for (const sl of s.slots || []) {
      const e = key(sl.entrant_id)
      if (e != null && !group.entrants.has(e)) group.entrants.set(e, { id: e, name: sl.name || '', seed: sl.seed ?? null })
    }
  }
  const ordered = [...phases.values()].sort((a, b) => a.order - b.order || label.compare(a.name, b.name))
  const complete = (groupId) => !listed || loaded === 'all' || Boolean(loaded?.has?.(groupId))
  for (const phase of ordered) {
    phase.groups.sort((a, b) => label.compare(a.label, b.label))
    phase.groupTotal = Math.max(phase.groupTotal ?? 0, phase.groups.length)
    for (const group of phase.groups) {
      group.kind = RR_TYPES.has(group.bracketType) ? 'rr'
        : ELIM_TYPES.has(group.bracketType) ? 'elim' : groupKind(group.sets)
      group.mine = (me != null && group.entrants.has(me)) || ownIds.has(group.id)
      group.loaded = complete(group.id)
      group.name = phase.groupTotal > 1 || (group.label && group.label !== '1') ? `Pool ${group.label}` : phase.name
      if (group.mine) phase.mine = true
    }
  }
  ordered.forEach((phase, i) => { phase.next = ordered[i + 1] || null })
  return { phases: ordered, groups, me }
}

/** Pools in picker order: the player's own first, then the rest by label. */
export function pickerGroups(phase) {
  return phase.groups.filter((g) => g.mine).concat(phase.groups.filter((g) => !g.mine))
}

/** The pool chips to show: every pool, or (for phases with many pools and
 * the list collapsed) your pools, the open one and the first `limit`, with
 * the count of the rest behind an "All N pools" button. */
export function pickerChips(phase, current, { expanded = false, limit = 12 } = {}) {
  const ordered = pickerGroups(phase)
  const total = Math.max(phase.groupTotal ?? 0, ordered.length) // the phase list may know more pools
  if (expanded || total <= limit + 4) return { chips: ordered, hidden: total - ordered.length }
  const chips = ordered.filter((g, i) => g.mine || g === current || i < limit)
  return { chips, hidden: total - chips.length }
}

/** The group the view opens on: the player's deepest phase, else `prefer`
 * (the pool the loader opened), else the deepest phase with sets, else the
 * last phase's first group (top 8 / the final bracket). */
export function initialGroupId(event, prefer = null) {
  for (let i = event.phases.length - 1; i >= 0; i -= 1) {
    const own = event.phases[i].groups.find((g) => g.mine)
    if (own) return own.id
  }
  if (prefer != null && event.groups.has(key(prefer))) return key(prefer)
  for (let i = event.phases.length - 1; i >= 0; i -= 1) {
    const played = event.phases[i].groups.find((g) => g.sets.length)
    if (played) return played.id
  }
  const last = event.phases[event.phases.length - 1]
  return last?.groups[0]?.id ?? null
}

/** The phase group to show for an entrant (find a player / find me):
 * prefer the current phase, else their deepest phase. */
export function groupForEntrant(event, entrantId, currentPhaseKey = null) {
  const e = key(entrantId)
  if (e == null) return null
  const current = event.phases.find((p) => p.key === currentPhaseKey)
  const inCurrent = current?.groups.find((g) => g.entrants.has(e))
  if (inCurrent) return inCurrent.id
  for (let i = event.phases.length - 1; i >= 0; i -= 1) {
    const g = event.phases[i].groups.find((x) => x.entrants.has(e))
    if (g) return g.id
  }
  return null
}

/** Every entrant in the loaded event, for the player search. */
export function eventEntrants(event) {
  const all = new Map()
  for (const group of event.groups.values()) {
    for (const [id, e] of group.entrants) if (!all.has(id)) all.set(id, e)
  }
  return [...all.values()].sort((a, b) => label.compare(a.name, b.name))
}

/** An entrant's latest set in a group (completed last, else deepest round). */
export function latestSetFor(group, entrantId) {
  const e = key(entrantId)
  let best = null
  for (const s of group.sets) {
    if (!(s.slots || []).some((sl) => key(sl.entrant_id) === e)) continue
    if (!best) { best = s; continue }
    const a = s.completed_at || 0
    const b = best.completed_at || 0
    if (a > b || (a === b && Math.abs(s.round ?? 0) > Math.abs(best.round ?? 0))) best = s
  }
  return best
}

const DQ = -1

/** Round-robin results grid: rows in seed order with set and game records. */
export function roundRobinGrid(group) {
  const rows = [...group.entrants.values()].sort((a, b) =>
    (a.seed ?? Infinity) - (b.seed ?? Infinity) || label.compare(a.name, b.name))
  const cells = new Map()
  const record = new Map(rows.map((r) => [r.id, { sets: [0, 0], games: [0, 0] }]))
  for (const s of group.sets) {
    const [a, b] = s.slots || []
    const ea = key(a?.entrant_id)
    const eb = key(b?.entrant_id)
    if (ea == null || eb == null) continue
    cells.set(`${ea}|${eb}`, { set: s, mine: a, theirs: b })
    cells.set(`${eb}|${ea}`, { set: s, mine: b, theirs: a })
    const winner = key(s.winner_id)
    if (winner == null) continue
    for (const [self, slot, other] of [[ea, a, b], [eb, b, a]]) {
      const rec = record.get(self)
      if (!rec) continue
      rec.sets[winner === self ? 0 : 1] += 1
      if (slot.score > 0 && other.score !== DQ) rec.games[0] += slot.score
      if (other.score > 0 && slot.score !== DQ) rec.games[1] += other.score
    }
  }
  return { rows, cells, record }
}
