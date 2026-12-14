import { lazy, Suspense, useEffect, useState } from 'react'
import SetDetailModal from './SetDetailModal'
import { matchForSets } from './tournamentShared'

const WatchLiteModal = lazy(() => import('../replays/WatchLiteModal'))

export function useReplayMatches(run, revision) {
  const [replayMap, setReplayMap] = useState(() => new Map())
  useEffect(() => {
    setReplayMap(new Map())
    if (!run || !revision) return undefined
    let live = true
    matchForSets(run.sets, revision)
      .then(map => { if (live) setReplayMap(map) })
      .catch(() => {})
    return () => { live = false }
  }, [run, revision])
  return replayMap
}

export function useTournamentDetails(replayRevision) {
  const [detail, openSets] = useState(null)
  const [watch, setWatch] = useState(null)
  const eventTitle = event => event?.tournament || event?.name || ''
  const openSet = set => openSets({
    title: `${set.round_text || 'Set'} vs ${set.opp.name || '?'}`,
    subtitle: eventTitle(set.event),
    sets: [set],
  })
  const openBracketSet = (set, event, { where = '', advances = [] } = {}) => openSets({
    title: set.round_text || 'Set',
    subtitle: [eventTitle(event), where].filter(Boolean).join(' · '),
    bracketSet: set,
    advances,
  })
  const modals = <>
    {detail && <SetDetailModal detail={detail} replayRevision={replayRevision} onClose={() => openSets(null)}
      onWatch={(clips, startIndex = 0) => setWatch({ clips, startIndex })} />}
    {watch && <Suspense fallback={<p className="stats-footnote" role="status">Loading player…</p>}>
      <WatchLiteModal clips={watch.clips} startIndex={watch.startIndex} onClose={() => setWatch(null)} />
    </Suspense>}
  </>
  return { openSet, openSets, openBracketSet, modals }
}
