import { BACKEND_URL } from '../../shared/config/config'
import { playSound, playHoverSound } from '../../shared/audio/sounds'
import { charName, stageName } from '../../shared/data/meleeNames'
import IconSelect from '../../shared/ui/IconSelect'
import FilterSelect from '../../shared/ui/FilterSelect'

const API = `${BACKEND_URL}/api/nucleome`

const isNum = (v) => /^\d+(\.\d+)?$/.test(v)
const MIN_MOVES = [
  { value: '4', label: '4+ moves' },
  { value: '5', label: '5+ moves' },
  { value: '6', label: '6+ moves' },
  { value: '7', label: '7+ moves' },
]
const MIN_MOVES_INPUTS = [{
  key: 'n', before: 'At least', after: 'moves',
  encode: (n) => `${Math.round(n)}`,
  decode: (v) => (isNum(v) ? Number(v) : null),
  format: (n) => `${n}+ moves`,
}]
const MIN_DAMAGE = [
  { value: '30', label: '30%+' },
  { value: '50', label: '50%+' },
  { value: '70', label: '70%+' },
  { value: '100', label: '100%+' },
]
const MIN_DAMAGE_INPUTS = [{
  key: 'n', before: 'At least', after: '% damage',
  encode: (n) => `${n}`,
  decode: (v) => (isNum(v) ? Number(v) : null),
  format: (n) => `${n}%+ damage`,
}]
const KINDS = [
  { value: 'true', label: 'True combos' },
  { value: 'string', label: 'Strings' },
]
const DATE_RANGES = [
  { value: '30', label: 'Last 30 days' },
  { value: '180', label: 'Last 6 months' },
  { value: '365', label: 'Last year' },
]

/** '365' (days back) -> ISO date prefix for the API's date_from. */
export function dateFromDays(days) {
  if (!days) return ''
  const d = new Date(Date.now() - Number(days) * 86400e3)
  return d.toISOString().slice(0, 10)
}

export default function EligibilityFilters({ facets, filters: f, onChange }) {
  const setFilter = (key, value) => onChange({ ...f, [key]: value })

  return (
    <div className="cv-filters">
      <div className="cv-filters-row">
        <IconSelect
          value={f.my_char}
          onChange={(v) => setFilter('my_char', v)}
          placeholder="Me: any character"
          options={(facets?.my_characters || []).map(({ character, games: n }) => ({
            value: character, label: charName(character), count: n,
            icon: `${API}/stock/${character}/0`,
          }))}
        />
        <IconSelect
          value={f.vs_char}
          onChange={(v) => setFilter('vs_char', v)}
          placeholder="Vs: any character"
          options={(facets?.opp_characters || []).map(({ character, games: n }) => ({
            value: character, label: charName(character), count: n,
            icon: `${API}/stock/${character}/0`,
          }))}
        />
        <IconSelect
          value={f.stage}
          onChange={(v) => setFilter('stage', v)}
          placeholder="Any stage"
          options={(facets?.stages || []).map(({ stage, games: n }) => ({
            value: stage, label: stageName(stage), count: n,
            icon: `${API}/stage-icon/${stage}`,
          }))}
        />
        <FilterSelect
          value={f.min_moves}
          onChange={(v) => setFilter('min_moves', v)}
          anyLabel="Any length"
          options={MIN_MOVES}
          inputs={MIN_MOVES_INPUTS}
        />
        <FilterSelect
          value={f.min_damage}
          onChange={(v) => setFilter('min_damage', v)}
          anyLabel="Any damage"
          options={MIN_DAMAGE}
          inputs={MIN_DAMAGE_INPUTS}
        />
        <FilterSelect
          value={f.kind}
          onChange={(v) => setFilter('kind', v)}
          anyLabel="Combos & strings"
          options={KINDS}
        />
        <FilterSelect
          value={f.date_days}
          onChange={(v) => setFilter('date_days', v)}
          anyLabel="Any date"
          options={DATE_RANGES}
        />
        <button
          className={`cv-kills ${f.kills ? 'active' : ''}`}
          onMouseEnter={playHoverSound}
          onClick={() => { playSound('boop'); setFilter('kills', !f.kills) }}
          title="Show only combos that take a stock"
        >
          Kills only
        </button>
      </div>
    </div>
  )
}
