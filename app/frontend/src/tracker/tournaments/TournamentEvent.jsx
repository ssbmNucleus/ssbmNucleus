import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import RunSection from './RunSection'
import { createBracketLoader, FULL_BRACKET_MAX_ENTRANTS } from './bracketLoading'
import { fetchStartggEventPhases, fetchStartggEventSets } from './startgg'
import { useReplayMatches, useTournamentDetails } from './TournamentDetails'
import { openExternal, Section, StartggCredit } from './tournamentShared'

const BracketView = lazy(() => import('./BracketView'))

export default function TournamentEvent({ event, run, replayRevision }) {
  const [bracket, setBracket] = useState(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const replayMap = useReplayMatches(run, replayRevision)
  const bracketReplays = useMemo(() => new Map([...replayMap].map(([id, games]) => [String(id), games])), [replayMap])
  const { openSet, openBracketSet, modals } = useTournamentDetails(replayRevision)
  const numericId = Number(event.id)
  const eventId = Number.isSafeInteger(numericId) && numericId > 0 ? numericId : event.id
  // The pools the player appeared in: at large events these load first.
  const ownGroupIds = useMemo(() => (run ? [...new Set(run.sets.map(set => set.pg_id).filter(Boolean))].sort() : []),
    [run])
  const entrants = event.entrants ?? null
  const loader = useRef(null)

  useEffect(() => {
    if (!eventId) return undefined
    setBracket(null)
    setFailed(false)
    const current = createBracketLoader({
      eventId, entrants, runGroupIds: ownGroupIds,
      fetchSets: fetchStartggEventSets, fetchPhases: fetchStartggEventPhases, onChange: setBracket,
    })
    loader.current = current
    current.start().catch(() => { if (loader.current === current) setFailed(true) })
    return () => { current.stop(); if (loader.current === current) loader.current = null }
  }, [eventId, entrants, ownGroupIds, attempt])
  const loadGroup = useCallback(id => loader.current?.loadGroup(id), [])
  const loadPhasePools = useCallback(id => loader.current?.loadPhasePools(id), [])
  const scopedOnly = Boolean(bracket?.done && !bracket.phases && ownGroupIds.length
    && entrants > FULL_BRACKET_MAX_ENTRANTS)

  const title = [event.tournament, event.name || bracket?.name].filter(Boolean).join(' · ')
  const externalUrl = event.slug && `https://www.start.gg/${event.slug}`
  const runSets = new Map((run?.sets || []).map(set => [String(set.id), set]))
  return <div className="tg-event-view">
    <Section title="start.gg bracket" sub={title}>
      {eventId && (!bracket || bracket.loading || (!bracket.done && !bracket.sets.length && !bracket.phases?.length))
        && !failed && <p className="stats-footnote" role="status">
        Pulling the bracket from start.gg…{bracket?.loading && ` page ${bracket.loading.page} of ${bracket.loading.pages}`}
      </p>}
      {failed && <p className="stats-footnote" role="status">start.gg is unreachable right now.{' '}
        <button type="button" className="tg-link" onClick={() => setAttempt(value => value + 1)}>Try again</button>
      </p>}
      {bracket && (bracket.sets.length || bracket.phases?.some(p => p.groups?.length) ? <>
        <Suspense fallback={<p className="stats-footnote" role="status">Loading bracket view…</p>}>
          <BracketView key={eventId} sets={bracket.sets} myEntrantId={run?.sets[0]?.me.entrant_id} replayMap={bracketReplays}
            loading={!bracket.done} phases={bracket.phases} loaded={bracket.loaded} status={bracket.status}
            poolStatus={bracket.poolStatus} onLoadGroup={loadGroup} onLoadPhasePools={loadPhasePools}
            preferGroupId={bracket.focusGroup} myGroupIds={ownGroupIds}
            onOpenSet={(set, extra) => {
              const ownSet = runSets.get(String(set.id))
              if (ownSet) openSet(ownSet)
              else openBracketSet(set, { ...event, name: title }, extra)
            }} />
        </Suspense>
        <p className="stats-footnote tg-bracket-note">
          {scopedOnly && "start.gg's pool list didn't load, so only the pools you played in are shown. "}
          {bracket.partial && (bracket.failed ? 'start.gg stopped answering, so part of the bracket is missing. '
            : `Large bracket. Showing the first ${bracket.sets.length} sets. `)}
          {run && 'Your sets are highlighted. A ▶ marks a set with local replays. '}
          Hover a name to trace their path, drag to pan, select a set for details.
        </p>
      </> : bracket.done && <p className="stats-footnote" role="status">
        {event.upcoming ? 'Bracket not published yet.' : 'No bracket sets available yet.'}
      </p>)}
      {externalUrl && <a className="tg-link" href={externalUrl}
        onClick={click => { click.preventDefault(); openExternal(externalUrl) }}>
        View on start.gg <span aria-hidden="true">↗</span>
      </a>}
      <StartggCredit />
    </Section>
    {run && <RunSection run={run} replayMap={replayMap} onOpenSet={openSet} />}
    {modals}
  </div>
}
