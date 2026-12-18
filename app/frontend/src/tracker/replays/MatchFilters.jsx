import { BACKEND_URL } from '../../shared/config/config'
import { charName, stageName } from '../../shared/data/meleeNames'
import IconSelect from '../../shared/ui/IconSelect'

const API = `${BACKEND_URL}/api/nucleome`

export default function MatchFilters({ facets, filters: f, setFilter, firstLabel }) {
  return (
    <>
      <IconSelect
        value={f.my_char}
        onChange={(v) => setFilter('my_char', v)}
        placeholder={firstLabel}
        options={(facets?.my_characters || []).map(({ character, games: n }) => ({
          value: character, label: charName(character), count: n,
          icon: `${API}/stock/${character}/0`,
        }))}
      />
      <IconSelect
        value={f.opp_char}
        onChange={(v) => setFilter('opp_char', v)}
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
    </>
  )
}
