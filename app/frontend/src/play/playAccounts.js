/**
 * playAccounts.js - what the Slippi account dropdown shows, from GET /api/play/accounts (pure, no React).
 *
 *   accountMenu(data, { running, working })
 *     -> { state, current, others, canSwitch, reason }
 *
 * data     the answer of /api/play/accounts: { active, accounts, chosen, busy, busyReason }, or null
 *          before the first one
 * running  a game is running now, as the page itself knows (the play_launch job); the answer's own
 *          `busy` is from when it was asked
 * working  a switch, a removal or a check is under way
 *
 * state    'loading' (no answer yet), 'none' (no account anywhere: the line says how to get one),
 *          'pick' (accounts are remembered but the games have none: the user picks), 'ready'
 * current  the account games sign in with: { id, name, code } or null
 * others   every other remembered account, by name: [{ id, name, code }]. Each can be switched to
 *          and forgotten; the current one can be neither
 * canSwitch / reason   switching is off while a game runs, and `reason` is the one line saying so
 *
 *   accountName(account)                 its display name, else its connect code
 *   checkResult(before, after)           the line under "Check again": what the new look found
 *   forgetQuestion(account)              what the confirmation asks before an account is forgotten
 *
 * Wording here is the page's own; an account is only ever a name and a connect code.
 */

export const ADD_ACCOUNT = 'Add an account...'
export const ADD_HELP = 'Sign in to the other account in the Slippi Launcher and press Play once, then come back here.'
export const NO_ACCOUNT = 'No Slippi account found. Sign in with the Slippi Launcher and press Play once; your games use the same account.'
export const BUSY_REASON = 'Close the game to switch accounts.'

export function accountName(account) {
  return account?.displayName || account?.connectCode || 'Signed in'
}

const row = (account) => ({ id: account.id, name: accountName(account), code: account.connectCode || null })

const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }) || a.id.localeCompare(b.id)

export function accountMenu(data, { running = false, working = false } = {}) {
  if (!data) return { state: 'loading', current: null, others: [], canSwitch: false, reason: null }
  const accounts = Array.isArray(data.accounts) ? data.accounts : []
  const active = data.active || null
  const others = accounts.filter((account) => !active || account.id !== active.id).map(row).sort(byName)
  const busy = running || data.busy === true
  const state = active ? 'ready' : others.length ? 'pick' : 'none'
  return {
    state,
    current: active ? row(active) : null,
    others,
    canSwitch: !busy && !working,
    reason: busy ? (data.busyReason || BUSY_REASON) : null,
  }
}

/** What "Check again" found: the accounts in `after` that `before` did not have. */
export function checkResult(before, after) {
  const known = new Set((before?.accounts || []).map((account) => account.id))
  const found = (after?.accounts || []).filter((account) => !known.has(account.id))
  if (found.length === 0) {
    return 'No new account yet. Press Play once in the Slippi Launcher while signed in to it, then check again.'
  }
  if (found.length === 1) return `Added ${accountName(found[0])}. Choose it above to play as it.`
  return `Added ${found.length} accounts. Choose one above to play as it.`
}

export function forgetQuestion(account) {
  const code = account.code && account.code !== account.name ? ` (${account.code})` : ''
  return `Forget ${account.name}${code}? Nucleus deletes its saved sign-in for this account. `
    + 'Your Slippi Launcher is not changed, and you can add the account again later.'
}
