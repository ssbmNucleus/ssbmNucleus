import { charName } from '../../shared/data/meleeNames.js'

export function isOffline(players) {
  return players.length > 0 && players.every((p) => !p.code?.trim())
}

export function portName(player) {
  return `P${player.port} ${charName(player.character)}${player.type === 1 ? ' (CPU)' : ''}`
}

export function comboName(row) {
  const players = row.game.players
  if (!isOffline(players)) return `${charName(row.character)} vs ${charName(row.opp_character)}`
  const side = (port) => portName(players.find((p) => p.port === port))
  return `Offline · ${side(row.port)} vs ${side(row.opp_port)}`
}

// The Lite popup's title: you first in a 1v1 ("Fox vs Marth"), the teams in
// doubles ("Fox & Falco vs Marth & Sheik", yours first), everyone in a
// free-for-all.
export function replayName(g) {
  const ps = g.players || []
  if (!ps.length) return `Replay ${g.id}`
  const offline = isOffline(ps)
  const name = (p) => offline ? portName(p) : charName(p.character)
  const prefix = offline ? 'Offline · ' : ''
  const mine = (p) => p.port === g.user_port
  if (g.is_teams && ps.every((p) => p.team != null)) {
    const teams = new Map()
    for (const p of ps) teams.set(p.team, [...(teams.get(p.team) || []), p])
    return prefix + [...teams.values()]
      .sort((a, b) => b.some(mine) - a.some(mine))
      .map((t) => t.map(name).join(' & ')).join(' vs ')
  }
  return prefix + [...ps].sort((a, b) => mine(b) - mine(a)).map(name).join(' vs ')
}
