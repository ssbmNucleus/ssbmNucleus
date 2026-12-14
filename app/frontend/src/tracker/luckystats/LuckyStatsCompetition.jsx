import { httpsUrl, LuckyLink } from './LuckyStatsBrand'
import { Metric, PlayerAvatar, PlayerLabels, number, record, signed } from './LuckyStatsCards'

const EVENT_HOSTS = ['luckystats.gg', 'start.gg', 'www.start.gg']

export function EventLink({ url, children = 'View on Lucky Stats' }) {
  const href = httpsUrl(url, EVENT_HOSTS)
  return href && <LuckyLink className="lucky-link" url={href} hosts={EVENT_HOSTS}>
    {new URL(href).hostname === 'luckystats.gg' ? children : 'View on Start.gg'}
  </LuckyLink>
}

export const eventName = event => event.tournament?.name ?? event.tournamentName ?? event.name ?? event.eventName
export const bracketName = event => event.bracketName ?? event.eventName ?? event.name
export const tierName = tier => typeof tier === 'string'
  ? tier.toLowerCase().replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase()) : null

export function eventDate(value, timeZone) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  try {
    return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone }).format(date)
  } catch {
    return null
  }
}

export function EventCard({ event, pictures, ownId, onEvent, onPlayer }) {
  const tournament = event.tournament || {}
  const tier = event.rankingTier
  const rows = event.standings?.rows || []
  const siblings = event.otherEvents || []
  const starts = eventDate(tournament.startAt, tournament.timezone)
  const ends = eventDate(tournament.endAt, tournament.timezone)
  const location = [tournament.city, tournament.state, tournament.country].filter(Boolean).join(', ')
  const details = [bracketName(event) !== eventName(event) && bracketName(event),
    [starts, ends && ends !== starts && ends].filter(Boolean).join(' – '),
    event.isOnline ? 'Online' : location].filter(Boolean).join(' · ')
  return <section className="lucky-panel" aria-label="Event details">
    <div className="lucky-account-line">
      <div><h2>{eventName(event)}</h2>{details && <p className="lucky-muted">{details}</p>}</div>
      <EventLink url={event.url}>View Lucky Stats event</EventLink>
    </div>
    <dl className="lucky-metrics lucky-metrics--headline">
      <Metric label="Entrants" value={number(event.numEntrants ?? tier?.entrantCount)} />
      <Metric label="Tier" value={tierName(tier?.tier) ? <span className="lucky-title-chip"
        data-title={tier?.tier?.toLowerCase()}>{tierName(tier.tier)}</span> : '—'} />
      <Metric label="First-place points" value={number(tier?.firstPlacePoints)}
        note={tier?.basePoints != null && tier.basePoints !== tier.firstPlacePoints ? `${number(tier.basePoints)} base points` : null} />
      <Metric label="Sets" value={number(event.stats?.setCount)} />
      <Metric label="Upsets" value={number(event.stats?.upsetCount)} />
    </dl>
    <h3>Standings</h3>
    {rows.length ? <div className="lucky-table-scroll">
      <table className="lucky-table" aria-label="Event standings">
        <thead><tr><th scope="col">Place</th><th scope="col">Player</th><th scope="col">Main</th><th scope="col">Set record</th>
          <th scope="col">Elo</th><th scope="col">Elo change</th><th scope="col" title="Tournament performance rating">TPR</th>
          <th scope="col">Performance</th></tr></thead>
        <tbody>{rows.map(row => {
          const name = row.gamerTag || row.entrantName
          const profileImageUrl = pictures?.[row.playerId] ?? row.profileImageUrl
          const isMe = row.playerId != null && String(row.playerId) === String(ownId)
          return <tr key={row.playerId ?? row.entrantName} className={isMe ? 'lucky-own-row' : undefined}>
            <td>{number(row.placement)}</td>
            <th scope="row">
              <div className="lucky-name-with-avatar">
                <PlayerAvatar player={row} url={profileImageUrl} name={name} size="row" />
                <div>
                  {row.playerId && onPlayer ? <button type="button" className="lucky-text-button"
                    onClick={() => onPlayer({ id: row.playerId, gamerTag: name, profileImageUrl,
                      mainCharacter: row.mainCharacter, mainCharacterColorIndex: row.mainCharacterColorIndex })}>{name}</button> : name}
                  {isMe && <small> (you)</small>}
                  <LuckyLink className="lucky-link lucky-row-link" url={row.playerUrl}>
                    <span className="lucky-sr-only">View {name} on Lucky Stats</span>
                  </LuckyLink>
                  <PlayerLabels player={row} />
                </div>
              </div>
            </th>
            <td>{row.mainCharacter || '—'}</td><td>{record(row)}</td><td>{number(row.elo)}</td>
            <td>{signed(row.eloDelta)}</td><td>{number(row.performance?.tpr)}</td><td>{number(row.performance?.performanceScore)}</td>
          </tr>
        })}</tbody>
      </table>
    </div> : <p className="lucky-muted">No public standings yet.</p>}
    {event.standings?.total > rows.length && <p className="lucky-muted">Showing {number(rows.length)} of {number(event.standings.total)} standings.</p>}
    {!!siblings.length && <div className="lucky-stack">
      <h3>Other brackets</h3>
      <ul className="lucky-results">{siblings.map(sibling => <li key={sibling.id}>
        <div><strong>{bracketName(sibling)}</strong>
          <EventLink url={sibling.url} /></div>
        <button type="button" className="btn-secondary" onClick={() => onEvent(sibling)}>Open bracket</button>
      </li>)}</ul>
    </div>}
  </section>
}

export const FANTASY_SITE = 'https://luckystats.gg/fantasymelee'
export const STATUS_NAMES = { open: 'Open', locked: 'Locked', settled: 'Settled' }

export function ContestCard({ contest, draft }) {
  const pool = contest.pool || []
  const names = new Map(pool.map(player => [String(player.id), player.gamerTag]))
  const nameOf = id => names.get(String(id)) || `Player #${id}`
  const date = eventDate(contest.locksAt)
  const picks = new Set((draft?.playerIds || []).map(String))
  const contestUrl = httpsUrl(contest.url) || (contest.id != null
    ? `${FANTASY_SITE}?contest=${encodeURIComponent(contest.id)}` : null)
  const contestAction = contest.status === 'open'
    ? (draft ? 'Edit my draft on Lucky Stats' : 'Enter on Lucky Stats')
    : 'View contest on Lucky Stats'
  return <section className="lucky-panel" aria-label="Fantasy contest">
    <div className="lucky-account-line">
      <div><h2>{contest.name}</h2>
        <p className="lucky-muted">{[STATUS_NAMES[contest.status] || contest.status, tierName(contest.tier),
          date && `Locks ${date}`, contest.poolCount != null && `${number(contest.poolCount)} players`].filter(Boolean).join(' · ')}</p>
      </div>
      <div className="lucky-inline lucky-panel-tools">
        <LuckyLink className="btn-secondary lucky-button-link" url={contestUrl}>{contestAction}</LuckyLink>
      </div>
    </div>
    <div className="lucky-draft">
      <h3>My saved draft</h3>
      {draft ? <>
        <strong>{draft.teamName || 'My team'}</strong>
        {!!picks.size && <p>{Array.from(picks, nameOf).join(' · ')}</p>}
        <p className="lucky-muted">{[draft.winnerId && `Champion pick · ${nameOf(draft.winnerId)}`,
          typeof draft.globalOptIn === 'boolean' && (draft.globalOptIn ? 'Entered globally' : 'Global entry off')].filter(Boolean).join(' · ')}</p>
      </> : <p className="lucky-muted">This account has no saved draft for this contest.</p>}
      {contest.championId != null && <p className="lucky-muted">Contest champion · {nameOf(contest.championId)}</p>}
    </div>
    <h3>Draft pool</h3>
    {pool.length ? <div className="lucky-table-scroll lucky-pool">
      <table className="lucky-table" aria-label="Fantasy draft pool">
        <thead><tr><th scope="col">Seed</th><th scope="col">Player</th><th scope="col">Cost</th><th scope="col">Rating</th>
          <th scope="col">Lucky Rank</th></tr></thead>
        <tbody>{pool.map(row => <tr key={row.id} className={picks.has(String(row.id)) ? 'lucky-own-row' : undefined}>
          <td>{number(row.seed)}</td><th scope="row">{row.gamerTag}{picks.has(String(row.id)) && <small> (your pick)</small>}
            <PlayerLabels player={row} /></th>
          <td>{number(row.cost)}</td><td>{number(row.rating)}</td><td>{number(row.luckyRankPosition)}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="lucky-muted">The draft pool is unavailable.</p>}
  </section>
}

function StandingTable({ title, standings }) {
  const rows = Array.isArray(standings) ? standings : standings?.rows || standings?.entries
  if (!rows?.length) return <p className="lucky-muted">No {title.toLowerCase()} are available.</p>
  return <div className="lucky-table-scroll">
    <table className="lucky-table" aria-label={title}>
      <caption>{title}</caption>
      <thead><tr><th scope="col">Rank</th><th scope="col">Entry</th><th scope="col">Points</th></tr></thead>
      <tbody>{rows.map((row, index) => <tr key={row.id ?? row.userId ?? index}>
        <td>{number(row.rank ?? row.placement ?? index + 1)}</td>
        <th scope="row">{row.teamName ?? row.displayName ?? row.username ?? row.name ?? row.user?.displayName ?? row.user?.username ?? '—'}</th>
        <td>{number(row.points ?? row.totalPoints ?? row.score)}</td>
      </tr>)}</tbody>
    </table>
  </div>
}

export function Leaderboard({ data, league, contest }) {
  const standings = data.standings ?? data.leagueStandings ?? data.globalStandings ?? data.rows ?? data.leaderboard
  return <>
    <StandingTable title={league ? 'League standings' : 'Global standings'} standings={standings} />
    {contest && <StandingTable title="Contest standings" standings={data.eventStandings} />}
  </>
}
