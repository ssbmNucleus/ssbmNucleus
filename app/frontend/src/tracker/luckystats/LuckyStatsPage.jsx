import { useCallback, useEffect, useEffectEvent, useId, useMemo, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { LuckyCredit, LuckyLink, SITE, luckyImageUrl } from './LuckyStatsBrand'
import { MatchupCard, PlayerAvatar, PlayerCard, PlayerCardDetails, PlayerLabels, RegionCard, RegionLabel, mainCharacterArtwork, number, withStreamArtwork } from './LuckyStatsCards'
import { ContestCard, EventCard, EventLink, FANTASY_SITE, Leaderboard, STATUS_NAMES, bracketName, eventDate, eventName } from './LuckyStatsCompetition'
import NearbyEvents from './NearbyEvents'
import MyTournaments from '../tournaments/MyTournaments'
import TournamentEvent from '../tournaments/TournamentEvent'
import { luckyStartggEvent, matchesStartggEvent, startggEventFromInput } from './startggEvent'
import '../stats/StatsPage.css'
import '../tournaments/TournamentsPage.css'
import './LuckyStatsPage.css'

const ROOT = '/api/nucleome/luckystats'
const ACCOUNT_SETTINGS = `${SITE}/account?tab=api#api-keys`
const KEY_PATTERN = /l7_[A-Za-z0-9._~+/-]/
const KEY_IN_SEARCH = 'That looks like your API key — paste it in Settings, not search'
const REGION_TTL_MS = 6 * 60 * 60 * 1000

function useResource(call, path, query) {
  const [state, setState] = useState({ pending: Boolean(path) })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!path) return undefined
    const controller = new AbortController()
    setState(previous => ({ pending: true, previousData: previous.data ?? previous.previousData }))
    call('GET', path, { query, signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState({ data, loadedAt: Date.now() })
    }, error => {
      if (!controller.signal.aborted) setState(previous => ({ error, previousData: previous.previousData }))
    })
    return () => controller.abort()
  }, [call, path, query, attempt])
  return { ...state, retry: () => setAttempt(value => value + 1) }
}

function usePlayerPictures(call, rows, idField = 'playerId') {
  const [state, setState] = useState(null)
  useEffect(() => {
    if (!rows?.length) return undefined
    const ids = [...new Set(rows.filter(row => !luckyImageUrl(row.profileImageUrl))
      .map(row => String(row[idField])).filter(id => /^[0-9]{1,30}$/.test(id)))]
    const controller = new AbortController()
    async function load() {
      let pictures = {}
      while (ids.length && !controller.signal.aborted) {
        const query = { ids: ids.splice(0, 50).join(',') }
        const data = await call('GET', '/players/pictures', { query, signal: controller.signal })
        pictures = { ...pictures, ...data.pictures }
        if (controller.signal.aborted) return
        setState({ rows, pictures })
        if (data.rate_limit?.retry_after) return
        ids.unshift(...data.remaining)
      }
    }
    load().catch(() => {})
    return () => controller.abort()
  }, [call, rows, idField])
  return state?.rows === rows ? state?.pictures : null
}

function ResourceStatus({ resource, loading }) {
  if (resource.pending) return <p className="lucky-muted" role="status">{loading}</p>
  if (resource.error) return (
    <div className="lucky-problem" role="alert">
      <span>{resource.error.message}</span>
      <button className="btn-secondary" type="button" onClick={resource.retry}>Try again</button>
    </div>
  )
  return null
}

function RateNotice({ rate }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!rate) return undefined
    const tick = () => setNow(Date.now())
    tick()
    const timer = setInterval(tick, 1000)
    return () => clearInterval(timer)
  }, [rate])
  if (!rate) return null
  const retryIn = Math.ceil((rate.retryAt - now) / 1000)
  const quota = ['hour', 'day'].flatMap(period => {
    const cap = rate[period]
    if (!cap || cap.resets_at * 1000 <= now) return []
    return [`${number(cap.remaining)}/${number(cap.limit)} left this ${period}`]
  })
  return <>
    {!!quota.length && <p className="lucky-rate lucky-muted" aria-label="Lucky Stats request quota">{quota.join(' · ')}</p>}
    {retryIn > 0 && <p className="lucky-notice" role="status">Try again in {retryIn} s.</p>}
  </>
}

function ConnectForm({ call, onConnect }) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  async function submit(event) {
    event.preventDefault()
    const input = event.currentTarget.elements.api_key
    const key = input.value.trim()
    setPending(true)
    setError('')
    input.value = ''
    try {
      onConnect(await call('POST', '/connection', { body: { api_key: key } }))
    } catch (problem) {
      setError(problem.message)
    } finally {
      setPending(false)
    }
  }
  return (
    <section className="lucky-panel lucky-connect">
      <div className="lucky-stack">
        <h2>Connect Lucky Stats</h2>
        <p className="lucky-muted">Create an API key in your <LuckyLink className="lucky-link" url={ACCOUNT_SETTINGS}>Account Settings</LuckyLink>
          {' '}for ratings, standings, regional PR and Fantasy Draft.</p>
      </div>
      <form className="lucky-connect-form" onSubmit={submit}>
        <label htmlFor="lucky-api-key">API key</label>
        <div className="lucky-form-line">
          <input id="lucky-api-key" type="password" name="api_key" placeholder="Paste your Lucky Stats API key"
            autoComplete="off" spellCheck={false} maxLength={510} required disabled={pending} />
          <button className="btn-primary" type="submit" disabled={pending}>{pending ? 'Checking…' : 'Check key'}</button>
        </div>
        {error && <p className="lucky-problem" role="alert">{error}</p>}
      </form>
    </section>
  )
}

const SEARCH_LABELS = {
  players: ['Player tag', 'Search for a tag or alias'],
  regions: ['Region name', 'Search for a region'],
  events: ['Tournament or bracket name', 'Search for a tournament or bracket'],
}

function Search({ call, type = 'players', onChoose, action, omitId }) {
  const inputId = useId()
  const [label, placeholder] = SEARCH_LABELS[type]
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const pictures = usePlayerPictures(call, type === 'players' ? results : null, 'id')

  async function search(event) {
    event.preventDefault()
    setResults(null)
    if (KEY_PATTERN.test(query)) {
      setQuery('')
      setError(KEY_IN_SEARCH)
      return
    }
    setPending(true)
    setError('')
    try {
      const data = await call('GET', `/${type}`, { query: { q: query.trim() } })
      setResults(omitId == null ? data[type] : data[type].filter(result => String(result.id) !== String(omitId)))
    } catch (problem) {
      setError(problem.message)
    } finally {
      setPending(false)
    }
  }

  async function choose(result) {
    setPending(true)
    setError('')
    try {
      await onChoose(result)
      setResults(null)
    } catch (problem) {
      setError(problem.message)
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="lucky-search">
      <form onSubmit={search}>
        <label htmlFor={inputId}>{label}</label>
        <div className="lucky-form-line">
          <input id={inputId} value={query} onChange={event => setQuery(event.target.value)}
            placeholder={placeholder} maxLength={100} disabled={pending} />
          <button className="btn-primary" type="submit" disabled={query.trim().length < 2 || pending}>Search</button>
        </div>
      </form>
      {error && <p className="lucky-problem" role="alert">{error}</p>}
      {pending && <p className="lucky-muted" role="status">Contacting Lucky Stats…</p>}
      {results?.length === 0 && <p className="lucky-muted" role="status">No matching {type}.</p>}
      {!!results?.length && <ul className="lucky-results" aria-label={`${label} search results`}>
        {results.map(result => {
          const name = type === 'players' ? result.gamerTag : type === 'events' ? eventName(result) : result.name
          const startgg = result.externalIds?.startggUserId || result.externalIds?.startggPlayerId
          const parrygg = result.externalIds?.parryggUserId
          const tagDetail = [result.mainCharacter, ...(result.aliases || []),
            startgg && `Start.gg #${startgg}`, parrygg && `Parry.gg #${parrygg}`].filter(Boolean).join(' · ')
          const eventDetail = [bracketName(result) !== name && bracketName(result),
            eventDate(result.tournament?.startAt ?? result.startAt, result.tournament?.timezone)].filter(Boolean).join(' · ')
          const detail = type === 'players' ? tagDetail : type === 'events' ? eventDetail : ''
          const actionName = type === 'events' && bracketName(result) && bracketName(result) !== name
            ? `${name} · ${bracketName(result)}` : name
          return <li key={result.id ?? result.selector?.slug}>
            <div>{type === 'players' ? <strong className="lucky-name-with-avatar">
              <PlayerAvatar player={result} url={luckyImageUrl(result.profileImageUrl) || pictures?.[result.id]} size="row" />{name}
            </strong> : <strong>{type === 'regions' ? <RegionLabel region={result} /> : name}</strong>}
              {type === 'players' && <PlayerLabels player={result} />}
              {detail && <span className="lucky-muted">{detail}</span>}
              {type === 'events' ? <EventLink url={result.url} />
                : <LuckyLink className="lucky-link" url={result.url}>View on Lucky Stats</LuckyLink>}</div>
            <button className="btn-secondary" type="button" aria-label={`${action}: ${actionName}`}
              disabled={pending} onClick={() => choose(result)}>{action}</button>
          </li>
        })}
      </ul>}
    </div>
  )
}

function Opponent({ call, own, opponent }) {
  const [includeOnline, setIncludeOnline] = useState(false)
  const [query] = useState({ id: opponent.id })
  const comparison = String(own.id) !== String(opponent.id)
  const matchupQuery = useMemo(() => ({ ...query, include_online: includeOnline }), [query, includeOnline])
  const profile = useResource(call, '/profile', query)
  const headToHead = useResource(call, comparison ? '/matchup' : null, matchupQuery)
  const resolved = profile.data?.player
  const comparedPlayer = withStreamArtwork(resolved
    ? { ...resolved, ...mainCharacterArtwork(resolved, opponent), profileImageUrl: resolved.profileImageUrl || opponent.profileImageUrl }
    : opponent, headToHead.data?.players)
  return <>
    {comparison && <MatchupCard matchup={headToHead.data?.matchup} own={withStreamArtwork(own, headToHead.data?.players)}
      opponent={comparedPlayer} player={profile.data?.player} includeOnline={includeOnline} setIncludeOnline={setIncludeOnline}>
      {headToHead.error && <ResourceStatus resource={headToHead} />}
    </MatchupCard>}
    {profile.data ? <PlayerCard player={comparedPlayer} /> : <ResourceStatus resource={profile} loading="Loading player…" />}
  </>
}

function Lookup({ call, own, opponent, setOpponent, canBatch }) {
  return <>
    <section className="lucky-panel lucky-search-panel">
      <h2>Look up a player</h2>
      <Search call={call} action="Compare" omitId={own.id} onChoose={setOpponent} />
    </section>
    {canBatch && <BatchLookup call={call} onPlayer={setOpponent} />}
    {opponent && <Opponent key={opponent.id} call={call} own={own} opponent={opponent} />}
  </>
}

function refreshStaleStandings({ loadedAt, retry }) {
  if (loadedAt != null && Date.now() - loadedAt >= REGION_TTL_MS) retry()
}

function YourRegion({ call, own, active }) {
  const [other, setOther] = useState(null)
  const [homeSeason, setHomeSeason] = useState('')
  const [otherSeason, setOtherSeason] = useState('')
  const [expandedHome, setExpandedHome] = useState(null)
  const [expandedOther, setExpandedOther] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const searchId = useId()
  const homeQuery = useMemo(() => ({ ...expandedHome, season_id: homeSeason || undefined,
    limit: expandedHome ? 50 : undefined }), [homeSeason, expandedHome])
  const otherQuery = useMemo(() => ({ ...other?.selector, season_id: otherSeason || undefined,
    limit: expandedOther ? 50 : undefined }), [other, otherSeason, expandedOther])
  const home = useResource(call, own ? '/region' : null, homeQuery)
  const away = useResource(call, other ? '/region' : null, otherQuery)
  const resource = other ? away : home
  const homeRegion = (home.data ?? home.previousData)?.region
  const awayRegion = (away.data ?? away.previousData)?.region
  const region = other ? (awayRegion && String(awayRegion.id ?? awayRegion.slug) === String(other.id ?? other.slug)
    ? awayRegion : null) : homeRegion
  const pictures = usePlayerPictures(call, region?.rankings?.rows)

  // Keep the results mounted across views and revalidate on return after the region cache window.
  const refreshStandings = useEffectEvent(() => refreshStaleStandings(resource))
  useEffect(() => { if (active) refreshStandings() }, [active])

  function chooseRegion(result) {
    setOther(result)
    setOtherSeason('')
    setExpandedOther(false)
    setSearchOpen(false)
  }

  function chooseSeason(season) {
    if (other) {
      setOtherSeason(season)
      setExpandedOther(false)
    } else {
      setHomeSeason(season)
      setExpandedHome(null)
    }
  }

  function returnHome() {
    setOther(null)
    setSearchOpen(false)
    refreshStaleStandings(home)
  }

  function expandStandings() {
    if (other) setExpandedOther(true)
    else setExpandedHome(home.data.selector)
  }

  const findRegion = !other && (!own || home.data?.region === null)
  const search = (findRegion || searchOpen) && <div id={searchId}>
    <Search call={call} type="regions" omitId={homeRegion?.id} action="Show standings" onChoose={chooseRegion} />
  </div>
  const actions = !findRegion && (region || other || home.error) && <div className="lucky-inline">
    <button className="btn-secondary" type="button" aria-expanded={searchOpen} aria-controls={searchOpen ? searchId : undefined}
      onClick={() => setSearchOpen(open => !open)}>{searchOpen ? 'Hide region search' : 'View another region'}</button>
    {other && homeRegion && <button className="lucky-link lucky-region-back" type="button"
      onClick={returnHome}>Back to my region</button>}
  </div>

  const canExpand = resource.data?.selector && !(other ? expandedOther : expandedHome)
  return <div className="lucky-stack lucky-region-view" hidden={!active}>
    <ResourceStatus resource={resource} loading="Loading regional standings…" />
    {region ? <RegionCard region={region} pictures={pictures} own={own} seasonId={other ? otherSeason : homeSeason}
      onSeason={chooseSeason} onShowMore={canExpand ? expandStandings : undefined} actions={actions}>{search}</RegionCard> : <>
      {actions}
      {search && <section className="lucky-panel lucky-search-panel">
        <h2>Find your region</h2>
        <p className="lucky-muted">Choose a public region to see its current standings.</p>
        {search}
      </section>}
    </>}
  </div>
}

const SOURCE_NAMES = { luckystats: 'Lucky Stats', startgg: 'Start.gg', parrygg: 'Parry.gg', liquipedia: 'Liquipedia' }

function BatchLookup({ call, onPlayer }) {
  const [query, setQuery] = useState(null)
  const resource = useResource(call, query ? '/players/batch' : null, query)
  return <section className="lucky-panel lucky-search-panel">
    <h2>Batch player lookup</h2>
    <form onSubmit={event => {
      event.preventDefault()
      const { ids, source } = event.currentTarget.elements
      setQuery({ ids: ids.value.trim(), source: source.value })
    }}>
      <label htmlFor="lucky-batch-ids">Player IDs</label>
      <div className="lucky-form-line">
        <input id="lucky-batch-ids" name="ids" placeholder="Up to 25 comma-separated IDs" required maxLength={800} />
        <select aria-label="Player ID source" name="source">
          {Object.entries(SOURCE_NAMES).filter(([id]) => id !== 'liquipedia')
            .map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button className="btn-primary" type="submit">Look up players</button>
      </div>
    </form>
    <ResourceStatus resource={resource} loading="Loading players…" />
    {resource.data && (resource.data.players.length ? <ul className="lucky-results">
      {resource.data.players.map(player => <li key={player.id}>
        <div><strong>{player.gamerTag}</strong><PlayerLabels player={player} />
          <LuckyLink className="lucky-link" url={player.url}>View on Lucky Stats</LuckyLink></div>
        <button type="button" className="btn-secondary" onClick={() => onPlayer(player)}>Open player</button>
      </li>)}
    </ul> : <p className="lucky-muted">No players matched those IDs.</p>)}
  </section>
}

function StartggLookup({ onOpen, compact }) {
  const id = useId()
  const [error, setError] = useState('')
  const form = <form onSubmit={event => {
    event.preventDefault()
    const reference = startggEventFromInput(event.currentTarget.elements.event_id.value.trim())
    setError(reference ? '' : 'Enter a start.gg event ID or full event URL.')
    if (reference) onOpen(reference)
  }}>
    <label htmlFor={id}>start.gg event ID or URL</label>
    <div className="lucky-form-line">
      <input id={id} name="event_id" required maxLength={240} onChange={() => setError('')} />
      <button className="btn-secondary" type="submit">Open start.gg bracket</button>
    </div>
    {error && <p className="lucky-problem" role="alert">{error}</p>}
  </form>
  return compact ? <details><summary>Open a start.gg bracket directly</summary>{form}</details>
    : form
}

function EventResults({ call, own, selection, history, onQuery, onPlayer, connected }) {
  const { query, startgg, fromNearby } = selection
  const details = useRef(null)
  useEffect(() => {
    if (fromNearby) details.current?.focus()
  }, [fromNearby])
  const resource = useResource(call, connected && query ? '/event' : null, query)
  const lucky = connected && query ? resource.data?.event : null
  const luckyMatch = luckyStartggEvent(lucky)
  const showLucky = lucky && (!startgg || matchesStartggEvent(startgg, luckyMatch))
  const pictures = usePlayerPictures(call, showLucky ? lucky.standings?.rows : null)
  const reference = startgg || luckyMatch
  const historyEvent = history?.eventRows.find(row => matchesStartggEvent(row.event, reference))?.event
  const run = history?.events.find(run => matchesStartggEvent(run.event, reference))
  const bracket = reference && {
    ...reference,
    ...(historyEvent || run?.event || startgg),
    id: historyEvent?.id || run?.event.id || reference.id || (showLucky ? luckyMatch?.id : null),
    slug: historyEvent?.slug || run?.event.slug || reference.slug || (showLucky ? luckyMatch?.slug : null),
    entrants: historyEvent?.entrants ?? run?.event.entrants ?? startgg?.entrants ?? (showLucky ? lucky.numEntrants : null),
  }
  const sources = resource.error?.data?.allowed_sources
  return <div className="lucky-stack" ref={details} tabIndex={fromNearby ? -1 : undefined} aria-label="Selected event" role="region">
    {connected && query && (sources?.length ? <section className="lucky-panel lucky-source">
      <p role="alert">{resource.error.message}</p>
      <div className="lucky-inline">{sources.map(source => <button type="button" className="btn-secondary" key={source}
        onClick={() => onQuery({ id: query.id, source })}>{SOURCE_NAMES[source]}</button>)}</div>
    </section> : !(startgg && resource.error?.status === 404) &&
      <ResourceStatus resource={resource} loading={startgg ? 'Looking for Lucky Stats standings…' : 'Loading event…'} />)}
    {showLucky && <EventCard event={lucky} pictures={pictures} ownId={own?.id} onEvent={event => onQuery({ id: event.id, source: 'luckystats' })}
      onPlayer={own ? onPlayer : null} />}
    {bracket && <TournamentEvent event={bracket} run={run} replayRevision={history?.replayRevision} />}
  </div>
}

function Events({ call, own, connected, selection, setSelection, history, onOpenStartgg, onPlayer }) {
  const [searchOpen, setSearchOpen] = useState(!selection)
  const searchId = useId()
  const onQuery = query => {
    setSelection({ query })
    setSearchOpen(false)
  }
  const choose = result => onQuery({ id: result.id, source: 'luckystats' })
  const openStartgg = (reference, fromNearby) => {
    onOpenStartgg(reference, fromNearby)
    setSearchOpen(false)
  }
  return <>
    <NearbyEvents onOpen={reference => openStartgg(reference, true)} />
    <section className="lucky-panel lucky-search-panel">
      <div className="lucky-account-line">
        <h2>Find a tournament</h2>
        {selection && <button type="button" className="btn-secondary" aria-expanded={searchOpen} aria-controls={searchId}
          onClick={() => setSearchOpen(open => !open)}>{searchOpen ? 'Hide event search' : 'Search events'}</button>}
      </div>
      <div id={searchId} className="lucky-stack lucky-event-search" hidden={!searchOpen}>
        {connected ? <>
          <Search call={call} type="events" action="Open event" onChoose={choose} />
          <details>
            <summary>Look up by ID or slug</summary>
            <form onSubmit={event => {
              event.preventDefault()
              const id = event.currentTarget.elements.event_id.value.trim()
              if (id) onQuery({ id })
            }}>
              <label htmlFor="lucky-event-id">Event ID or tournament slug</label>
              <div className="lucky-form-line"><input id="lucky-event-id" name="event_id" required maxLength={240} />
                <button className="btn-secondary" type="submit">Look up event</button></div>
            </form>
          </details>
          <StartggLookup onOpen={openStartgg} compact />
        </> : <StartggLookup onOpen={openStartgg} />}
      </div>
    </section>
    {selection && <EventResults key={JSON.stringify(selection)} call={call} own={own} selection={selection}
      history={history} onQuery={onQuery} onPlayer={onPlayer} connected={connected} />}
  </>
}

function FantasyLeaderboard({ call, contestId }) {
  const [query, setQuery] = useState(null)
  const resource = useResource(call, query ? '/fantasy/leaderboard' : null, query)
  const contest_id = contestId || undefined
  return <section className="lucky-panel lucky-search-panel">
    <div className="lucky-account-line"><h2>Leaderboards</h2>
      <div className="lucky-inline lucky-panel-tools">
        <button className="btn-secondary" type="button" onClick={() => setQuery({ contest_id })}>Load global</button>
      </div>
    </div>
    <form onSubmit={event => {
      event.preventDefault()
      const league_id = event.currentTarget.elements.league_id.value.trim()
      if (league_id) setQuery({ contest_id, league_id })
    }}>
      <label htmlFor="lucky-league-id">Your league ID</label>
      <div className="lucky-form-line">
        <input id="lucky-league-id" name="league_id" maxLength={100} required placeholder="Enter an ID from Lucky Stats" />
        <button className="btn-secondary" type="submit">Load league</button>
      </div>
    </form>
    <ResourceStatus resource={resource} loading="Loading leaderboard…" />
    {resource.data && <Leaderboard data={resource.data.leaderboard} league={query.league_id} contest={contestId} />}
  </section>
}

function Fantasy({ call }) {
  const [status, setStatus] = useState('')
  const [selected, selectContest] = useState(null)
  const contestFilter = useMemo(() => ({ status: status || undefined }), [status])
  const contests = useResource(call, '/fantasy/contests', contestFilter)
  const contest = useResource(call, selected ? '/fantasy/contest' : null, selected)
  const current = contest.data?.contest
  const items = contests.data?.contests
  return <>
    <section className="lucky-panel lucky-search-panel">
      <div className="lucky-account-line">
        <h2>Fantasy Draft contests</h2>
        <div className="lucky-inline lucky-panel-tools">
          <label className="lucky-inline">Contest status
            <select value={status} onChange={event => setStatus(event.target.value)}>
              <option value="">All</option>
              {Object.entries(STATUS_NAMES).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </label>
        </div>
      </div>
      <ResourceStatus resource={contests} loading="Loading contests…" />
      {items && (items.length ? <ul className="lucky-results lucky-contest-list" aria-label="Fantasy contests">
        {items.map(item => <li key={item.id}>
          <div><strong>{item.name}</strong>
            <span className="lucky-muted">{[STATUS_NAMES[item.status] || item.status, eventDate(item.locksAt)].filter(Boolean).join(' · ')}</span>
            <LuckyLink className="lucky-link" url={item.url}>View on Lucky Stats</LuckyLink>
          </div>
          <button className="btn-secondary" type="button" aria-label={`Open contest: ${item.name}`}
            onClick={() => selectContest({ id: item.id })}>Open contest</button>
        </li>)}
      </ul> : <p className="lucky-muted">No contests match this status.</p>)}
    </section>
    <ResourceStatus resource={contest} loading="Loading contest and saved draft…" />
    {current && <ContestCard contest={current} draft={contest.data.myDraft} />}
    <FantasyLeaderboard key={current?.id ?? 'all'} call={call} contestId={current?.id} />
    {!current && <LuckyLink className="lucky-link" url={FANTASY_SITE}>View Fantasy on Lucky Stats</LuckyLink>}
  </>
}

const VIEWS = [['card', 'Me'], ['lookup', 'Players'], ['events', 'Events'], ['region', 'Region'], ['fantasy', 'Fantasy']]

function StatsViews({ call, current, canBatch, onPickProfile, initial, onConnect, onLinkStartgg }) {
  const [view, setView] = useState('card')
  const [regionOpened, setRegionOpened] = useState(false)
  const [opponent, setOpponent] = useState(null)
  const [selection, setSelection] = useState(null)
  const [history, setHistory] = useState(null)
  const nav = useRef(null)
  const connected = Boolean(current?.connected)
  const player = current?.player
  const profile = useResource(call, player ? '/profile' : null)
  const loaded = profile.data?.player
  const profileReady = Boolean(player && loaded && String(loaded.id) === String(player.id))
  const own = profileReady ? loaded : player
  useEffect(() => {
    nav.current?.closest('.app-panel--scroll')?.scrollTo(0, 0)
  }, [view])
  useEffect(() => {
    if (!connected) {
      setRegionOpened(false)
      setOpponent(null)
      setSelection(previous => previous?.startgg ? previous : null)
    }
  }, [connected])

  function openStartggEvent(startgg, fromNearby = false) {
    const id = startgg.id || startgg.slug
    setSelection({ startgg, fromNearby, query: { id: String(id), source: 'startgg' } })
    setView('events')
  }

  const connectCard = current ? <ConnectForm call={call} onConnect={connection => {
    onConnect(connection)
    if (view === 'lookup' || view === 'fantasy') setView('card')
    if (view === 'region') setRegionOpened(true)
  }} /> : <ResourceStatus resource={initial} loading="Loading Lucky Stats…" />

  return <>
    <nav ref={nav} className="lucky-view-nav" aria-label="Lucky Stats views">
      {VIEWS.filter(([id]) => !connected || player || ['card', 'events', 'region'].includes(id))
        .map(([id, label]) => <button key={id} type="button" aria-pressed={view === id}
          onClick={() => { setView(id); if (id === 'region' && connected) setRegionOpened(true) }}>{label}</button>)}
    </nav>
    {view === 'card' && (!connected ? connectCard : !player ? <section className="lucky-panel lucky-setup">
      <h2>Find your player profile</h2>
      <p className="lucky-muted">Your API key is connected. Search for the tag you enter tournaments with.</p>
      <Search call={call} action="This is me" onChoose={async result => {
        await onPickProfile(result)
        setRegionOpened(false)
      }} />
    </section> : profileReady ? <PlayerCard player={own} showDetails={false} onFindEvent={() => {
      setSelection(null)
      setView('events')
    }} />
      : <ResourceStatus resource={profile} loading="Loading your profile…" />)}
    <section hidden={view !== 'card'} className="lucky-panel lucky-tournaments" aria-labelledby="my-tournaments">
      <h2 id="my-tournaments">My tournaments</h2>
      <MyTournaments onGoToSettings={onLinkStartgg} onOpenEvent={openStartggEvent} onHistory={setHistory} />
    </section>
    {view === 'card' && profileReady && <PlayerCardDetails player={own} />}
    {view === 'events' && <Events call={call} own={own} connected={connected} selection={selection} setSelection={setSelection}
      history={history} onOpenStartgg={openStartggEvent} onPlayer={player => { setOpponent(player); setView('lookup') }} />}
    {!connected && !['card', 'events'].includes(view) && connectCard}
    {connected && view === 'lookup' && own && <Lookup call={call} own={own} opponent={opponent} setOpponent={setOpponent} canBatch={canBatch} />}
    {connected && regionOpened && <YourRegion key={player?.id} call={call} own={own} active={view === 'region'} />}
    {connected && view === 'fantasy' && own && <Fantasy call={call} />}
  </>
}

export default function LuckyStatsPage({ onLinkStartgg }) {
  const [rate, setRate] = useState(null)
  const [connection, setConnection] = useState(null)
  const [disconnecting, setDisconnecting] = useState(false)
  const [disconnectError, setDisconnectError] = useState('')

  const call = useCallback(async (method, path, options) => {
    if (Object.values(options?.query ?? {}).some(value => typeof value === 'string' && KEY_PATTERN.test(value))) {
      throw new Error(KEY_IN_SEARCH)
    }
    const updateRate = data => {
      if (data?.rate_limit && !options?.signal?.aborted) {
        setRate({ ...data.rate_limit, retryAt: Date.now() + data.rate_limit.retry_after * 1000 })
      }
    }
    try {
      const data = await api.request(ROOT + path, { method, ...options })
      updateRate(data)
      return data
    } catch (error) {
      updateRate(error.data)
      throw error
    }
  }, [])

  const initial = useResource(call, '/connection')
  const current = connection || initial.data

  async function disconnect() {
    setDisconnecting(true)
    setDisconnectError('')
    try {
      setConnection(await call('DELETE', '/connection'))
      setRate(null)
    } catch (problem) {
      setDisconnectError(problem.message)
    } finally {
      setDisconnecting(false)
    }
  }

  return (
    <div className="lucky-page">
      <header className="lucky-page-header">
        <h1>Lucky Stats</h1>
        <div className="lucky-page-tools">
          <LuckyCredit />
          {current?.connected && <button className="btn-secondary" type="button" disabled={disconnecting} onClick={disconnect}>
            {disconnecting ? 'Disconnecting…' : 'Disconnect'}
          </button>}
        </div>
      </header>
      <RateNotice rate={rate} />
      {disconnectError && <p className="lucky-problem" role="alert">{disconnectError}</p>}
      <StatsViews call={call} current={current} canBatch={rate?.can_batch} onLinkStartgg={onLinkStartgg}
        initial={initial} onConnect={setConnection}
        onPickProfile={async player => setConnection(await call('POST', '/profile', { body: { id: player.id } }))} />
    </div>
  )
}
