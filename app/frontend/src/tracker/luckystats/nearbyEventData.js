import { startggEventFromInput } from './startggEvent.js'

const SETTINGS_KEY = 'nucleus.luckystats.nearby'
export const NEARBY_LIMIT = 4
const PAGE_LIMIT = 10

function regions(list) {
  return Object.fromEntries(list.split('|').map(entry => [entry.slice(0, 2), entry.slice(3)]))
}

export const NEARBY_REGIONS = {
  US: regions('AL Alabama|AK Alaska|AZ Arizona|AR Arkansas|CA California|CO Colorado|CT Connecticut|DE Delaware|DC District of Columbia|FL Florida|GA Georgia|HI Hawaii|ID Idaho|IL Illinois|IN Indiana|IA Iowa|KS Kansas|KY Kentucky|LA Louisiana|ME Maine|MD Maryland|MA Massachusetts|MI Michigan|MN Minnesota|MS Mississippi|MO Missouri|MT Montana|NE Nebraska|NV Nevada|NH New Hampshire|NJ New Jersey|NM New Mexico|NY New York|NC North Carolina|ND North Dakota|OH Ohio|OK Oklahoma|OR Oregon|PA Pennsylvania|RI Rhode Island|SC South Carolina|SD South Dakota|TN Tennessee|TX Texas|UT Utah|VT Vermont|VA Virginia|WA Washington|WV West Virginia|WI Wisconsin|WY Wyoming'),
  CA: regions('AB Alberta|BC British Columbia|MB Manitoba|NB New Brunswick|NL Newfoundland and Labrador|NT Northwest Territories|NS Nova Scotia|NU Nunavut|ON Ontario|PE Prince Edward Island|QC Quebec|SK Saskatchewan|YT Yukon'),
}

const countryCodes = (
  'AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ ' +
  'CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR ' +
  'GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP ' +
  'KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ ' +
  'NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW ' +
  'SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ ' +
  'UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'
).split(' ')
const countryNames = new Intl.DisplayNames('en-US', { type: 'region' })
export const NEARBY_COUNTRIES = countryCodes.map(code => [code, countryNames.of(code)])
  .sort((a, b) => a[1].localeCompare(b[1]))

function normalizeSettings(value) {
  const country = countryCodes.includes(value?.country) ? value.country : 'US'
  const regions = NEARBY_REGIONS[country] || {}
  const addrState = Object.hasOwn(regions, value?.addrState) ? value.addrState : ''
  const nearby = addrState && Array.isArray(value?.nearby)
    ? [...new Set(value.nearby)].filter(code => Object.hasOwn(regions, code) && code !== addrState)
      .sort().slice(0, NEARBY_LIMIT)
    : []
  return {
    country, addrState, nearby,
    confirmed: value?.confirmed === true && (!NEARBY_REGIONS[country] || Boolean(addrState)),
    when: value?.when === 'recent' ? 'recent' : 'upcoming',
    online: ['online', 'any'].includes(value?.online) ? value.online : 'in-person',
  }
}

export function readNearbySettings() {
  try { return normalizeSettings(JSON.parse(localStorage.getItem(SETTINGS_KEY))) }
  catch { return normalizeSettings(null) }
}

export function saveNearbySettings(settings) {
  const value = normalizeSettings(settings)
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(value)) } catch { /* storage unavailable */ }
  return value
}

export function nearbyRequests({ confirmed, country, addrState, nearby, when, online }) {
  if (!confirmed) return []
  const query = { op: 'tournaments', when, online, perPage: 25, countryCode: country }
  return addrState ? [addrState, ...nearby].map(state => ({ ...query, addrState: state })) : [query]
}

export function nextNearbyPage(pages) {
  if (!pages.length) return 1
  return pages.length < Math.min(PAGE_LIMIT, pages.at(-1).total_pages) ? pages.length + 1 : null
}

const MELEE = /\b(?:melee|ssbm)\b/i

function meleeEvent(event, tournament) {
  const game = event.videogame?.id ?? event.videogame_id ?? event.game_id ?? event.game?.id ??
    (typeof event.game === 'object' ? null : event.game)
  const gameName = event.videogame?.name ?? event.videogame_name ?? event.game_name ?? event.game?.name
  if (game != null) return String(game) === '1' || MELEE.test(String(game))
  if (gameName) return MELEE.test(gameName)
  return MELEE.test(event.name) || MELEE.test(event.slug) ||
    (MELEE.test(tournament.name) && /^(singles|doubles|1v1|2v2)$/i.test(event.name?.trim()))
}

export function nearbyTournaments(pagesByLocation, when) {
  const tournaments = new Map()
  for (const page of pagesByLocation.flat()) {
    for (const tournament of page.tournaments) {
      const events = (tournament.events || []).flatMap(event => {
        if (!meleeEvent(event, tournament)) return []
        const slug = typeof event.slug === 'string' && /^[\w.-]+$/.test(event.slug)
          ? `${tournament.slug}/event/${event.slug}` : event.slug
        const reference = startggEventFromInput(slug) || startggEventFromInput(event.id)
        if (!reference) return []
        const id = startggEventFromInput(event.id)?.id || reference.id
        return [{ ...reference, id, name: event.name, entrants: event.num_entrants,
          tournament: tournament.name, upcoming: when === 'upcoming' }]
      })
      if (events.length) tournaments.set(tournament.id ?? tournament.slug, { ...tournament, events })
    }
  }
  const date = row => row.start_at || (when === 'upcoming' ? Infinity : 0)
  return [...tournaments.values()].sort((a, b) =>
    (when === 'upcoming' ? date(a) - date(b) : date(b) - date(a)) || a.name.localeCompare(b.name))
}
