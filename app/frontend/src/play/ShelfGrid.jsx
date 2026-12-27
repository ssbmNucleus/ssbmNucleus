import ShelfCard from './ShelfCard'

/**
 * The shelf: one card per game, the built-in ones first, then `adding` (a game on its way, and the
 * Add a game card). `client` is usePlayClient's install, update and cancel (optional); `crash` is usePlayCrashReport's, for a card
 * whose game crashed (optional); `setup` is what a card's button does for a setup step other than
 * the install: { iso, slippi } (optional, playCards.js cardState `action`).
 */
export default function ShelfGrid({
  entries, env, launcher, client = null, adding = null, renderActions, coverVersions = {}, crash = null, setup = null,
}) {
  return (
    <div className="play-grid">
      {entries.map((entry) => (
        <ShelfCard
          key={entry.id}
          entry={entry}
          env={env}
          active={launcher.active}
          checking={launcher.checking}
          verdict={launcher.verdict}
          last={launcher.lastByEntry[entry.id] || null}
          requestError={launcher.errors[entry.id] || null}
          onPlay={launcher.launch}
          onInstall={client?.install}
          onUpdate={client?.update}
          onCancelInstall={client?.cancel}
          checkedManually={client?.checkedManually && !client.checking}
          onCheckClient={client?.check ? () => client.check(true) : null}
          coverVersion={coverVersions[entry.id]}
          crash={crash}
          setup={setup}
        >
          {renderActions ? (cardProps) => renderActions(entry, cardProps) : undefined}
        </ShelfCard>
      ))}
      {adding}
    </div>
  )
}
