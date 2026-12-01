/**
 * playCards.js - what a shelf card shows, from what Play knows (pure, no React).
 *
 *   cardState({ entry, env, active, last, target })
 *     -> { state, label, reason, canPlay, target, action, progress }
 *
 * entry   one entry of GET /api/play/shelf
 * env     { platform, client, managed, install, retailIso: {set, path, missing}, slippiPath, setup } from the
 *         same answer (managed: the installed Nucleus game client, play/managed.py status; install: the
 *         running play_client_install job as the job store has it, or null; slippiPath: the
 *         Slippi Dolphin folder the frontend keeps, for the Dolphin target; setup: what usePlaySetup is
 *         doing now, { iso: 'looking' | 'checking' | null, slippi: 'checking' | null })
 * active  the running play_launch job record, of any entry (or null)
 * last    the newest ended play_launch job record of this entry (or null)
 * target  the target picked on the card ('mu' or 'dolphin'); defaults to the entry's last
 *
 * States, most pressing first: unsupported, launching, running, install (no client yet: the
 * card's button installs it), installing, install-failed, needs-iso, unavailable, needs-dolphin,
 * no-client, busy (another game runs), crashed, error (the last start went wrong), ready.
 * `reason` is the one plain line under the card, saying what to do when something is missing.
 * `action` is what the primary button does. When a game cannot start because of setup the user can
 * do, the button does that step instead of sitting disabled: 'install' (the game client), 'iso'
 * (find or choose the Melee ISO), 'update' (update the game client), 'slippi' (choose the Slippi Dolphin folder).
 * Else 'play', or nothing (null):
 * the button is disabled and `reason` says why.
 *
 *   cardLine(entry, target)  the line under the name     coverKind(entry)  which picture it shows
 *   bannerFit(area)          how big Vanilla's disc banner is drawn (whole pixels)
 */

import { excludedFilesLine, gameFileLines } from '../shared/ui/reportAttachments.js'

export { fileSize } from '../shared/ui/reportAttachments.js'

export const TARGET_LABELS = { mu: 'Melee Unlocked', dolphin: 'Dolphin' }

// The two built-in games (play/shelf.py BUILTINS). 'retail' is the one named Nucleus Unlocked: the Melee
// Unlocked folder's client with everything it has. 'vanilla' is the same client with --vanilla-only.
export const NUCLEUS_ID = 'retail'
// What a card says where there is no game client (macOS): the backend's play/platforms.py sentence.
export const UNSUPPORTED_PLATFORM = 'Nucleus Unlocked runs on Windows and Linux only for now.'
export const VANILLA_ID = 'vanilla'

// The Nucleus game with Dolphin chosen boots the user's own disc in their Slippi Dolphin, nothing more.
export const NUCLEUS_IN_DOLPHIN = 'Your own disc in Slippi Dolphin.'

/** The one line under a card's name: the entry's description, unless that would not be true for the target. */
export function cardLine(entry, target) {
  if (entry?.builtin && entry.id === NUCLEUS_ID && target === 'dolphin') return NUCLEUS_IN_DOLPHIN
  return entry?.description || null
}

/**
 * Which picture a card shows: 'nucleus' (the built-in Nucleus game: drawn from the app's own logo and
 * wordmark), 'banner' (the built-in Vanilla game: the user's disc banner, pixel art), 'picture' (an
 * added game's cover) or 'plain' (none: the name on a plain panel).
 */
export function coverKind(entry) {
  if (entry?.builtin && entry.id === NUCLEUS_ID) return 'nucleus'
  if (!entry?.hasCover) return 'plain'
  return entry.builtin && entry.id === VANILLA_ID ? 'banner' : 'picture'
}

// How a session ended badly (play/launch.py describe_exit); its message says why in words.
const ENDED_BADLY = new Set(['disc_error', 'refused', 'fatal', 'cpu', 'stopped'])

// What the Nucleus client says it needs (client.cpuSupported false: --print-info, play/launch.py CPU_MESSAGE).
export const CPU_MESSAGE = "This computer's processor cannot run Nucleus Unlocked: it needs a processor with AVX2. Play it in Dolphin instead."

// No disc to start (play/launch.py no_iso_message): where the recorded one was, when its file is gone.
export function needsIsoReason(retailIso) {
  return retailIso?.missing
    ? `Your Melee ISO was not found at ${retailIso.missing}. Choose it again.`
    : 'Nucleus Unlocked needs your Melee ISO: the original NTSC 1.02 disc file. Choose ISO looks for it, then asks you for the file.'
}

// What the button and the line say while the ISO is being looked for or checked (usePlaySetup).
const ISO_BUSY = {
  looking: ['Looking...', 'Looking for your Melee ISO...'],
  checking: ['Checking...', 'Checking your Melee ISO. This takes a few seconds.'],
}

export const NEEDS_DOLPHIN = 'Playing in Dolphin needs your Slippi Dolphin folder. Choose it to play there.'

export function pickTarget(entry, target) {
  const targets = entry?.targets || {}
  // The two built-in cards have no chooser (EntryActions TargetChooser): they start the Nucleus
  // client, whatever was remembered from when they had one.
  const wanted = isBuiltin(entry) ? [] : [target, entry?.lastTarget, entry?.defaultTarget]
  for (const choice of [...wanted, 'mu', 'dolphin']) {
    if (choice && targets[choice]) return choice
  }
  return 'mu'
}

/**
 * The targets a card's chooser offers: [{ id, label, available, reason }]. On the built-in Nucleus
 * card the Melee Unlocked target is labeled Nucleus Unlocked, the game it starts there (the value stays 'mu').
 */
export function targetChoices(entry) {
  const nucleus = entry?.builtin && entry.id === NUCLEUS_ID
  return Object.entries(entry?.targets || {}).map(([id, info]) => ({
    id,
    label: nucleus && id === 'mu' ? 'Nucleus Unlocked' : TARGET_LABELS[id] || id,
    available: !!info?.available,
    reason: info?.reason || null,
  }))
}

// The disc banner's own size (play/adding.py BANNER_WIDTH, BANNER_HEIGHT) and the room kept around
// it, in CSS pixels, inside the card's picture.
export const BANNER_SIZE = { width: 96, height: 32 }
export const BANNER_PAD = 20

/**
 * How big Vanilla's disc banner is drawn in a picture area of `width` x `height` CSS pixels: the
 * largest whole multiple of its 96x32 pixels that leaves `pad` on every side, counted in device
 * pixels (`dpr`) so every banner pixel comes out the same size on any display scaling. Never below
 * 1x. -> { scale, width, height } (width and height in CSS pixels).
 */
export function bannerFit({ width, height, dpr = 1, pad = BANNER_PAD }) {
  const room = (length, unit) => Math.floor(((length - 2 * pad) * dpr) / unit + 1e-6)
  const scale = Math.max(1, Math.min(room(width, BANNER_SIZE.width), room(height, BANNER_SIZE.height)))
  return { scale, width: (BANNER_SIZE.width * scale) / dpr, height: (BANNER_SIZE.height * scale) / dpr }
}

function isActive(job) {
  return !!job && (job.status === 'queued' || job.status === 'running')
}

// The job that installs or updates the game client (play/managed.py KIND).
export const INSTALL_KIND = 'play_client_install'

/** The built-in games run the installed client and offer to install it. */
export function isBuiltin(entry) {
  return !!entry?.builtin && (entry.id === NUCLEUS_ID || entry.id === VANILLA_ID)
}

/** A progress fraction as the whole percent a button shows: 0.42 -> 42 (never 100 before the end). */
export function percent(fraction) {
  const value = Number(fraction)
  if (!Number.isFinite(value) || value <= 0) return 0
  return Math.min(99, Math.floor(value * 100))
}

/**
 * The client install or update running now, or null: { action: 'install' | 'update', progress, detail }.
 * The job store's live record first (env.install), else what the last shelf answer said (managed.job).
 */
export function installJob(env = {}) {
  const live = env.install
  if (isActive(live)) {
    return { action: live.params?.action || 'install', progress: live.progress ?? 0, detail: live.detail || null }
  }
  const job = env.managed?.job
  if (job && !(live && live.id === job.id)) {
    return { action: job.action || 'install', progress: job.progress ?? 0, detail: job.detail || null }
  }
  return null
}

function megabytes(size) {
  return Number.isFinite(size) && size > 0 ? `${Math.max(1, Math.round(size / (1024 * 1024)))} MB` : null
}

/** The line under a built-in card with no client yet: what Install does. */
export function installLine(offer) {
  const size = megabytes(offer?.size)
  return size ? `Nucleus Unlocked is not installed yet. Install downloads it (${size}).`
    : 'Nucleus Unlocked is not installed yet. Install downloads it.'
}

export const APP_TOO_OLD = (offer) => `This Nucleus Unlocked needs SSBM Nucleus ${offer.minAppVersion} or newer. Update the app first.`

export const UPDATE_REQUIRED = 'Update required: everyone online has to be on the same version.'

export function clientJobStatus(job) {
  const updating = job.action === 'update'
  const action = updating ? 'Updating' : 'Installing'
  const pct = percent(job.progress)
  return {
    state: updating ? 'updating' : 'installing',
    label: pct ? `${action} ${pct}%` : `${action}...`,
    detail: job.detail || `${action} Nucleus Unlocked...`,
  }
}

export function updateOfferLine(offer) {
  const size = megabytes(offer.size)
  return `Nucleus Unlocked ${offer.version} is available${size ? ` (${size})` : ''}.`
}

export function pendingUpdateLine(pending) {
  return `Update to ${pending.version} ready, used from the next game.`
}

export function clientDetails({ client, managed }) {
  const installedAt = client?.source === 'dev' ? null : managed?.installed?.installedAt
  const date = installedAt ? new Date(installedAt) : null
  return [
    date && !Number.isNaN(date.getTime()) && `Installed ${date.toLocaleString()}.`,
    client?.valid && client.cpuBaseline && `Needs a processor with ${client.cpuBaseline}.`,
    client?.valid && (client.playback
      ? 'Replays can be watched from Tracker.' : 'Replay playback from Tracker is unavailable in this version.'),
  ].filter(Boolean).join('\n')
}

// The same verified offer and retry rules drive the primary Update button and the
// Nucleus card's secondary Update button when the primary button shows a game state.
export function managedUpdate(env, verdict) {
  const managed = env.managed || {}
  const selectedVersion = (managed.pending || managed.installed)?.version || env.client?.version
  // A failed page check leaves verifiedAt alone. Only newer verified data or installation can supersede a verdict.
  const currentVerdict = verdict?.offer && selectedVersion !== verdict.offer.version
    && (!managed.verifiedAt || verdict.verifiedAt >= managed.verifiedAt) ? verdict : null
  const offer = currentVerdict?.offer || (managed.updateAvailable ? managed.available : null)
  // The job event can arrive before the refreshed shelf, including when a refresh fails.
  const ended = env.install
  const installedAt = Date.parse(managed.installed?.installedAt) / 1000
  const justFailed = ended?.params?.action === 'update' && ended.ended_at
    && (managed.job?.id === ended.id || (!managed.updateErrorAt && ended.ended_at > (installedAt || 0)))
    && (ended.status === 'failed' || ended.status === 'cancelled')
  const updateError = justFailed
    ? (ended.error || 'The Nucleus Unlocked update was canceled.')
    : managed.errorAction === 'update' ? managed.error : null
  const failureAt = justFailed ? ended.ended_at : managed.updateErrorAt
  const retryPlay = (managed.retryPlay || justFailed) && !(managed.verifiedAt > failureAt)
    && (!currentVerdict || failureAt > currentVerdict.verdictAt)
  if (offer && !retryPlay) {
    const requirement = offer.appTooOld ? `${UPDATE_REQUIRED} ${APP_TOO_OLD(offer)}` : UPDATE_REQUIRED
    return { offer, reason: updateError ? `${requirement} ${updateError}` : requirement, at: 0 }
  }
  if (!offer && managed.checkError && (!updateError || managed.checkedAt > failureAt)) {
    return { offer: null, reason: managed.checkError, at: managed.checkedAt || 0 }
  }
  return { offer: null, reason: updateError, at: failureAt || 0 }
}

export function cardState({ entry, env = {}, active = null, last = null, target = null, checking = null, verdict = null,
  requestError = null }) {
  const chosen = pickTarget(entry, target)
  const out = (state, label, reason, canPlay, { action = canPlay ? 'play' : null, progress = null } = {}) =>
    ({ state, label, reason, canPlay, target: chosen, action, progress })
  const { platform, client, retailIso, slippiPath } = env

  if (chosen === 'mu' && platform?.supported === false) {
    return out('unsupported', null, "Can't run on this PC, see above", false)
  }
  if (checking === entry.id) {
    return out('checking', 'Checking for updates…', null, false)
  }
  if (isActive(active) && active.params?.entryId === entry.id) {
    if (active.extra?.phase === 'running') {
      return out('running', 'Playing', 'Playing now. Close the game to play something else.', false)
    }
    return out('launching', 'Starting...', active.detail || 'Starting...', false)
  }
  // The built-in cards show the job when installing or repairing the client, even before disc setup.
  const job = installJob(env)
  if (chosen === 'mu' && !client?.valid && client?.source !== 'dev' && isBuiltin(entry) && job) {
    const status = clientJobStatus(job)
    return out(status.state, status.label, status.detail, false, { progress: job.progress })
  }
  const checkingRequirements = () =>
    out('checking-requirements', null, !env.checkingClient && env.managed?.checkError || 'Checking...', false)
  if (chosen === 'mu' && platform?.supported === null && !client?.valid && client?.source !== 'dev' && !job) {
    return checkingRequirements()
  }
  if (chosen === 'mu' && !client?.set) {
    if (job) {
      return out('no-client', 'Play', 'Nucleus Unlocked is being installed. This game can start once it is done.', false)
    }
    const managed = env.managed || {}
    if (managed.available?.appTooOld) {
      return out('unavailable', 'Install', APP_TOO_OLD(managed.available), false)
    }
    if (managed.state === 'failed' && managed.error) {
      return out('install-failed', 'Install', managed.error, false, { action: 'install' })
    }
    const reason = (!managed.available && managed.checkError) || installLine(managed.available)
    return out('install', 'Install', reason, false, { action: 'install' })
  }
  if (chosen === 'mu') {
    if (!client.valid) {
      // A dev backend's own client folder (tools/dev/client-folder.txt): installing would not help.
      if (client.source === 'dev') return out('no-client', 'Play', client.error || "The development client folder can't be used.", false)
      // The installed client broke (files removed or changed): the card installs it again.
      return !job
        ? out('install-failed', 'Install', client.error || "The installed Nucleus Unlocked can't be used. Install it again.",
          false, { action: 'install' })
        : out('no-client', 'Play', client.error || "The installed Nucleus Unlocked can't be used.", false)
    }
    if (client.cpuSupported === false) {
      return out('unavailable', 'Play', CPU_MESSAGE, false)
    }
  }
  if (!retailIso?.set) {
    const working = ISO_BUSY[env.setup?.iso]
    if (working) return out('needs-iso', working[0], working[1], false)
    return out('needs-iso', 'Choose ISO', needsIsoReason(retailIso), false, { action: 'iso' })
  }
  const info = entry.targets?.[chosen]
  if (!info?.available) {
    return out('unavailable', 'Play', info?.reason || 'This game cannot be played there.', false)
  }
  if (chosen === 'mu') {
    if (!isBuiltin(entry) && entry.engine === 'compat' && client.engines && !client.engines.compat) {
      return out('unavailable', 'Play',
        'This game needs the compatibility engine (melee_port.exe), and your client does not have it. '
        + 'Play it in Dolphin, or choose the Source Port in its menu.', false)
    }
  }
  if (chosen === 'dolphin' && !slippiPath) {
    if (env.setup?.slippi) return out('needs-dolphin', 'Checking...', 'Checking your Slippi Dolphin folder...', false)
    return out('needs-dolphin', 'Set up Dolphin', NEEDS_DOLPHIN, false, { action: 'slippi' })
  }
  if (isActive(active)) {
    return out('busy', 'Play', active.params?.settingsWindow ? 'The game settings window is open.'
      : active.params?.replay ? 'A replay is playing in Nucleus Unlocked.' : 'Another game is running.', false)
  }
  if (checking) return out('busy', 'Play', 'Another game is already starting.', false)
  let clientNotice = null
  let clientNoticeAt = 0
  if (chosen === 'mu' && client?.source === 'managed') {
    if (job?.action === 'update') {
      const status = clientJobStatus(job)
      return out(status.state, status.label, status.detail, false, { progress: job.progress })
    }
    const update = managedUpdate(env, verdict)
    if (update.offer) {
      if (platform?.supported === null) return checkingRequirements()
      return out('update-required', 'Update', update.reason, false, { action: update.offer.appTooOld ? null : 'update' })
    }
    clientNotice = update.reason
    clientNoticeAt = update.at
  }
  const lastForEntry = last?.params?.entryId === entry.id ? last : null
  const outcome = lastForEntry?.status === 'done' ? lastForEntry.result?.outcome : null
  const crashed = outcome === 'crashed'
  const launchError = lastForEntry?.status === 'failed' || ENDED_BADLY.has(outcome)
  const lastAt = crashed || launchError ? lastForEntry.ended_at || 0 : 0
  if (requestError && requestError.at >= Math.max(clientNoticeAt, lastAt)) {
    return out('error', 'Play', requestError.message, true)
  }
  if (!clientNotice || lastAt >= clientNoticeAt) {
    if (crashed) return out('crashed', 'Play again', lastForEntry.result.message || 'The game crashed.', true)
    if (launchError) {
      return out('error', 'Play', lastForEntry.error || lastForEntry.result?.message || 'The game could not start.', true)
    }
  }
  return out('ready', 'Play', clientNotice, true)
}

/**
 * What the card for a running shelf_add job says (AddingCard.jsx): { name, badge, detail }.
 * A job with params.replace builds a new version of a game already on the shelf (play/adding.py);
 * that game's own card stays as it is until the new one is ready.
 */
export function addingCard(job) {
  const name = job?.params?.name || 'New game'
  const replacing = Boolean(job?.params?.replace)
  return {
    name,
    badge: replacing ? 'Replacing' : 'Adding',
    detail: job?.detail || (replacing ? 'Replacing...' : 'Adding...'),
  }
}

/**
 * The entry whose cover an ended shelf_add job may have changed under the same address, or null:
 * a replace keeps the entry's id, so its card must ask for the cover again (PlayApp coverVersions).
 */
export function replacedEntry(job) {
  return job?.status === 'done' && job.result?.replaced && typeof job.result.entryId === 'string'
    ? job.result.entryId : null
}

/** The engine line on a card, when it is worth one ('Runs on the compatibility engine...'). */
export function engineNote(entry) {
  // The built-in games always run on the Source Port (play/launch.py): no engine line, no choice.
  if (isBuiltin(entry) || entry?.engine !== 'compat') return null
  return entry.engineReason || 'Runs on the compatibility engine (slower).'
}

// ── "Send crash report" on a crashed card (play/crash_report.py, usePlayCrashReport.js) ──

/** The ended play_launch job a crashed card can report, or null: the crash the card's red line is about. */
export function crashJobId({ state, last }) {
  if (state !== 'crashed' || !last || last.status !== 'done' || last.result?.outcome !== 'crashed') return null
  return typeof last.id === 'string' && last.id ? last.id : null
}

/**
 * The confirmation's text for GET /api/play/crash-report/<job> (crash_report.preview): every file and
 * fact a send would carry, what is removed from them, what is left out, and where it goes.
 */
export function crashReportSummary(preview = {}) {
  const lines = gameFileLines(preview.files || []).map((line) => `• ${line}`)
  const game = preview.game || {}
  const version = game.version
    ? `Nucleus Unlocked ${game.version}${game.build ? ` (build ${game.build})` : ''}`
    : 'Your Nucleus Unlocked version'
  lines.push(`• ${version}, SSBM Nucleus ${preview.appVersion || '(version unknown)'}, ${preview.os || 'your Windows version'}`)
  if (preview.signedIn) lines.push('• Your Discord name, because you are signed in to Nucleus')
  const out = ['This sends the developer:', '', ...lines, '',
    'Your Windows user name is removed from file paths, and your Slippi name and connect codes are removed.']
  if (preview.notSent?.length) out.push(excludedFilesLine(preview.notSent))
  out.push('', 'It goes privately to the developer.')
  return out.join('\n')
}

/**
 * The button beside a crash message: { label, disabled, error }. `report` is this crash's record in
 * usePlayCrashReport ({ status: 'working' | 'sent' | 'error', error }) or undefined (not asked yet).
 * Sent stays sent for that crash; an error keeps the button so it can be tried again.
 */
export function crashButton(report) {
  if (report?.status === 'sent') return { label: 'Sent', disabled: true, error: null }
  if (report?.status === 'working') return { label: 'Sending...', disabled: true, error: null }
  if (report?.status === 'checking') return { label: 'Send crash report', disabled: true, error: null }
  return { label: 'Send crash report', disabled: false, error: report?.status === 'error' ? report.error || 'Sending failed.' : null }
}

/** What a failed send says (an ApiError's status and message). */
export function crashSendError(err) {
  if (err?.status === 0) return 'No connection. Check your internet and try again.'
  return err?.message || 'The crash report could not be sent.'
}
