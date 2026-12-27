import { isOffline } from '../replays/replayLabel.js'

// Which games Stats counts: the ones under your connect codes, the offline ones
// (a Wii, local play) you marked yourself in, or both. Remembered on this
// device once picked. Shared by the desktop page and the phone's Stats tab.
export const STATS_SOURCES = [['online', 'Online'], ['offline', 'Offline'], ['all', 'All']]
const KEY = 'tracker.statsSource'

/** What the player last picked, or null when they never did. */
export function pickedSource() {
  try {
    const value = localStorage.getItem(KEY)
    return STATS_SOURCES.some(([id]) => id === value) ? value : null
  } catch { return null }
}

export function pickSource(value) {
  try { localStorage.setItem(KEY, value) } catch { /* this session only */ }
}

/** Where Stats opens when nothing was picked: Online as always, unless that is
 * empty and there are marked offline games to show. */
export const openingSource = (onlineGames, markedGames) => (
  !onlineGames && markedGames ? 'offline' : 'online')

/** Whether a synced game counts under `source`, by the user's port in it. */
export function countsUnder(source, game) {
  const mine = (game.players || []).find((p) => p.port === game.user_port)
  if (!mine) return false
  const offline = isOffline(game.players)
  if (source === 'offline') return offline
  return source === 'all' ? offline || Boolean(mine.code) : Boolean(mine.code)
}

/** "12 offline games have nobody marked", or '' when none do. */
export const unmarkedNote = (n) => (n ? `${n.toLocaleString()} offline ${
  n === 1 ? 'game has' : 'games have'} nobody marked as you, so ${n === 1 ? 'it is' : 'they are'} not counted.` : '')
