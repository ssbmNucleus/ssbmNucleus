/**
 * PlayApp - Play mode: Nucleus's launcher for its game client (gate play; App.jsx reaches this
 * file only through import.meta.glob, so a build without Play carries none of it).
 *
 * Games: the shelf (the built-in Nucleus and Vanilla, then every game added from an export,
 * and one being added), the Slippi account the games sign in with (a dropdown that switches between
 * the accounts Play remembers: AccountLine), and a shortcut to game settings.
 * Each card has its Play button and its menu, and the last card adds another project
 * (openInstall: both that and a card's Edit mods go to the Install page). A game that cannot
 * start yet because of setup has that step on its button instead of a disabled Play: Install (the
 * client, from the signed client feed: usePlayClient), Choose ISO and Set up Dolphin (usePlaySetup,
 * which also looks for the ISO by itself the first time the page shows). A game
 * that crashed can be reported from its card (usePlayCrashReport).
 * Game settings shows the selected client version.
 */
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { api } from '../shared/transport/api'
import { useActiveJob, useJobEnd } from '../shared/jobs/useJobs'
import AccountLine from './AccountLine'
import AddingCard from './AddingCard'
import AddGameCard from './AddGameCard'
import { EntryMenu } from './EntryActions'
import InstalledSkins from './InstalledSkins'
import { PLAY_REPORT_TITLE } from './gameReportForm'
import PlayReportDialog from './PlayReportDialog'
import PlaySettings, { GameSettingsButton } from './PlaySettings'
import ShelfGrid from './ShelfGrid'
import { NUCLEUS_ID, UNSUPPORTED_PLATFORM, clientDetails, installJob, pickTarget, replacedEntry, targetChoices } from './playCards'
import { openInstall } from './openInstall'
import { SHELF_ADD_KIND, usePlayShelf } from './usePlayShelf'
import { SETTINGS_KEY, usePlayLaunch } from './usePlayLaunch'
import { usePlayClient } from './usePlayClient'
import { usePlayCrashReport } from './usePlayCrashReport'
import { usePlaySetup } from './usePlaySetup'
import './play.css'

function PlayPage({ children }) {
  return (
    <main className="app-content play-app mode-enter">
      <div className="play-shell">{children}</div>
    </main>
  )
}

export default function PlayApp({ visible = true, settingsHost, settingsActive }) {
  const shelf = usePlayShelf(visible || settingsActive)
  const launcher = usePlayLaunch(shelf.reload, shelf.env.client?.source === 'managed')
  const client = usePlayClient(visible, shelf.reload)
  const adding = useActiveJob(SHELF_ADD_KIND)
  const crash = usePlayCrashReport()
  const setup = usePlaySetup({
    ready: visible && shelf.loaded && (shelf.env.platform?.supported === true || shelf.entries.some(entry =>
      pickTarget(entry, 'dolphin') === 'dolphin' && targetChoices(entry).some(choice => choice.id === 'dolphin' && choice.available))),
    needsIso: !shelf.env.retailIso?.set,
    onChanged: shelf.reload,
  })
  const [coverVersions, setCoverVersions] = useState({})
  const [report, setReport] = useState(null)
  const [skinEntry, setSkinEntry] = useState(null)
  const [revealError, setRevealError] = useState(null)
  const revealData = async () => {
    setRevealError(null)
    try {
      await api.post('/api/play/reveal', {})
    } catch (err) {
      playSound('back')
      setRevealError(err.message || 'The data folder could not be opened.')
    }
  }
  // Focus goes back to the control that opened the Install page, unless something else took it.
  const leftFrom = useRef(null)
  useEffect(() => {
    if (!visible || !leftFrom.current) return
    if (document.activeElement === document.body) leftFrom.current.focus()
    leftFrom.current = null
  }, [visible])
  const goInstall = (detail, button) => {
    leftFrom.current = button
    openInstall(detail)
  }
  const coverChanged = (id) => setCoverVersions((current) => ({ ...current, [id]: Date.now() }))
  // A replaced game keeps its id, so its cover's address: ask for the picture again.
  useJobEnd(SHELF_ADD_KIND, (job) => { const id = replacedEntry(job); if (id) coverChanged(id) })
  const managed = client.checkError ? { ...shelf.env.managed, checkError: client.checkError } : shelf.env.managed
  const env = { ...shelf.env, managed, install: client.job, setup: setup.busy, checkingClient: client.checking }
  const unsupported = env.platform?.supported === false
  const windowButton = {
    available: env.client?.valid && env.client.cpuSupported !== false && !unsupported,
    open: launcher.active?.params?.settingsWindow === true,
    onClick: launcher.openGameSettings,
  }
  const settingsError = launcher.errors[SETTINGS_KEY]?.message
  // Share the launcher and selected client with Settings even when opened from another mode.
  const settings = settingsHost && createPortal(
    shelf.loaded ? <PlaySettings env={env} windowButton={windowButton} error={settingsError} />
      : <p className="play-banner" role="status">{shelf.error || 'Loading Unlocked settings…'}</p>,
    settingsHost,
  )

  const canCheck = !unsupported && env.client?.source === 'managed' && !installJob(env)
  const details = unsupported ? null : clientDetails(env)
  return (
    <>{settings}<PlayPage>
      <header className="play-header">
        <div className="play-heading">
          <h2 className="play-title">Your games</h2>
          <AccountLine visible={visible} running={Boolean(launcher.active?.params?.entryId)} />
        </div>
        <div className="play-header-actions">
          <button type="button" className="btn-secondary play-header-button"
            onMouseEnter={playHoverSound} onClick={revealData}>
            Open data folder
          </button>
          <button type="button" className="btn-secondary play-header-button"
            aria-haspopup="dialog" onMouseEnter={playHoverSound} onClick={() => setReport({})}>
            {PLAY_REPORT_TITLE}
          </button>
          <GameSettingsButton {...windowButton} className="btn-secondary play-header-button" />
        </div>
      </header>
      {shelf.error && !shelf.loaded && <p className="play-banner play-banner--error">{shelf.error}</p>}
      {settingsError && <p className="play-banner play-banner--error" role="alert">{settingsError}</p>}
      {unsupported && <p className="play-banner">{env.platform.message || UNSUPPORTED_PLATFORM}</p>}
      {client.error && <p className="play-banner play-banner--error" role="alert">{client.error}</p>}
      {setup.error && <p className="play-banner play-banner--error" role="alert">{setup.error}</p>}
      {revealError && <p className="play-banner play-banner--error" role="alert">{revealError}</p>}
      <ShelfGrid
        entries={shelf.entries}
        env={env}
        launcher={launcher}
        client={client}
        crash={crash}
        setup={{ iso: setup.chooseIso, slippi: setup.chooseSlippi }}
        adding={<>
          <AddingCard job={adding} />
          {shelf.loaded && !unsupported && <AddGameCard onAdd={(button) => goInstall({ addGame: true }, button)} />}
        </>}
        coverVersions={coverVersions}
        renderActions={(entry, { target, updateRequired }) => {
          const running = launcher.active?.params?.entryId === entry.id
          return (
            <EntryMenu entry={entry} running={running} onChanged={shelf.reload} onError={launcher.setError}
              onInstalledSkins={entry.id === NUCLEUS_ID || entry.origin?.kind === 'project'
                ? () => setSkinEntry(entry) : null}
              onEditMods={(projectPath, button) => goInstall({ projectPath }, button)}
              onCoverChanged={coverChanged}
              clientDetails={entry.id === NUCLEUS_ID ? details : null}
              onCheckForUpdates={entry.id === NUCLEUS_ID && canCheck ? () => client.check(true) : null}
              checkingForUpdates={client.checking}
              onCheckAndPlay={updateRequired ? () => launcher.launch(entry, target) : null} />
          )
        }}
      />
      {visible && report && <PlayReportDialog entries={shelf.entries} cardId={report.cardId}
        onClose={() => setReport(null)} onShelfChanged={shelf.reload} />}
      {visible && skinEntry && <InstalledSkins key={skinEntry.id} entry={skinEntry} onClose={() => setSkinEntry(null)} />}
    </PlayPage></>
  )
}
