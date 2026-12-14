import { useState } from 'react'
import { BACKEND_URL } from '../../shared/config/config'
import { CHARACTERS } from '../../shared/data/meleeNames'
import { LuckyImage, LuckyLink } from './LuckyStatsBrand'

const ratingFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const percentFormat = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 })
export const number = value => Number.isFinite(value) ? ratingFormat.format(value) : '—'
const rank = value => Number.isFinite(value) ? `#${number(value)}` : '—'
export const signed = value => Number.isFinite(value) ? `${value > 0 ? '+' : ''}${number(value)}` : '—'
export const record = row => row.wins != null && row.losses != null ? `${number(row.wins)}–${number(row.losses)}` : '—'

export function Metric({ label, value, note, description }) {
  return (
    <div className="lucky-metric">
      <dt title={description}>{label}</dt>
      <dd>{value}</dd>
      {note && <dd className="lucky-metric-note">{note}</dd>}
    </div>
  )
}

const ADVANCED_METRICS = [
  ['overall', 'OVR+', 'Overall'], ['opk', 'OPK+', 'Punish'],
  ['def', 'DEF+', 'Survival'], ['neutral', 'NEU+', 'Neutral'],
]

// Lucky Stats' published Elo bands, used when the API omits the title.
const ELO_TITLES = [
  [2600, 'Grandmaster'], [2400, 'Master'], [2100, 'Diamond'], [1800, 'Platinum'],
  [1500, 'Gold'], [1200, 'Silver'], [1000, 'Bronze'], [-Infinity, 'Iron'],
]
const CLASS_KEYS = ['summit', 'world-class', 'major-threat', 'national-threat', 'regional-threat', 'ranked']
const PROFILE_SECTIONS = ['Elo history', 'Tournament history', 'Head-to-head history', 'Premium analytics']
const profilePath = id => id == null ? null : `/player/${encodeURIComponent(id)}`

function ProfileLink({ id, section }) {
  return <LuckyLink className="lucky-link" url={profilePath(id)}>
    View on Lucky Stats<span className="lucky-sr-only"> — {section}</span>
  </LuckyLink>
}

function topPercent(value) {
  return Number.isFinite(value) && value >= 0 && value <= 100 ? `Top ${percentFormat.format(value / 100)}` : null
}

function classKey(playerClass) {
  return playerClass?.key || playerClass?.name?.toLowerCase().replaceAll(' ', '-')
}

export function ClassBadge({ playerClass, luckyRank, featured = false }) {
  if (!playerClass?.name && !featured) return null
  const key = classKey(playerClass)
  const placement = playerClass?.rank
  return <span className={featured ? 'lucky-class lucky-class--featured' : 'lucky-class'}
    data-tier={CLASS_KEYS.includes(key) ? key : undefined}>
    <LuckyImage className="lucky-class-icon" url={playerClass?.svgUrl} />
    <span>
      <strong>{playerClass?.name || '—'}</strong>
      {featured && (placement != null || luckyRank?.rank != null) &&
        <small>{placement != null ? `Class rank ${rank(placement)}` : `Lucky Rank ${rank(luckyRank.rank)}`}</small>}
    </span>
  </span>
}

function primaryRegion(player) {
  const regions = player?.regions || []
  const name = player?.primaryRegion
  return regions.find(region => region.name && region.name === name)
    || regions.find(region => region.isPrimary)
    || (name ? { name } : regions[0])
}

export function mainCharacterArtwork(player, fallback) {
  const sameMain = !player.mainCharacter || player.mainCharacter === fallback.mainCharacter
  return {
    mainCharacter: player.mainCharacter || fallback.mainCharacter,
    mainCharacterColorIndex: player.mainCharacterColorIndex ?? (sameMain ? fallback.mainCharacterColorIndex : undefined),
  }
}

export function withStreamArtwork(profile, players) {
  const stream = players?.find(row => String(row.id) === String(profile.id))
  if (!stream) return profile
  return {
    ...profile,
    ...mainCharacterArtwork(profile, stream),
    profileImageUrl: stream.profileImageUrl || profile.profileImageUrl,
    playerClass: { ...stream.playerClass, ...profile.playerClass,
      svgUrl: stream.playerClass?.svgUrl || profile.playerClass?.svgUrl },
    regions: profile.regions?.length ? profile.regions.map(region => {
      const artwork = stream.regions?.find(row => row.name === region.name)
      return artwork ? { ...region, imageUrl: artwork.imageUrl || region.imageUrl,
        bannerUrl: artwork.bannerUrl || region.bannerUrl } : region
    }) : stream.regions,
  }
}

export function RegionMark({ region, className = 'lucky-region-icon' }) {
  return <LuckyImage className={className} url={region?.imageUrl} fallbackUrl={region?.bannerUrl} />
}

export function RegionLabel({ region }) {
  return region?.name && <span className="lucky-region-label"><RegionMark region={region} />{region.name}</span>
}

export function PlayerLabels({ player }) {
  const region = primaryRegion(player)
  if (!player?.playerClass?.name && !region?.name) return null
  return <span className="lucky-player-labels">
    <ClassBadge playerClass={player.playerClass} />
    <RegionLabel region={region} />
  </span>
}

const SOCIALS = [
  ['twitter', 'X'], ['twitch', 'Twitch'], ['youtube', 'YouTube'], ['discord', 'Discord'],
]

function SocialHandles({ socials }) {
  const entries = SOCIALS.filter(([key]) => typeof socials?.[key] === 'string' && socials[key].trim())
  if (!entries.length) return null
  return <div className="lucky-inline" aria-label="Player socials">
    {entries.map(([key, label]) => <span key={key} className="lucky-muted">{label} · {socials[key].trim()}</span>)}
  </div>
}

const characterKey = name => name?.toLowerCase().replaceAll('&', 'and').replace(/[^a-z]/g, '')
const stockIds = new Map([
  ...Object.entries(CHARACTERS).map(([id, name]) => [characterKey(name), id]),
  ['sheikzelda', '19'],
])

export function PlayerAvatar({ player, name = player.gamerTag, url = player.profileImageUrl, size = 'card' }) {
  const [failedStock, setFailedStock] = useState(null)
  const words = (name || '').trim().split(/\s+/)
  const initials = words.length > 1 ? `${Array.from(words[0])[0]}${Array.from(words[1])[0]}` : Array.from(words[0]).slice(0, 2).join('')
  const monogram = <span className="lucky-avatar--initials">{initials.toUpperCase() || '?'}</span>
  const id = stockIds.get(characterKey(player.mainCharacter))
  const color = player.mainCharacterColorIndex
  const costume = Number.isInteger(color) && color >= 0 && color <= 5 ? color : 0
  const localStock = id == null ? null : `${BACKEND_URL}/api/nucleome/stock/${id}/${costume}`
  const neutralStock = `/stockicons/${id}.png`
  const fallback = !localStock ? monogram : failedStock === localStock
    // First-run setup may not have created the local stock icons yet.
    ? <LuckyImage className="lucky-avatar-stock" url={costume ? `/stockicons-colors/${id}/${costume}/stock.png` : neutralStock}
      fallbackUrl={neutralStock} />
    : <img className="lucky-avatar-stock" src={localStock} alt="" loading="lazy" onError={() => setFailedStock(localStock)} />
  return <LuckyImage className={`lucky-avatar lucky-avatar--${size}`} url={url} lazy fallback={fallback} />
}

export function PlayerCard({ player, onFindEvent, showDetails = true }) {
  const stats = player.advancedStats
  const region = primaryRegion(player)
  const eloTitle = player.eloTierName || player.eloTitle ||
    (Number.isFinite(player.elo) ? ELO_TITLES.find(([min]) => player.elo >= min)[1] : null)
  const character = (name, usage) => name && (Number.isFinite(usage) ? `${name} ${number(usage)}%` : name)
  const mains = [character(player.mainCharacter, player.mainCharacterPercentage),
    character(player.secondaryCharacter, player.secondaryCharacterPercentage)].filter(Boolean)
  return (
    <div className="lucky-stack">
      <section className="lucky-panel lucky-player-card" aria-label={`${player.gamerTag} player card`}>
        <div className="lucky-account-line">
          <div className="lucky-player-name">
            <PlayerAvatar player={player} />
            <div>
              <h2 className="lucky-gamer-tag" data-tier={classKey(player.playerClass)}>{player.gamerTag}</h2>
              <div className="lucky-player-labels">
                {!!mains.length && <span>{mains.join(' / ')}</span>}
                <RegionLabel region={region} />
                {player.country && <span>{player.country}</span>}
              </div>
            </div>
          </div>
          <div className="lucky-inline lucky-panel-tools">
            {onFindEvent && <button className="btn-secondary" type="button" onClick={onFindEvent}>Find an event</button>}
            <LuckyLink className="lucky-link" url={player.url || profilePath(player.id)}>View Lucky Stats profile</LuckyLink>
          </div>
        </div>
        <dl className="lucky-rating-grid">
          <div className="lucky-rating">
            <dt className="lucky-label">Elo rating</dt>
            <dd className="lucky-elo"><strong>{number(player.elo)}</strong>
              {eloTitle && <span className="lucky-title-chip" data-title={eloTitle.toLowerCase()}>{eloTitle}</span>}
            </dd>
            <dd className="lucky-muted">{[player.eloRank != null && `World rank ${rank(player.eloRank)}`,
              player.eloRd != null && `RD ${number(player.eloRd)}`].filter(Boolean).join(' · ')}</dd>
          </div>
          <div className="lucky-rating lucky-rating--class">
            <dt className="lucky-label">Player Class</dt>
            <dd><ClassBadge playerClass={player.playerClass} luckyRank={player.luckyRank} featured /></dd>
          </div>
        </dl>
        <div className="lucky-advanced">
          <div className="lucky-account-line">
            <h3>Advanced stats</h3>
            {stats && <p className="lucky-muted">100 is average{stats.games != null && ` · ${number(stats.games)} analyzed games`}</p>}
          </div>
          {stats ? <dl className="lucky-metrics lucky-metrics--advanced">
            {ADVANCED_METRICS.map(([key, label, description]) => <Metric key={key} label={label}
              value={number(stats[`${key}Plus`])} description={description}
              note={topPercent(stats[`${key}TopPercent`]) || description} />)}
          </dl> : <p className="lucky-muted">No public advanced stats.</p>}
        </div>
        <dl className="lucky-metrics lucky-metrics--headline lucky-profile-totals">
          {player.onlineRating != null && <Metric label="Online rating"
            value={number(player.onlineRating?.rating ?? player.onlineRating?.elo ?? player.onlineRating)} />}
          <Metric label="Lucky Rank" value={rank(player.luckyRank?.rank)}
            note={player.luckyRank?.points != null ? `${number(player.luckyRank.points)} points` : null} />
          <Metric label="Region rank" value={rank(player.regionRank)} />
          <Metric label="Events" value={number(player.tournamentCount)} />
          <Metric label="Sets" value={number(player.totalSets)} />
          {Number.isFinite(player.wins) && Number.isFinite(player.losses) && <Metric label="Set record" value={record(player)} />}
        </dl>
        {(player.aliases?.length > 0 || player.bio || player.socials) && <div className="lucky-profile-info">
          {!!player.aliases?.length && <p className="lucky-muted">Also known as {player.aliases.join(', ')}</p>}
          {player.bio && <p className="lucky-bio">{player.bio}</p>}
          <SocialHandles socials={player.socials} />
        </div>}
      </section>
      {showDetails && <PlayerCardDetails player={player} />}
    </div>
  )
}

export function PlayerCardDetails({ player }) {
  const characterRatings = player.characterRatings || []
  return (
    <div className="lucky-player-details">
      <section className="lucky-panel">
        <h3>Character ratings</h3>
        {characterRatings.length ? <div className="lucky-table-scroll">
          <table className="lucky-table" aria-label="Character ratings">
            <thead><tr><th scope="col">Character</th><th scope="col">Elo</th><th scope="col">RD</th><th scope="col">Rated sets</th><th scope="col">Wins</th></tr></thead>
            <tbody>{characterRatings.map(row => (
              <tr key={row.characterId}>
                <th scope="row">{row.character}</th><td>{number(row.elo)}</td><td>{number(row.rd)}</td>
                <td>{number(row.ratedSets)}</td><td>{number(row.wins)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div> : <p className="lucky-muted">No public character ratings.</p>}
      </section>
      <section className="lucky-panel lucky-profile-links">
        <h3>Full player profile</h3>
        <ul>
          {PROFILE_SECTIONS.map(section => <li key={section}><span>{section}</span>
            <ProfileLink id={player.id} section={section} />
          </li>)}
        </ul>
      </section>
    </div>
  )
}

const GLICKO_SCALE = 400 / Math.log(10)
const impact = deviation => 1 / Math.sqrt(1 + 3 * (deviation / (GLICKO_SCALE * Math.PI)) ** 2)
const expectedScore = (player, opponent) => 1 / (1 + Math.exp(impact(opponent.eloRd ?? 0) * (opponent.elo - player.elo) / GLICKO_SCALE))

function winProbability(matchup, own, other) {
  const valid = value => Number.isFinite(value) && value >= 0 && value <= 100
  const left = [matchup.player1WinProbability, matchup.player1WinProb, matchup.winProbability?.player1].find(valid)
  const right = [matchup.player2WinProbability, matchup.player2WinProb, matchup.winProbability?.player2].find(valid)
  if (left !== undefined && right !== undefined) {
    if (left <= 1 && right <= 1 && Math.abs(left + right - 1) <= 0.01) return { value: left }
    if (Math.abs(left + right - 100) <= 1) return { value: left / 100 }
  } else if (left !== undefined || right !== undefined) {
    const probability = left ?? right
    const value = probability > 1 ? probability / 100 : probability
    return { value: left === undefined ? 1 - value : value }
  }
  if (![own?.elo, other?.elo].every(Number.isFinite) ||
      (other.eloRd != null && (!Number.isFinite(other.eloRd) || other.eloRd < 0))) return null
  const value = expectedScore(own, other)
  return Number.isFinite(value) ? { value, estimated: true } : null
}

function projectedChange(matchup, playerNumber, player, opponent, outcome) {
  const key = `player${playerNumber}`
  const suffix = outcome === 'win' ? 'Win' : 'Loss'
  const provided = matchup.projectedRatingDeltas?.[key]?.[outcome] ?? matchup[`${key}ProjectedRatingDelta`]?.[outcome] ??
    matchup[`${key}RatingDeltaIf${suffix}`] ?? matchup[`${key}EloDeltaIf${suffix}`]
  if (Number.isFinite(provided)) return { value: provided }
  if (![player?.elo, player?.eloRd, opponent?.elo, opponent?.eloRd].every(Number.isFinite) ||
      player.eloRd <= 0 || opponent.eloRd < 0) return null
  // Single-set Glicko-2 estimate with the site's default volatility held constant.
  const probability = expectedScore(player, opponent)
  const g = impact(opponent.eloRd)
  const variance = (player.eloRd / GLICKO_SCALE) ** 2 + 0.06 ** 2
  const updatedVariance = 1 / (1 / variance + g ** 2 * probability * (1 - probability))
  const value = GLICKO_SCALE * updatedVariance * g * ((outcome === 'win' ? 1 : 0) - probability)
  return Number.isFinite(value) ? { value, estimated: true } : null
}

export function MatchupCard({ matchup, own, opponent, player, includeOnline, setIncludeOnline, children }) {
  const odds = matchup && winProbability(matchup, own, player)
  const projections = matchup && [[own, player], [player, own]].map(([left, right], index) => ({
    name: index === 0 ? own.gamerTag : opponent.gamerTag,
    win: projectedChange(matchup, index + 1, left, right, 'win'),
    loss: projectedChange(matchup, index + 1, left, right, 'loss'),
  }))
  return (
    <section className="lucky-panel lucky-matchup" aria-label="Head-to-head">
      <h3>Head-to-head</h3>
      <div className="lucky-account-line">
        <label className="lucky-inline"><input type="checkbox" checked={includeOnline}
          onChange={event => setIncludeOnline(event.target.checked)} /> Include online sets</label>
        <div className="lucky-inline lucky-muted">
          <span>Head-to-head history</span><ProfileLink id={opponent.id} section="Head-to-head history" />
        </div>
      </div>
      <div className="lucky-matchup-line">
        {[[own, matchup?.player1Wins], [opponent, matchup?.player2Wins]].map(([profile, wins]) => (
          <div className="lucky-matchup-player" key={profile.id}>
            <div className="lucky-name-with-avatar">
              <PlayerAvatar player={profile} size="compare" />
              <div>
                <strong className="lucky-gamer-tag" data-tier={classKey(profile.playerClass)}>{profile.gamerTag}</strong>
                <PlayerLabels player={profile} />
              </div>
            </div>
            {matchup && <strong>{number(wins)} wins</strong>}
          </div>
        ))}
      </div>
      {children || (matchup === undefined ? <p className="lucky-muted" role="status">Loading head-to-head…</p>
        : !matchup ? <p className="lucky-muted">No head-to-head data is available for these players.</p> : <>
        <div className="lucky-odds">
          <div className="lucky-odds-label">
            <span>{odds ? percentFormat.format(odds.value) : '—'}</span>
            <span>{odds?.estimated ? 'Win probability · rating estimate' : 'Win probability'}</span>
            <span>{odds ? percentFormat.format(1 - odds.value) : '—'}</span>
          </div>
          {odds && <div className="lucky-odds-track" aria-hidden="true"><div style={{ width: `${odds.value * 100}%` }} /></div>}
        </div>
        {projections.some(row => row.win || row.loss) && <div className="lucky-table-scroll">
          <table className="lucky-table" aria-label="Projected Elo change">
            <caption>Projected Elo change{projections.some(row => row.win?.estimated || row.loss?.estimated) && ' · * Rating estimate'}</caption>
            <thead><tr><th scope="col">Player</th><th scope="col">If they win</th><th scope="col">If they lose</th></tr></thead>
            <tbody>{projections.map((row, index) => <tr key={index}>
              <th scope="row">{row.name}</th>
              <td>{signed(row.win?.value)}{row.win?.estimated && '*'}</td>
              <td>{signed(row.loss?.value)}{row.loss?.estimated && '*'}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </>)}
    </section>
  )
}

export function RegionCard({ region, pictures, own, seasonId, onSeason, onShowMore, actions, children }) {
  const rankings = region.rankings
  const rows = rankings?.rows || []
  const season = rankings?.season?.name
  const standingsType = { provisional: 'Provisional standings', published: 'Published PR' }[rankings?.source]
  const ownRegion = primaryRegion(own)
  const artwork = ownRegion && ownRegion.name === region.name
    ? { imageUrl: region.imageUrl || ownRegion.imageUrl, bannerUrl: region.bannerUrl || ownRegion.bannerUrl }
    : region
  return (
    <section className="lucky-panel lucky-region" aria-label="Regional power rankings">
      <div className="lucky-account-line">
        <div className="lucky-heading-with-icon">
          <RegionMark region={artwork} className="lucky-region-emblem" />
          <div>
            <h2>{region.name}</h2>
            <p className="lucky-muted">{[season, standingsType].filter(Boolean).join(' · ')}</p>
          </div>
        </div>
        <div className="lucky-inline lucky-panel-tools">
          <LuckyLink className="lucky-link" url={region.url}>View Lucky Stats region</LuckyLink>
        </div>
      </div>
      <div className="lucky-account-line">
        <p className="lucky-muted">{[region.memberCount != null && `${number(region.memberCount)} members`,
          region.tournamentCount != null && `${number(region.tournamentCount)} tournaments`].filter(Boolean).join(' · ')}</p>
        <div className="lucky-inline">
          {!!region.seasons?.length && <label className="lucky-inline">PR season
            <select value={seasonId || ''} onChange={event => onSeason(event.target.value)}>
              <option value="">Featured season</option>
              {region.seasons.map(item => <option key={item.id} value={item.id}>
                {item.name}{item.hasPublishedPr ? ' · Published' : ''}
              </option>)}
            </select>
          </label>}
          {actions}
        </div>
      </div>
      {children}
      {rankings?.total > rows.length && rows.length > 0 && <div className="lucky-inline">
        <p className="lucky-muted" aria-live="polite">Showing {number(rows.length)} of {number(rankings.total)} players</p>
        {rows.length >= 50 ? <p className="lucky-muted">Lucky Stats' API returns the top 50</p>
          : onShowMore && <button type="button" className="btn-secondary" onClick={onShowMore}>Show 50</button>}
      </div>}
      {rows.length ? <div className="lucky-table-scroll">
        <table className="lucky-table" aria-label="PR standings">
          <thead><tr><th scope="col">Rank</th><th scope="col">Player</th><th scope="col">Main</th>
            <th scope="col">Rating</th><th scope="col">Set record</th><th scope="col">Events</th></tr></thead>
          <tbody>{rows.map(row => {
            const isMe = own?.id != null && String(row.playerId) === String(own.id)
            return <tr key={row.playerId} className={isMe ? 'lucky-own-row' : undefined}>
              <td>{rank(row.rank)}</td><th scope="row">
                <div className="lucky-name-with-avatar">
                  <PlayerAvatar player={row} url={pictures?.[row.playerId] ?? row.profileImageUrl} size="row" />
                  <div>
                    <LuckyLink className="lucky-link" url={row.playerUrl} fallback={row.gamerTag}>{row.gamerTag}</LuckyLink>
                    {isMe && <small> (you)</small>}
                    <PlayerLabels player={row} />
                  </div>
                </div>
              </th>
              <td>{row.mainCharacter || '—'}</td><td>{number(row.rating)}</td>
              <td>{record(row)}</td>
              <td>{number(row.attendance)}</td>
            </tr>
          })}</tbody>
        </table>
      </div> : <p className="lucky-muted">This region has no public standings for the selected season.</p>}
    </section>
  )
}
