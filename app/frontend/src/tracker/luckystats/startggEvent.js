function eventId(value) {
  const id = String(value ?? '')
  return /^[1-9]\d*$/.test(id) ? id : null
}

function eventSlug(value) {
  if (typeof value !== 'string') return null
  const path = value.replace(/^https:\/\/(?:www\.)?start\.gg\//i, '').replace(/^\//, '')
  return path.match(/^tournament\/[\w.-]+\/event\/[\w.-]+(?=\/|[?#]|$)/i)?.[0].toLowerCase() ?? null
}

export function luckyStartggEvent(event) {
  if (!event) return null
  const id = eventId(event.externalIds?.startggEventId ?? event.startggEventId)
  const slugPart = value => typeof value === 'string' && /^[\w.-]+$/.test(value)
  const tournament = event.tournament
  const providerSlug = tournament?.source?.toUpperCase() === 'STARTGG' && slugPart(tournament.slug) && slugPart(event.slug)
    ? `tournament/${tournament.slug}/event/${event.slug}` : null
  const slug = [event.externalIds?.startggEventSlug, event.startggEventSlug, event.url, event.slug, providerSlug]
    .map(eventSlug).find(Boolean)
  return id || slug ? { id, slug } : null
}

export function matchesStartggEvent(a, b) {
  if (!a || !b) return false
  const aId = eventId(a.id)
  const bId = eventId(b.id)
  if (aId && bId) return aId === bId
  const slug = eventSlug(a.slug)
  return Boolean(slug && slug === eventSlug(b.slug))
}

export function startggEventFromInput(value) {
  const id = eventId(value)
  const slug = eventSlug(value)
  return id || slug ? { id, slug } : null
}
