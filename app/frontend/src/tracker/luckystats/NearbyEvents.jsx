import { useEffect, useId, useMemo, useState } from 'react'
import { fetchStartggTournaments, getCachedStartggTournaments } from '../tournaments/startgg'
import { LuckyImage } from './LuckyStatsBrand'
import {
  NEARBY_COUNTRIES, NEARBY_LIMIT, NEARBY_REGIONS, nearbyRequests, nearbyTournaments,
  nextNearbyPage, readNearbySettings, saveNearbySettings,
} from './nearbyEventData'

const WHEN = [['upcoming', 'Upcoming'], ['recent', 'Recent']]
const ONLINE = [['in-person', 'In person'], ['online', 'Online'], ['any', 'Any']]
const DATE = new Intl.DateTimeFormat(undefined, {
  weekday: 'short', month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
})
const COUNT = new Intl.NumberFormat()

function PlacePicker({ saved, onSave, onCancel }) {
  const [draft, setDraft] = useState(saved)
  const countryId = useId()
  const regionId = useId()
  const { country, addrState, nearby } = draft
  const regions = NEARBY_REGIONS[country]
  const regionName = country === 'CA' ? 'Province or territory' : 'State'
  return <form className="lucky-stack" onSubmit={event => {
    event.preventDefault()
    onSave({ ...draft, confirmed: true })
  }}>
    <div className="lucky-near-fields">
      <div>
        <label htmlFor={countryId}>Country</label>
        <select id={countryId} value={country} onChange={event => setDraft({ ...draft, country: event.target.value, addrState: '', nearby: [] })}>
          {NEARBY_COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </div>
      {regions && <div>
        <label htmlFor={regionId}>{regionName}</label>
        <select id={regionId} value={addrState} required onChange={event => {
          const state = event.target.value
          setDraft({ ...draft, addrState: state, nearby: nearby.filter(code => code !== state) })
        }}>
          <option value="" disabled>{country === 'CA' ? 'Choose a province or territory' : 'Choose a state'}</option>
          {Object.entries(regions).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </div>}
    </div>
    {regions && addrState && <details>
      <summary>{country === 'CA' ? 'Also nearby provinces or territories' : 'Also nearby states'}
        {nearby.length > 0 && ` (${nearby.length})`}
      </summary>
      <p className="lucky-muted">Choose up to {NEARBY_LIMIT} more.</p>
      <div className="lucky-near-regions">
        {Object.entries(regions).filter(([code]) => code !== addrState).map(([code, name]) => <label key={code}>
          <input type="checkbox" checked={nearby.includes(code)} disabled={nearby.length >= NEARBY_LIMIT && !nearby.includes(code)}
            onChange={event => setDraft({ ...draft, nearby: event.target.checked ? [...nearby, code] : nearby.filter(item => item !== code) })} />
          {name}
        </label>)}
      </div>
    </details>}
    <div className="lucky-inline">
      <button type="submit" className="btn-primary" disabled={Boolean(regions) && !addrState}>Save location</button>
      {saved.confirmed && <button type="button" className="btn-secondary" onClick={onCancel}>Cancel</button>}
    </div>
  </form>
}

function Filters({ label, options, value, onChange }) {
  return <div className="lucky-view-nav lucky-near-filter" role="group" aria-label={label}>
    {options.map(([id, name]) => <button key={id} type="button" aria-pressed={value === id}
      onClick={() => onChange(id)}>{name}</button>)}
  </div>
}

function cachedPages(request) {
  const pages = []
  for (let page = nextNearbyPage(pages); page; page = nextNearbyPage(pages)) {
    const cached = getCachedStartggTournaments(request, page)
    if (!cached) break
    pages.push(cached)
  }
  return pages
}

function TournamentRow({ tournament, onOpen }) {
  const start = tournament.start_at ? new Date(tournament.start_at * 1000) : null
  const location = [tournament.city, tournament.addr_state, tournament.country_code !== 'US' && tournament.country_code]
    .filter(Boolean).join(', ')
  return <li className="lucky-near-tournament">
    <div className="lucky-near-overview">
      <LuckyImage url={tournament.images?.[0]?.url} className="lucky-near-logo" lazy
        fallback={<span className="lucky-near-monogram">{tournament.name.trim().slice(0, 2).toUpperCase()}</span>} />
      <div>
        {start && <time className="lucky-near-date" dateTime={start.toISOString()}>{DATE.format(start)}</time>}
        <h3>{tournament.name}</h3>
        <p className="lucky-muted">{[location, tournament.num_attendees != null &&
          `${COUNT.format(tournament.num_attendees)} attendees`].filter(Boolean).join(' · ')}</p>
      </div>
    </div>
    <div className="lucky-near-brackets">
      {tournament.events.map(event => <button key={event.id || event.slug} type="button" className="btn-secondary"
        aria-label={`Open ${event.name} at ${tournament.name}`} onClick={() => onOpen(event)}>
        <span>{event.name}</span>
        {event.entrants != null && <span className="lucky-muted">{COUNT.format(event.entrants)} entrants</span>}
        <span aria-hidden="true">›</span>
      </button>)}
    </div>
  </li>
}

function NearbyResults({ requests, onOpen }) {
  const [pages, setPages] = useState(() => requests.map(cachedPages))
  const [jobs, setJobs] = useState(() => pages.flatMap((loaded, index) => loaded.length ? [] : [index]))
  const [failed, setFailed] = useState([])
  useEffect(() => {
    if (!jobs.length) return undefined
    let ignore = false
    async function load() {
      const next = [...pages]
      const errors = []
      for (const index of jobs) {
        if (ignore) return
        try {
          const data = await fetchStartggTournaments(requests[index], nextNearbyPage(pages[index]))
          next[index] = [...pages[index], data]
        } catch {
          errors.push(index)
        }
      }
      if (!ignore) {
        setPages(next)
        setFailed(errors)
        setJobs([])
      }
    }
    load()
    return () => { ignore = true }
  }, [jobs, pages, requests])

  const tournaments = nearbyTournaments(pages, requests[0].when)
  const more = pages.flatMap((loaded, index) => nextNearbyPage(loaded) ? [index] : [])
  return <>
    {tournaments.length > 0 && <ul className="lucky-near-results" aria-label="Nearby tournaments">
      {tournaments.map(tournament => <TournamentRow key={tournament.id ?? tournament.slug} tournament={tournament} onOpen={onOpen} />)}
    </ul>}
    {jobs.length > 0 ? <p className="lucky-muted" role="status">Looking for Melee tournaments…</p>
      : failed.length > 0 ? <div className="lucky-problem" role="alert">
        Some tournaments could not be loaded from start.gg.
        <button className="btn-secondary" type="button" onClick={() => setJobs(failed)}>Try again</button>
      </div> : <>
        {!tournaments.length && <p className="lucky-muted" role="status">No Melee tournaments found for this location and filters.</p>}
        {more.length > 0 && <button type="button" className="btn-secondary lucky-near-more" onClick={() => setJobs(more)}>Load more</button>}
      </>}
  </>
}

export default function NearbyEvents({ onOpen }) {
  const [saved, setSaved] = useState(readNearbySettings)
  const [editing, setEditing] = useState(!saved.confirmed)
  const { country, addrState, nearby, confirmed, when, online } = saved
  const regions = NEARBY_REGIONS[country]
  const location = [regions?.[addrState], NEARBY_COUNTRIES.find(([code]) => code === country)?.[1]].filter(Boolean).join(', ')
  const requests = useMemo(() => nearbyRequests(saved), [saved])
  const update = values => setSaved(saveNearbySettings({ ...saved, ...values }))
  return <section className="lucky-panel lucky-search-panel lucky-near" aria-label="Near me">
    <div className="lucky-account-line">
      <div>
        <h2>{when === 'upcoming' ? 'Upcoming near me' : 'Recent near me'}</h2>
        {confirmed ? <p className="lucky-muted">{location}
          {nearby.length > 0 && ` · Also looking in ${nearby.map(code => regions[code]).join(', ')}`}</p>
          : <p className="lucky-muted">Choose where to look for Melee tournaments.</p>}
      </div>
      {confirmed && !editing && <button type="button" className="btn-secondary" onClick={() => setEditing(true)}>Change location</button>}
    </div>
    {editing && <PlacePicker saved={saved} onCancel={() => setEditing(false)} onSave={draft => {
      update(draft)
      setEditing(false)
    }} />}
    {confirmed && <div className="lucky-inline">
      <Filters label="Tournament dates" options={WHEN} value={when} onChange={value => update({ when: value })} />
      <Filters label="Tournament format" options={ONLINE} value={online} onChange={value => update({ online: value })} />
    </div>}
    {requests.length > 0 && <NearbyResults key={JSON.stringify(requests)} requests={requests} onOpen={onOpen} />}
  </section>
}
