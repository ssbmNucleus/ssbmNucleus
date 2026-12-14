import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { useJobEndedAt } from '../../shared/jobs/useJobs'
import { playSound, playHoverSound } from '../../shared/audio/sounds'
import {
  getStartggSlug, onStartggChange, fetchStartggProfile, getCachedStartggData,
  fetchStartggStandings, syncStartggSets, syncMoreStartggSets,
} from './startgg'
import { createTournamentLoader } from './tournamentLoading'
import { groupEvents, headToHead, demons, bestWins, trajectory, ordinal } from './tournamentMath'
import { API, openExternal, Section, StartggCredit } from './tournamentShared'
import RunSection from './RunSection'
import { useReplayMatches, useTournamentDetails } from './TournamentDetails'
import { EventList, TrajectoryChart, DemonRows, BestWinRows } from './TournamentLists'

const StartggIcon = (props) => (
  <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
    <path d="M8 4H5v16h3M16 4h3v16h-3" />
  </svg>
)

const agoLabel = (ms) => {
  if (!ms) return ''
  const mins = Math.round((Date.now() - ms) / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const hours = Math.round(mins / 60)
  if (hours < 48) return `${hours} h ago`
  return `${Math.round(hours / 24)} d ago`
}

function Stat({ value, label, cls = '' }) {
  return (
    <span className="stats-stat">
      <span className={`stats-stat-num ${cls}`}>{value}</span>
      <span className="stats-stat-label">{label}</span>
    </span>
  )
}

export default function MyTournaments({ onGoToSettings, onOpenEvent, onHistory }) {
  const [slug, setSlug] = useState(getStartggSlug)
  useEffect(() => onStartggChange((s) => setSlug(s || '')), [])
  return <TournamentHistory key={slug} slug={slug} onGoToSettings={onGoToSettings}
    onOpenEvent={onOpenEvent} onHistory={onHistory} />
}

function TournamentHistory({ slug, onGoToSettings, onOpenEvent, onHistory }) {
  const [cached] = useState(() => getCachedStartggData(slug))
  const [profile, setProfile] = useState(cached.profile)
  const [standings, setStandings] = useState(cached.standings)
  const [standingsPending, setStandingsPending] = useState(!cached.standings)
  const [setsData, setSetsData] = useState(cached.sets)
  const [phase, setPhase] = useState(slug ? 'loading' : 'idle')
  const [loader] = useState(() => createTournamentLoader({
    cached: getCachedStartggData, profile: fetchStartggProfile,
    standings: fetchStartggStandings, sets: syncStartggSets,
    onProfile: setProfile,
    onStandings: value => { setStandings(value); setStandingsPending(false) },
    onSets: setSetsData, onPhase: setPhase,
  }))
  const mounted = useRef(true)
  const [selectedKey, setSelectedKey] = useState(null)
  const [syncingMore, setSyncingMore] = useState(false)
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [replayRevision, setReplayRevision] = useState('')
  const { openSet, openSets, modals } = useTournamentDetails(replayRevision)
  // When the last replay scan job ended; the poll below reads it each round.
  const lastScanEnded = useRef(null)
  lastScanEnded.current = useJobEndedAt('replay_scan')

  useEffect(() => {
    if (!slug || !setsData) return undefined
    const controller = new AbortController()
    let timer
    const refresh = async () => {
      try {
        const [status, identity] = await Promise.all([
          api.get(`${API}/replays/status`, { signal: controller.signal }),
          api.get(`${API}/identity`, { signal: controller.signal }),
        ])
        const revision = JSON.stringify([
          lastScanEnded.current, status?.index || null,
          identity?.user_codes || [],
        ])
        if (!controller.signal.aborted) setReplayRevision(revision)
      } catch { /* local backend unavailable; replay chips stay as-is */ }
      if (!controller.signal.aborted) timer = setTimeout(refresh, 3000)
    }
    refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [slug, !!setsData])

  const load = useCallback((force) => loader.load(slug, { force }), [loader, slug])

  useEffect(() => {
    mounted.current = true
    if (slug) load(false)
    return () => { mounted.current = false; loader.cancel() }
  }, [slug, load, loader])

  const events = useMemo(
    () => (setsData ? groupEvents(setsData.sets, setsData.playerId) : []),
    [setsData])
  const h2h = useMemo(() => headToHead(events), [events])
  const demonList = useMemo(() => demons(h2h), [h2h])
  const scalps = useMemo(() => bestWins(events, 60), [events])
  const series = useMemo(() => trajectory(events), [events])
  const selected = useMemo(
    () => events.find((ev) => ev.key === selectedKey) || events[0] || null,
    [events, selectedKey])

  // Recent events = runs from synced sets, plus standings-only rows for events
  // whose sets fell outside the backfill window.
  const eventRows = useMemo(() => {
    const rows = events.map((ev) => ({
      key: ev.key, event: ev.event, at: ev.lastAt, name: ev.event.tournament || ev.event.name,
      eventName: ev.event.name, placement: ev.placement,
      entrants: ev.event.entrants, delta: ev.delta,
    }))
    const known = new Set(events.map((ev) => ev.key))
    for (const st of standings?.standings || []) {
      if (!st.event?.id || known.has(st.event.id)) continue
      rows.push({
        key: st.event.id, event: st.event, at: st.event.start_at, name: st.event.tournament || st.event.name,
        eventName: st.event.name, placement: st.placement,
        entrants: st.event.entrants, delta: null,
      })
    }
    rows.sort((a, b) => (b.at || 0) - (a.at || 0))
    return rows
  }, [events, standings])

  const career = useMemo(() => {
    let wins = 0; let losses = 0; let upsets = 0; let best = null
    for (const ev of events) {
      wins += ev.wins
      losses += ev.losses
      upsets += ev.sets.filter((s) => s.upset).length
      if (ev.placement != null
          && (!best || ev.placement < best.placement
              || (ev.placement === best.placement
                  && (ev.event.entrants || 0) > (best.event.entrants || 0)))) best = ev
    }
    const graded = events.filter((ev) => ev.delta != null)
    return {
      wins, losses, upsets, best,
      winrate: wins + losses ? wins / (wins + losses) : null,
      outperf: graded.filter((ev) => ev.delta > 0).length,
      graded: graded.length,
    }
  }, [events])

  const replayMap = useReplayMatches(selected, replayRevision)

  useEffect(() => {
    onHistory({ events, eventRows, replayRevision })
  }, [events, eventRows, replayRevision, onHistory])

  const syncMore = useCallback(async () => {
    if (syncingMore || !slug) return
    setSyncingMore(true)
    try {
      const data = await syncMoreStartggSets(slug)
      if (mounted.current && data) setSetsData((prev) => ({ ...prev, ...data }))
    } catch { /* offline — the button stays for a retry */ }
    if (mounted.current) setSyncingMore(false)
  }, [slug, syncingMore])

  // ── states without data ──
  if (!slug) {
    return (
      <div className="tg-page">
        <button
          type="button" className="tg-cta tg-cta--danger"
          onMouseEnter={playHoverSound}
          onClick={() => { playSound('boop'); if (onGoToSettings) onGoToSettings() }}
        >
          <StartggIcon /> Link start.gg
        </button>
      </div>
    )
  }

  if (phase === 'loading' && !setsData && !standings) {
    return <div className="tg-page"><div className="stats-loading">Pulling your bracket history…</div></div>
  }

  if (phase === 'error' && !setsData && !standings) {
    return (
      <div className="tg-page">
        <div className="tg-card">
          <span className="tg-card-kicker"><StartggIcon /> start.gg</span>
          <h2>start.gg is unreachable</h2>
          <p>Couldn&rsquo;t fetch your results (offline, or their API is down). Your data is still there — try again in a bit.</p>
          <button type="button" className="tg-cta" onMouseEnter={playHoverSound}
                  onClick={() => { playSound('boop'); load(true) }}>
            Retry
          </button>
        </div>
      </div>
    )
  }

  if (phase !== 'loading' && !standingsPending && setsData && !events.length && !(standings?.standings || []).length) {
    return (
      <div className="tg-page">
        <div className="tg-card">
          <span className="tg-card-kicker"><StartggIcon /> start.gg</span>
          <h2>No brackets yet</h2>
          <p>
            {profile?.gamer_tag || slug} hasn&rsquo;t played any Melee events on
            start.gg yet. Enter something local — the moment your first set is
            reported, your run shows up here.
          </p>
        </div>
        <StartggCredit />
      </div>
    )
  }

  const stale = setsData?.stale || standings?.stale

  return (
    <div className="tg-page">
      <div className="tg-head">
        <div className="tg-identity">
          <div className="tg-avatar">
            {profile?.image && !avatarFailed ? (
              <img src={profile.image} alt="" onError={() => setAvatarFailed(true)} />
            ) : (
              (profile?.gamer_tag || slug)[0].toUpperCase()
            )}
          </div>
          <div className="tg-identity-name">
            <strong>
              {profile?.prefix && <span className="tg-prefix">{profile.prefix} | </span>}
              {profile?.gamer_tag || setsData?.gamerTag || slug}
            </strong>
            <button
              type="button" className="tg-link"
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('boop'); openExternal(`https://www.start.gg/user/${slug}`) }}
            >
              <StartggIcon /> results from start.gg ↗
            </button>
          </div>
        </div>
        <div className="tg-sync">
          {stale && <span className="tg-stale" title="start.gg was unreachable — showing your cached results">cached</span>}
          <span className="tg-sync-at" role="status">{phase === 'loading' ? 'Syncing history…' : `synced ${agoLabel(setsData?.syncedAt)}`}</span>
          <button
            type="button" className="tg-refresh" title="Re-sync from start.gg"
            onMouseEnter={playHoverSound}
            onClick={() => { playSound('boop'); load(true) }}
            disabled={phase === 'loading' || syncingMore}
          >
            {phase === 'loading' ? '…' : '⟳'}
          </button>
        </div>
      </div>

      <div className="stats-statline">
        <Stat value={events.length} label={events.length === 1 ? 'event' : 'events'} />
        <span className="stats-stat-div" />
        <Stat value={`${career.wins}–${career.losses}`} label="sets" />
        <span className="stats-stat-div" />
        <Stat
          value={career.winrate == null ? '—' : `${(career.winrate * 100).toFixed(1)}%`}
          label="won"
          cls={career.winrate == null ? '' : career.winrate >= 0.5 ? 'is-up' : 'is-down'}
        />
        <span className="stats-stat-div" />
        <Stat value={career.upsets} label="upsets landed" />
        <span className="stats-stat-div" />
        <Stat
          value={career.best ? ordinal(career.best.placement) : '—'}
          label={career.best ? `best · ${career.best.event.entrants ?? '?'} entrants` : 'best placement'}
        />
      </div>
      <p className="stats-statline-caption">
        {setsData?.partial
          ? `covering your most recent ${setsData.sets.length} of ${setsData.total} sets`
          : `${setsData?.sets.length ?? 0} reported ${setsData?.sets.length === 1 ? 'set' : 'sets'}`}
        {career.graded > 0 && (
          <span> · out-placed your seed at{' '}
            <span className={career.outperf * 2 >= career.graded ? 'is-up' : 'is-down'}>
              {career.outperf} of {career.graded}
            </span> {career.graded === 1 ? 'event' : 'events'}
          </span>
        )}
        {setsData?.partial && (
          <button
            type="button" className="tg-syncmore"
            onMouseEnter={playHoverSound}
            onClick={() => { playSound('boop'); syncMore() }}
            disabled={syncingMore || phase === 'loading'}
          >
            {syncingMore ? 'syncing…' : 'sync older sets'}
          </button>
        )}
      </p>

      <div className="stats-grid">
        {selected && (
          <RunSection run={selected} replayMap={replayMap} onOpenSet={openSet}
                      onViewEvent={() => onOpenEvent(selected.event)} />
        )}

        <Section title="Recent events" sub="open an event for its bracket and sets">
          <EventList rows={eventRows} selectedKey={selected?.key} onSelect={row => {
            setSelectedKey(events.some(event => event.key === row.key) ? row.key : null)
            onOpenEvent(row.event)
          }} />
        </Section>

        {series.length >= 3 && (
          <Section title="Paper vs bracket" sub="did you beat your seed? every event, in order" wide>
            <TrajectoryChart series={series} />
          </Section>
        )}

        <Section title="Bracket demons" sub="they keep sending you to losers">
          <DemonRows list={demonList} onOpenSets={openSets} />
        </Section>

        <Section title="Best wins" sub="ranked by upset factor">
          <BestWinRows list={scalps} onOpenSets={openSets} />
        </Section>
      </div>

      <StartggCredit />

      {modals}
    </div>
  )
}
