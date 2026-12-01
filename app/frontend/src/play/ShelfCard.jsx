/**
 * ShelfCard - one game on the shelf: its picture (coverKind: the built-in Nucleus Unlocked game's is drawn
 * from the app's own logo and the game's name, Vanilla's is the user's disc banner, an added game's is its
 * cover), its name and one line (cardLine), what state it is in (playCards.js), and its Play
 * button, with the quieter menu and "where to play" beside it. A game that cannot start yet because
 * of setup the user can do has that step on the button instead of a disabled Play (cardState
 * `action`): with no game client installed it installs it (Install, then Installing 42%, then
 * Play), with no Melee ISO it finds or asks for it (Choose ISO), and with a newer managed client
 * it updates it (Update). A game that crashed has
 * "Send crash report" under its red line (usePlayCrashReport: it asks first, and sends once per
 * crash). Names and descriptions are rendered as text.
 */
import { useLayoutEffect, useRef, useState } from 'react'
import LeftOutMods from './LeftOutMods'
import { backendMediaUrl } from '../shared/config/config'
import { playHoverSound } from '../shared/audio/sounds'
import {
  APP_TOO_OLD, NUCLEUS_ID, bannerFit, cardLine, cardState, clientJobStatus, coverKind, crashButton, crashJobId, engineNote,
  installJob, managedUpdate, pendingUpdateLine, percent, updateOfferLine,
} from './playCards'

/** The Nucleus Unlocked game's picture: the app's logo and the game's name in the header wordmark's style, banner-shaped like Vanilla's. */
function NucleusArt() {
  return (
    <span className="play-art-nucleus" aria-hidden="true">
      <img className="play-art-nucleus-logo" src="./nucleuslogo.svg" alt="" />
      <span className="play-art-nucleus-word">
        <span className="play-art-nucleus-name">Nucleus</span> Unlocked
      </span>
    </span>
  )
}

/**
 * Vanilla's picture: the disc's whole 96x32 banner, framed as the Projects page frames it, at the
 * largest whole-pixel size that fits the picture area (bannerFit), so it stays sharp and uncropped.
 * Sized again when the area changes or the display's scaling does.
 */
function BannerArt({ src, onError }) {
  const area = useRef(null)
  const [fit, setFit] = useState(null)
  useLayoutEffect(() => {
    const box = area.current?.parentElement
    if (!box) return undefined
    let media = null
    const measure = () => {
      const dpr = window.devicePixelRatio || 1
      setFit(bannerFit({ width: box.clientWidth, height: box.clientHeight, dpr }))
      media?.removeEventListener('change', measure)
      media = window.matchMedia?.(`(resolution: ${dpr}dppx)`) || null
      media?.addEventListener('change', measure)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => { observer.disconnect(); media?.removeEventListener('change', measure) }
  }, [])
  return (
    <span ref={area} className="play-banner-frame" style={fit ? undefined : { visibility: 'hidden' }}>
      <img src={src} alt="" onError={onError}
        style={fit ? { width: `${fit.width}px`, height: `${fit.height}px` } : undefined} />
    </span>
  )
}

function Cover({ entry, coverVersion, badge }) {
  const kind = coverKind(entry)
  const src = kind === 'banner' || kind === 'picture'
    ? backendMediaUrl(`/api/play/shelf/${encodeURIComponent(entry.id)}/cover`, coverVersion)
    : null
  const [failed, setFailed] = useState(null)
  const shown = src && failed === src ? 'plain' : kind
  return (
    <div className={`play-cover play-cover--${shown}`}>
      {shown === 'nucleus' && <NucleusArt />}
      {shown === 'banner' && <BannerArt src={src} onError={() => setFailed(src)} />}
      {shown === 'picture' && <img src={src} alt="" onError={() => setFailed(src)} />}
      {shown === 'plain' && <span className="play-cover-title" aria-hidden="true">{entry.name}</span>}
      {badge && <span className="play-cover-badge">{badge}</span>}
    </div>
  )
}

/** Under a crash message: send it to the developer (asks first), then Sent; a failure can be tried again. */
function CrashReportLine({ report, onSend }) {
  const button = crashButton(report)
  return (
    <div className="play-card-crash">
      <button type="button" className="btn-secondary play-crash-button" disabled={button.disabled}
        onMouseEnter={playHoverSound} onClick={onSend}>
        {button.label}
      </button>
      {button.error && <p className="play-card-crash-error" role="alert">{button.error}</p>}
    </div>
  )
}

export default function ShelfCard({
  entry, env, active, last, checking, verdict, requestError, onPlay, onInstall, onUpdate, onCancelInstall, children, coverVersion,
  checkedManually, crash = null, setup = null, onCheckClient,
}) {
  const [target, setTarget] = useState(null)
  const card = cardState({ entry, env, active, last, target, checking, verdict, requestError })
  const quiet = card.state === 'unsupported' || card.state === 'checking-requirements'
  const requestNotice = !quiet && !card.canPlay && card.state !== 'update-required' ? requestError?.message : null
  const reason = requestNotice || card.reason
  const state = requestNotice ? 'error' : card.state
  const engine = engineNote(entry)
  const line = cardLine(entry, card.target)
  const busy = state === 'launching' || state === 'running'
  const showClient = entry.id === NUCLEUS_ID && env.platform?.supported === true && env.client?.source !== 'dev'
  const managed = showClient ? env.managed : null
  const job = showClient ? installJob(env) : null
  const update = showClient && env.client?.source === 'managed' && !job ? managedUpdate(env, verdict) : null
  const offer = update?.offer
  const checkedOffer = !job && (offer || managed?.available)
  const appNotice = checkedOffer?.appTooOld ? APP_TOO_OLD(checkedOffer) : null
  const cardShowsJob = card.state === 'installing' || card.state === 'updating'
  const progress = cardShowsJob ? card.progress : job?.progress
  const jobStatus = job && !cardShowsJob ? clientJobStatus(job) : null
  const updating = card.state === 'updating' || jobStatus?.state === 'updating'
  const updateNotice = update?.reason && !reason?.includes(update.reason) ? update.reason : null
  const installError = !job && managed?.errorAction === 'install' && managed.error !== reason ? managed.error : null
  const checkError = !job && managed?.checkError
  const checkedAt = checkedManually && !job && !offer && !managed?.updateAvailable && !managed?.pending && !checkError
    ? managed?.checkedAt : null
  const steps = { ...setup, install: onInstall, update: onUpdate }
  const step = steps[card.action]
  const stepping = !!card.action && card.action !== 'play'
  const crashId = crash ? crashJobId({ state, last }) : null

  return (
    <article className={`play-card play-card--${state}`} data-entry={entry.id}>
      <Cover entry={entry} coverVersion={coverVersion}
        badge={busy ? (state === 'running' ? 'Playing' : 'Starting') : card.state === 'installing' ? 'Installing' : null} />
      <div className="play-card-body">
        <h3 className="play-card-name" title={entry.name}>{entry.name}</h3>
        {quiet && <p className="play-card-description" role="status">{reason}</p>}
        {!quiet && line && <p className="play-card-description">{line}</p>}
        {engine && <p className="play-card-engine">{engine}</p>}
        <LeftOutMods items={entry.leftOut} collapsed />
        <LeftOutMods items={entry.changed} heading="Changed" collapsed />
        {!quiet && reason && <p className={`play-card-reason play-card-reason--${state}`} role={state === 'error' || state === 'crashed' || state === 'install-failed' ? 'alert' : undefined}>{reason}</p>}
        {crashId && <CrashReportLine report={crash.byJob[crashId]} onSend={() => crash.send(crashId)} />}
        {offer && <p className="play-card-reason">{updateOfferLine(offer)}</p>}
        {updateNotice && <p className="play-card-reason">{updateNotice}</p>}
        {appNotice && !reason?.includes(appNotice) && !updateNotice?.includes(appNotice) && (
          <p className="play-card-reason play-card-reason--error" role="alert">{appNotice}</p>
        )}
        {offer && !offer.appTooOld && card.state !== 'update-required' && card.action !== 'install' && !checking && onUpdate && (
          <p className="play-card-update">
            <button type="button" className="play-secondary" onMouseEnter={playHoverSound} onClick={onUpdate}>Update</button>
          </p>
        )}
        {installError && <p className="play-card-reason play-card-reason--error" role="alert">{installError}</p>}
        {checkError && checkError !== reason && checkError !== updateNotice && (
          <p className="play-card-reason" role="status">{checkError}</p>
        )}
        {checkedAt && <p className="play-card-reason" role="status">
          Up to date (checked {new Date(checkedAt * 1000).toLocaleString()}).
        </p>}
        {managed?.pending && <p className="play-card-reason" role="status">{pendingUpdateLine(managed.pending)}</p>}
        {jobStatus && <p className="play-card-reason">
          {jobStatus.label} · {jobStatus.detail}
        </p>}
        {progress != null && (
          <>
            <div className="play-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100}
              aria-valuenow={percent(progress)} aria-label={updating ? 'Updating Nucleus Unlocked' : 'Installing Nucleus Unlocked'}>
              <div className="play-progress-fill" style={{ width: `${percent(progress)}%` }} />
            </div>
            {onCancelInstall && (
              <p className="play-card-update">
                <button type="button" className="play-link" onClick={onCancelInstall}>Cancel</button>
              </p>
            )}
          </>
        )}
      </div>
      <div className="play-card-actions">
        {children?.({ target: card.target, setTarget, updateRequired: card.state === 'update-required' })}
        {card.state === 'checking-requirements' && entry.id === NUCLEUS_ID && env.managed?.checkError
          && !env.checkingClient && onCheckClient && (
            <button type="button" className="btn-secondary" onClick={onCheckClient}>Retry check</button>
        )}
        {!quiet && <button
          type="button"
          className="btn-primary play-button"
          disabled={stepping ? !step : !card.canPlay || busy}
          onMouseEnter={playHoverSound}
          onClick={() => (stepping ? step() : onPlay(entry, card.target))}
        >
          {card.label}
        </button>}
      </div>
    </article>
  )
}
