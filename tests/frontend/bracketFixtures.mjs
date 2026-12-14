// Deterministic start.gg-shaped bracket fixtures for the in-app bracket view.
// Every set has the exact shape the startgg-proxy `event-sets` op returns
// (compactBracketSet): id, round, round_text, identifier, winner_id,
// completed_at, pg { id, label, phase, order }, slots [{ entrant_id, name,
// seed, score, prereq_id, prereq_type }]. Names are invented; no real players.
//
// Run as a script to print every fixture as JSON (the browser test uses this):
//   node tests/frontend/bracketFixtures.mjs
import { pathToFileURL } from 'node:url'

const FIRST = ['Ash', 'Brin', 'Cobalt', 'Dune', 'Ember', 'Fern', 'Gale', 'Harbor', 'Iris', 'Juniper', 'Kestrel',
  'Lumen', 'Moss', 'Nimbus', 'Onyx', 'Pike', 'Quill', 'Rook', 'Sable', 'Thistle', 'Umber', 'Vale', 'Wren',
  'Yarrow', 'Zephyr', 'Alder', 'Birch', 'Cinder', 'Drift', 'Echo', 'Flint', 'Grove']
const LAST = ['', 'fall', 'wick', 'light', 'ford', 'mere', 'stone', 'wing', 'ridge', 'brook', 'vane', 'crest',
  'hollow', 'field', 'shade', 'spark', 'tide', 'moor', 'glen', 'bloom', 'frost', 'run', 'step', 'mark', 'line',
  'wood', 'gate', 'sail', 'horn', 'drop', 'beam', 'loft']
const TEAMS = ['VX', 'Tidal', 'KRN', 'Lowkey', 'Arc', 'NMS']

function rng(seed) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function entrantName(seed) {
  const i = seed - 1
  const base = FIRST[i % FIRST.length] + LAST[Math.floor(i / FIRST.length) % LAST.length]
  const tag = base.length > 2 ? base : `${base}${seed}`
  return seed % 6 === 2 ? `${TEAMS[seed % TEAMS.length]} | ${tag}` : tag
}

const letters = (n) => {
  let s = ''
  let v = n + 1
  while (v > 0) {
    const r = (v - 1) % 26
    s = String.fromCharCode(65 + r) + s
    v = Math.floor((v - 1) / 26)
  }
  return s
}

const nextPow2 = (n) => {
  let p = 1
  while (p < n) p *= 2
  return p
}

/** Standard bracket seed order: 1v8, 4v5, 2v7, 3v6 for 8 slots. */
export function seedOrder(size) {
  let order = [1]
  while (order.length < size) {
    const n = order.length * 2
    order = order.flatMap((s) => [s, n + 1 - s])
  }
  return order
}

const winnersName = (r, total) => (r === total ? 'Winners Final' : r === total - 1 ? 'Winners Semi-Final'
  : r === total - 2 ? 'Winners Quarter-Final' : `Winners Round ${r}`)
const losersName = (r, total) => (r === total ? 'Losers Final' : r === total - 1 ? 'Losers Semi-Final'
  : r === total - 2 ? 'Losers Quarter-Final' : `Losers Round ${r}`)

function makeContext(spec) {
  const random = rng(spec.eventId)
  return {
    random,
    nextSetId: spec.setBase ?? spec.eventId * 10000,
    nextPg: spec.pgBase ?? spec.eventId * 100,
    sets: [],
    eliminated: new Map(), // entrant id -> elimination score (higher = later)
    time: spec.startAt ?? 1794650000,
  }
}

// Play one set between two occupants ({ e, from }) and record it.
function play(ctx, group, a, b, round, roundText, bestOf, upsetChance) {
  const need = Math.ceil(bestOf / 2)
  const favored = a.e.seed <= b.e.seed ? a : b
  const other = favored === a ? b : a
  // close seeds upset each other more often than distant ones
  const gap = Math.abs(a.e.seed - b.e.seed)
  const chance = Math.min(0.45, (upsetChance * 3) / (1 + Math.log2(1 + gap)))
  const winner = ctx.random() < chance ? other : favored
  const loser = winner === a ? b : a
  const dq = ctx.random() < (group.dqChance ?? 0)
  const lost = dq ? -1 : Math.floor(ctx.random() * need)
  const id = ctx.nextSetId++
  const slot = (o) => ({
    entrant_id: o.e.id,
    name: o.e.name,
    seed: o.e.seed,
    score: o === winner ? (dq ? 0 : need) : lost,
    prereq_id: o.from ?? o.e.seedId,
    prereq_type: o.from != null ? 'set' : 'seed',
  })
  const set = {
    id,
    round,
    round_text: roundText,
    identifier: null,
    winner_id: winner.e.id,
    completed_at: group.time + Math.abs(round) * 1800 + (ctx.sets.length % 7) * 60,
    pg: group.pg,
    slots: [slot(a), slot(b)],
  }
  ctx.sets.push(set)
  group.sets.push(set)
  return { winner: { e: winner.e, from: id }, loser: { e: loser.e, from: id } }
}

// Pair a list of occupants (null = bye) adjacent; a lone occupant walks over.
function pairRound(ctx, group, occupants, round, roundText, bestOf, upsetChance, onLoser) {
  const next = []
  for (let i = 0; i < occupants.length; i += 2) {
    const a = occupants[i]
    const b = occupants[i + 1]
    if (a && b) {
      const r = play(ctx, group, a, b, round, roundText, bestOf, upsetChance)
      next.push(r.winner)
      onLoser?.(r.loser, i / 2)
    } else {
      next.push(a || b || null)
      onLoser?.(null, i / 2)
    }
  }
  return next
}

// Mix drop-ins against losers-bracket survivors (one each).
function dropRound(ctx, group, survivors, drops, round, roundText, bestOf, upsetChance, onLoser) {
  const ordered = round % 4 === 2 || round % 4 === -2 ? drops.slice().reverse() : drops.slice()
  const occupants = []
  for (let i = 0; i < survivors.length; i += 1) occupants.push(survivors[i], ordered[i] ?? null)
  return pairRound(ctx, group, occupants, round, roundText, bestOf, upsetChance, onLoser)
}

const count = (list) => list.filter(Boolean).length

/** One double-elimination phase group. `entrants` start in winners;
 * `losersEntrants` (top 8 style) start in losers round 1. Exits stop a side
 * once `advanceWinners` / `advanceLosers` remain (0 = play to grand final). */
function doubleElim(ctx, group, entrants, opts) {
  const { advanceWinners = 0, advanceLosers = 0, losersEntrants = [], bestOf = 3, upsetChance = 0.18 } = opts
  const elim = (o, score) => { if (o) ctx.eliminated.set(o.e.id, Math.max(ctx.eliminated.get(o.e.id) ?? 0, score)) }
  const size = nextPow2(Math.max(2, entrants.length))
  const total = Math.log2(size)
  const bySeed = entrants.slice().sort((x, y) => x.seed - y.seed)
  let occupants = seedOrder(size).map((s) => (bySeed[s - 1] ? { e: bySeed[s - 1], from: null } : null))
  const drops = []
  let round = 0
  while (count(occupants) > Math.max(1, advanceWinners)) {
    round += 1
    const losers = []
    occupants = pairRound(ctx, group, occupants, round, winnersName(round, total), bestOf, upsetChance,
      (loser, i) => { losers[i] = loser })
    drops.push(losers)
  }
  const winnersOut = occupants.filter(Boolean)
  const winnersRounds = round

  // Losers bracket. Round counting matches start.gg's names for the full size.
  const losersTotal = losersEntrants.length ? 2 * total : 2 * (total - 1)
  let lr = 0
  let survivors
  const lName = () => losersName(lr, losersTotal)
  const base = ctx.phaseBase
  if (losersEntrants.length) {
    const seeded = losersEntrants.slice().sort((x, y) => x.seed - y.seed)
    const order = seedOrder(nextPow2(seeded.length)).map((s) => (seeded[s - 1] ? { e: seeded[s - 1], from: null } : null))
    lr += 1
    survivors = pairRound(ctx, group, order, -lr, lName(), bestOf, upsetChance, (o) => elim(o, base + lr))
  } else {
    lr += 1
    survivors = pairRound(ctx, group, drops[0] || [], -lr, lName(), bestOf, upsetChance, (o) => elim(o, base + lr))
  }
  let drop = losersEntrants.length ? 0 : 1
  while (drop < drops.length || count(survivors) > Math.max(1, advanceLosers)) {
    if (drop < drops.length) {
      lr += 1
      survivors = dropRound(ctx, group, survivors, drops[drop], -lr, lName(), bestOf, upsetChance,
        (o) => elim(o, base + lr))
      drop += 1
    }
    if (count(survivors) > Math.max(1, advanceLosers) && (drop >= drops.length || survivors.length > drops[drop].length)) {
      lr += 1
      survivors = pairRound(ctx, group, survivors, -lr, lName(), bestOf, upsetChance, (o) => elim(o, base + lr))
    } else if (drop >= drops.length && count(survivors) <= Math.max(1, advanceLosers)) break
  }
  const losersOut = survivors.filter(Boolean)

  if (!advanceWinners && !advanceLosers) {
    // Grand final (+ reset when the losers-side player takes the first set).
    const w = winnersOut[0]
    const l = losersOut[0]
    if (w && l) {
      const gf = play(ctx, group, w, l, winnersRounds + 1, 'Grand Final', bestOf, opts.gfUpset ?? 0.35)
      if (gf.winner.e === l.e) {
        const reset = play(ctx, group, { e: w.e, from: gf.loser.from }, { e: l.e, from: gf.winner.from },
          winnersRounds + 2, 'Grand Final Reset', bestOf, 0.5)
        elim(reset.loser, base + 900)
        elim(reset.winner, base + 1000)
      } else {
        elim(gf.loser, base + 900)
        elim(gf.winner, base + 1000)
      }
    } else if (w) elim(w, base + 1000)
  }
  return { winners: winnersOut, losers: losersOut }
}

/** One round-robin phase group (circle method). */
function roundRobin(ctx, group, entrants, { bestOf = 3, upsetChance = 0.25 } = {}) {
  const list = entrants.slice().sort((x, y) => x.seed - y.seed)
  if (list.length % 2) list.push(null)
  const n = list.length
  const wins = new Map()
  for (let r = 0; r < n - 1; r += 1) {
    for (let i = 0; i < n / 2; i += 1) {
      const a = list[i]
      const b = list[n - 1 - i]
      if (!a || !b) continue
      const { winner } = play(ctx, group, { e: a }, { e: b }, r + 1, `Round ${r + 1}`, bestOf, upsetChance)
      wins.set(winner.e.id, (wins.get(winner.e.id) || 0) + 1)
    }
    list.splice(1, 0, list.pop())
  }
  // a pool-only event finishes by set wins
  for (const e of entrants) ctx.eliminated.set(e.id, ctx.phaseBase + (wins.get(e.id) || 0))
  return { winners: [], losers: [] }
}

const poolLabel = (i, groups) => (groups === 1 ? '1' : `${String.fromCharCode(65 + Math.floor(i / 8))}${(i % 8) + 1}`)

/** Build a whole event: phases in order, qualifiers flowing phase to phase.
 * Returns { event_id, name, sets, entrants } where sets follow the proxy shape. */
export function buildEventFixture(spec) {
  const ctx = makeContext(spec)
  const entrantBase = spec.entrantBase ?? spec.eventId * 10
  const entrants = Array.from({ length: spec.entrants }, (_, i) => ({
    id: entrantBase + i + 1,
    seed: i + 1,
    seedId: entrantBase * 2 + i + 1,
    name: entrantName(i + 1),
  }))
  for (const [seed, name] of Object.entries(spec.rename || {})) entrants[Number(seed) - 1].name = name
  let field = { winners: entrants, losers: [] }
  const phaseList = [] // the event-phases view of the event
  spec.phases.forEach((phase, phaseIndex) => {
    ctx.phaseBase = (phaseIndex + 1) * 100000
    const groups = phase.groups || 1
    const pools = Array.from({ length: groups }, () => [])
    const losersPools = Array.from({ length: groups }, () => [])
    // snake seeding into pools
    field.winners.slice().sort((x, y) => x.seed - y.seed).forEach((e, i) => {
      const lap = Math.floor(i / groups)
      pools[lap % 2 ? groups - 1 - (i % groups) : i % groups].push(e)
    })
    field.losers.slice().sort((x, y) => x.seed - y.seed).forEach((e, i) => { losersPools[i % groups].push(e) })
    const next = { winners: [], losers: [] }
    const listed = {
      id: spec.eventId * 10 + phaseIndex + 1, name: phase.name, order: phaseIndex + 1, num_seeds: field.winners.length,
      group_count: groups, bracket_type: phase.type === 'rr' ? 'ROUND_ROBIN' : 'DOUBLE_ELIMINATION',
      state: 'COMPLETED', groups: [],
    }
    phaseList.push(listed)
    pools.forEach((members, i) => {
      const group = {
        pg: { id: ctx.nextPg++, label: poolLabel(i, groups), phase: phase.name, order: phaseIndex + 1 },
        sets: [],
        time: ctx.time + phaseIndex * 6 * 3600 + i * 120,
        dqChance: phase.dqChance ?? 0,
      }
      listed.groups.push({ id: group.pg.id, label: group.pg.label, state: 3, bracket_type: listed.bracket_type, rounds: null })
      const out = phase.type === 'rr'
        ? roundRobin(ctx, group, members, phase)
        : doubleElim(ctx, group, members, { ...phase, losersEntrants: losersPools[i] })
      // identifiers: winners rounds (and grand finals) first, then losers
      const ordered = group.sets.slice().sort((a, b) => {
        const sa = a.round < 0 ? 1 : 0
        const sb = b.round < 0 ? 1 : 0
        return sa - sb || Math.abs(a.round) - Math.abs(b.round)
      })
      ordered.forEach((s, k) => { s.identifier = letters(k) })
      for (const o of out.winners) next.winners.push(o.e)
      for (const o of out.losers) (phase.losersQualify ? next.losers : next.winners).push(o.e)
    })
    field = next
  })
  // phases announced but not started yet: listed, no sets
  for (const pending of spec.pending || []) {
    const order = phaseList.length + 1
    const groups = pending.groups || 1
    phaseList.push({
      id: spec.eventId * 10 + order, name: pending.name, order, num_seeds: null, group_count: groups,
      bracket_type: 'DOUBLE_ELIMINATION', state: 'CREATED',
      groups: Array.from({ length: groups }, (_, i) => ({
        id: ctx.nextPg++, label: poolLabel(i, groups), state: 1, bracket_type: 'DOUBLE_ELIMINATION', rounds: null,
      })),
    })
  }
  // placements: later elimination = better finish; ties share a place
  const scoreOf = (e) => ctx.eliminated.get(e.id) ?? 0
  const ranked = entrants.slice().sort((a, b) => scoreOf(b) - scoreOf(a))
  for (const e of entrants) e.placement = 1 + ranked.filter((o) => scoreOf(o) > scoreOf(e)).length
  return { event_id: spec.eventId, name: spec.name, total: ctx.sets.length, sets: ctx.sets, entrants, phases: phaseList }
}

/** The proxy's `event-phases` answer for a fixture: every phase with its
 * first 16 pools, or one phase (`phaseId`) with 64 pools a page. */
export function eventPhasesPage(fixture, { phaseId = null, page = 1 } = {}) {
  const per = phaseId == null ? 16 : 64
  const phases = fixture.phases.filter((p) => phaseId == null || p.id === phaseId)
  return {
    event_id: fixture.event_id,
    name: fixture.name,
    entrants: fixture.entrants.length,
    phases: phases.map(({ groups, ...p }) => ({
      ...p,
      groups_page: page,
      groups_total: groups.length,
      groups_total_pages: Math.min(20, Math.max(1, Math.ceil(groups.length / per))),
      groups: groups.slice((page - 1) * per, page * per),
    })),
  }
}

/** The player's own sets in the `sets` op shape (TournamentEvent's run). */
export function playerRun(fixture, entrantId, playerId, event) {
  const byId = new Map(fixture.entrants.map((e) => [e.id, e]))
  return fixture.sets
    .filter((s) => s.slots.some((sl) => sl.entrant_id === entrantId))
    .map((s) => ({
      id: s.id,
      round: s.round,
      round_text: s.round_text,
      winner_id: s.winner_id,
      completed_at: s.completed_at,
      started_at: s.completed_at - 1500,
      total_games: null,
      pg_id: s.pg.id,
      event,
      slots: s.slots.map((sl) => ({
        entrant_id: sl.entrant_id,
        name: sl.name,
        seed: sl.seed,
        placement: byId.get(sl.entrant_id)?.placement ?? null,
        score: sl.score,
        player_ids: sl.entrant_id === entrantId ? [playerId] : [sl.entrant_id + 7000000],
      })),
    }))
}

/** Split a fixture into proxy pages (40 sets each, the proxy's page size),
 * optionally scoped to phase group ids like the real filter. */
export function proxyPage(fixture, { page = 1, phaseGroupIds = null, perPage = 40 } = {}) {
  const scoped = phaseGroupIds?.length
    ? fixture.sets.filter((s) => phaseGroupIds.map(String).includes(String(s.pg.id)))
    : fixture.sets
  const totalPages = Math.max(1, Math.ceil(scoped.length / perPage))
  return {
    event_id: fixture.event_id,
    name: fixture.name,
    total: scoped.length,
    total_pages: totalPages,
    sets: scoped.slice((page - 1) * perPage, page * perPage),
  }
}

export const FIXTURES = {
  local16: {
    eventId: 2001, name: 'Melee Singles', entrants: 16, rename: { 5: 'Northstar' },
    phases: [{ name: 'Bracket', type: 'de', bestOf: 3 }],
  },
  regional128: {
    eventId: 2002, name: 'Melee Singles', entrants: 128, rename: { 18: 'Northstar' },
    phases: [
      { name: 'Pools', type: 'de', groups: 8, advanceWinners: 2, advanceLosers: 2, bestOf: 3, dqChance: 0.02 },
      { name: 'Top 32', type: 'de', bestOf: 3 },
    ],
  },
  major1024: {
    eventId: 2003, name: 'Melee Singles', entrants: 1024, rename: { 26: 'Northstar' },
    phases: [
      { name: 'R1 Pools', type: 'de', groups: 32, advanceWinners: 1, advanceLosers: 1, bestOf: 3, dqChance: 0.01 },
      { name: 'Top 64', type: 'de', advanceWinners: 4, advanceLosers: 4, losersQualify: true, bestOf: 5 },
      { name: 'Top 8', type: 'de', bestOf: 5 },
    ],
  },
  single1024: {
    eventId: 2004, name: 'Online Open', entrants: 1024, rename: { 300: 'Northstar' },
    phases: [{ name: 'Bracket', type: 'de', bestOf: 3, dqChance: 0.02 }],
  },
  roundRobin: {
    eventId: 2005, name: 'Melee Ladder', entrants: 12, rename: { 4: 'Northstar' },
    phases: [{ name: 'Round Robin Pools', type: 'rr', groups: 2, bestOf: 3 }],
  },
  // an event under way: pools played, the top bracket listed but not started
  invitational160: {
    eventId: 2006, name: 'Melee Singles', entrants: 160,
    phases: [{ name: 'Pools', type: 'de', groups: 10, advanceWinners: 2, advanceLosers: 2, bestOf: 3 }],
    pending: [{ name: 'Top 40', groups: 1 }],
  },
}

export function fixture(name) {
  return buildEventFixture(FIXTURES[name])
}

// CLI: every fixture plus the fixture player's own run (`sets` op shape,
// player id 2501, `event` left for the caller to fill in).
if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const out = {}
  for (const name of Object.keys(FIXTURES)) {
    const f = fixture(name)
    const me = f.entrants.find((e) => e.name === 'Northstar')
    out[name] = me ? { ...f, me: me.id, placement: me.placement, run: playerRun(f, me.id, 2501, null) }
      : { ...f, me: null, placement: null, run: [] }
  }
  process.stdout.write(JSON.stringify(out))
}
