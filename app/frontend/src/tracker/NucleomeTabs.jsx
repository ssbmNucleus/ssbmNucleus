import { playHoverSound } from '../shared/audio/sounds'
import { COMBO_VIDEO_ENABLED, RANDALL_ENABLED } from '../shared/config/features'
import luckyStatsIcon from './luckystats/luckystats-clover-white.svg'

export const NUCLEOME_TABS = [
  ...(RANDALL_ENABLED
    ? [{ id: 'coach', label: 'AI', blurb: 'Ask about your replays and stats.' }]
    : []),
  { id: 'stats', label: 'Stats', blurb: 'Matchups, characters, habits — your game in numbers.' },
  { id: 'luckystats', label: 'Lucky Stats', icon: luckyStatsIcon, blurb: 'Your bracket runs, event standings, ratings, regional PR, and Fantasy Draft.' },
  { id: 'replays', label: 'Replays', blurb: 'Browse, filter, and watch your Slippi replays.' },
  { id: 'combos', label: 'Combos', blurb: 'Every combo you’ve ever landed — searchable.' },
  ...(COMBO_VIDEO_ENABLED
    ? [{ id: 'combovideo', label: 'Combo Video', blurb: 'Edit and export clips from your replays.' }]
    : []),
]

export function NucleomeTabs({ activeTab, onTabChange }) {
  return NUCLEOME_TABS.map((tab) => (
        <button
          key={tab.id}
          className={`tab ${activeTab === tab.id ? 'active' : ''}`}
          onMouseEnter={playHoverSound}
          onClick={() => onTabChange(tab.id)}
        >
          {tab.icon ? <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4em' }}>
            <img src={tab.icon} alt="" width="16" height="16" />{tab.label}
          </span> : tab.label}
        </button>
  ))
}
