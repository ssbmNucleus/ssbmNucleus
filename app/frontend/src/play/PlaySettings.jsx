import { playHoverSound } from '../shared/audio/sounds'
import { pendingUpdateLine } from './playCards'

export function GameSettingsButton({ available, open, onClick, className = 'play-secondary' }) {
  return (
    <button type="button" className={className} disabled={!available || open}
      onMouseEnter={playHoverSound} onClick={onClick}>
      {open ? 'Settings window open' : 'Game settings'}
    </button>
  )
}

export default function PlaySettings({ env, windowButton, error }) {
  const { client, managed } = env
  const dev = client?.source === 'dev'
  const installed = dev ? null : managed?.installed
  const version = installed?.version || client?.version
  const pending = !dev && managed?.pending
  const versionLine = client?.set || installed || pending
    ? `Nucleus Unlocked ${version || 'Unknown'}`
    : 'Nucleus Unlocked is not installed.'

  return (
    <div className="play-settings">
      <GameSettingsButton {...windowButton} />
      {error && <p className="play-settings-error" role="alert">{error}</p>}
      <p className="play-settings-detail" role="status">
        {versionLine}{pending && ` · ${pendingUpdateLine(pending)}`}
      </p>
      {dev && (
        <p className="play-settings-detail">
          Development: Unlocked games start from {client.folder} (tools/dev/client-folder.txt).
          {!client.valid && client.error ? ` ${client.error}` : ''}
        </p>
      )}
      {managed?.testFeed && (
        <p className="play-settings-detail">Development: this backend reads a local test feed, signed with a test key.</p>
      )}
    </div>
  )
}
