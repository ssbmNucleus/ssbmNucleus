// "Show CPU and practice games": one switch, off until turned on, remembered on
// this device. Set in Replays (desktop) or the Games filters (phone); the Combos
// tab and Combo Video's pickers follow it.
export const PRACTICE_LABEL = 'Show CPU and practice games'
const KEY = 'tracker.showPracticeGames'

export function practiceShown() {
  try { return localStorage.getItem(KEY) === '1' } catch { return false }
}

export function setPracticeShown(on) {
  try { localStorage.setItem(KEY, on ? '1' : '0') } catch { /* this session only */ }
}

/** The list endpoints' `practice` argument: '1', or '' to leave it out. */
export const practiceParam = () => (practiceShown() ? '1' : '')
