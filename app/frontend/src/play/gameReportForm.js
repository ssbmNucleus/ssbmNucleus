export const PLAY_REPORT_TITLE = 'Report a problem or idea'
export const REPORT_TYPES = [
  { id: 'problem', label: 'Problem' },
  { id: 'idea', label: 'Idea' },
]

export function needsGamePreview(type, includeGame) {
  return type === 'problem' || includeGame
}

export function gameSessionNotice(preview) {
  switch (preview?.state) {
    case 'session': {
      const { entry, outcome, message } = preview
      const status = outcome === 'crashed' && !message?.startsWith('The game crashed')
        ? ['Crashed.', message].filter(Boolean).join(' ')
        : message || (outcome === 'quit' ? 'Closed.' : '')
      return [`Last session for ${entry.name}.`, status].filter(Boolean).join(' ')
    }
    case 'never_played': return 'No recorded session for this game.'
    case 'running': return `${preview.entry.name} is still running. Close it to include its latest session.`
    case 'dolphin': return `${preview.entry.name} was last played in Dolphin. There is no Unlocked log for that session.`
    case 'none': return 'No recorded session for this game.'
    default: return ''
  }
}
