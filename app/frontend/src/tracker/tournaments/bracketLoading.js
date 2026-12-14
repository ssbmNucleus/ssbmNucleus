// What the bracket view loads for one event, and when. Small events load all
// their sets in one go and never ask for the phase list. Large events ask for
// the phase list (every phase and pool) and load sets one pool at a time: the
// player's own pools first, any other pool when it is picked. If the phase
// list can't be had, everything falls back to the sets-only view.
// No React here; TournamentEvent wires it up and the tests drive it directly.

export const FULL_BRACKET_MAX_ENTRANTS = 128
const POOLS_PER_PAGE = 64
const POOL_PAGES_MAX = 20

const id = (value) => String(value)

/** The pool a large event opens on without a player: the first pool of the
 * deepest phase that has started, else of the first phase. */
export function firstStartedGroup(phases) {
  const ordered = (phases || []).slice().sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
  const started = ordered.filter((p) => p.state && p.state !== 'CREATED' && p.groups?.length)
  const phase = started[started.length - 1] || ordered.find((p) => p.groups?.length)
  return phase ? id(phase.groups[0].id) : null
}

export function createBracketLoader({ eventId, entrants = null, runGroupIds = [], fetchSets, fetchPhases, onChange }) {
  const own = [...new Set(runGroupIds.filter(Boolean).map(Number))].sort()
  const state = {
    sets: [],
    name: null,
    partial: false,
    failed: false,
    loading: null, // { page, pages } while the first load is paging in
    phases: null, // the event-phases list, or null (not asked, or it failed)
    phasesFailed: false,
    loaded: 'all', // 'all', or the set of pool ids whose sets are complete
    status: new Map(), // pool id -> 'loading' | 'error'
    poolStatus: new Map(), // phase id -> 'loading' | 'error' (its full pool list)
    focusGroup: null,
    done: false,
  }
  let live = true
  const emit = () => {
    if (!live) return
    onChange({
      ...state,
      loaded: state.loaded === 'all' ? 'all' : new Set(state.loaded),
      status: new Map(state.status),
      poolStatus: new Map(state.poolStatus),
    })
  }
  const take = (data) => {
    state.sets = data.sets || []
    state.name = data.name ?? state.name
    state.partial = Boolean(data.partial)
    state.failed = Boolean(data.failed)
  }
  const merge = (sets) => {
    const byId = new Map(state.sets.map((s) => [id(s.id), s]))
    for (const s of sets || []) byId.set(id(s.id), s)
    state.sets = [...byId.values()]
  }
  const progress = (data) => {
    if (!live) return
    take(data)
    state.loading = data.loading || null
    emit()
  }

  async function tryPhases() {
    try {
      const data = await fetchPhases(eventId)
      state.phases = data.phases
      state.phasesEntrants = data.entrants ?? null
      state.name = state.name ?? data.name ?? null
    } catch {
      state.phases = null
      state.phasesFailed = true
    }
    emit()
    return state.phases
  }

  async function loadAll() {
    take(await fetchSets(eventId, { onProgress: progress }))
    state.loading = null
    // a capped load may cut a pool short: with a phase list, pools reload when picked
    state.loaded = state.partial ? new Set() : 'all'
  }

  async function start() {
    let asked = false
    let size = entrants
    if (size == null) {
      // unknown size (opened by id): the phase list says how big it is
      state.loaded = new Set()
      await tryPhases()
      asked = true
      size = state.phasesEntrants ?? null
    }
    if (size == null || size <= FULL_BRACKET_MAX_ENTRANTS) {
      await loadAll()
      if (state.partial && !asked) await tryPhases()
    } else if (own.length) {
      state.loaded = new Set(own.map(id))
      const sets = fetchSets(eventId, { phaseGroupIds: own, onProgress: progress })
      const phases = asked ? null : tryPhases()
      take(await sets)
      state.loading = null
      state.loaded = new Set(own.map(id))
      await phases
    } else {
      if (!asked) await tryPhases()
      if (!state.phases) await loadAll()
      else {
        state.loaded = new Set()
        state.focusGroup = firstStartedGroup(state.phases)
        if (state.focusGroup) await loadGroup(state.focusGroup)
      }
    }
    state.done = true
    emit()
    return state
  }

  /** Load one pool's sets (picking a pool that isn't loaded yet, or Try again). */
  async function loadGroup(groupId) {
    const key = id(groupId)
    if (state.loaded === 'all' || state.loaded.has(key) || state.status.get(key) === 'loading') return
    state.status.set(key, 'loading')
    emit()
    try {
      const data = await fetchSets(eventId, { phaseGroupIds: [Number(groupId)] })
      merge(data.sets)
      state.loaded = new Set(state.loaded).add(key)
      state.status.delete(key)
    } catch {
      state.status.set(key, 'error')
    }
    emit()
  }

  /** The rest of a phase's pools (the overview lists 16): 64 a page. */
  async function loadPhasePools(phaseId) {
    const key = id(phaseId)
    const phase = state.phases?.find((p) => id(p.id) === key)
    if (!phase || state.poolStatus.get(key) === 'loading') return
    const total = Math.max(phase.groups_total ?? 0, phase.group_count ?? 0)
    if (phase.groups.length >= total) return
    state.poolStatus.set(key, 'loading')
    emit()
    try {
      const pages = Math.min(POOL_PAGES_MAX, Math.ceil(total / POOLS_PER_PAGE))
      for (let page = 1; page <= pages; page += 1) {
        const data = await fetchPhases(eventId, { phaseId: Number(phaseId), page })
        const more = data.phases?.find((p) => id(p.id) === key)
        if (!more) break
        const current = state.phases.find((p) => id(p.id) === key)
        const known = new Set(current.groups.map((g) => id(g.id)))
        const groups = current.groups.concat(more.groups.filter((g) => !known.has(id(g.id))))
        state.phases = state.phases.map((p) => (id(p.id) === key ? { ...p, groups } : p))
        emit()
        if (page >= (more.groups_total_pages || 1)) break
      }
      state.poolStatus.delete(key)
    } catch {
      state.poolStatus.set(key, 'error')
    }
    emit()
  }

  return { start, loadGroup, loadPhasePools, stop: () => { live = false } }
}
