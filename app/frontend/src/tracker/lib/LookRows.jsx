import { BACKEND_URL } from '../../shared/config/config'
import { charName, stageName } from '../../shared/data/meleeNames'
import GallerySelect from '../../shared/ui/GallerySelect'
import './ModsModal.css'

const API = `${BACKEND_URL}/api/nucleome`
// An icon the backend cannot draw (no game disc for its sprites) leaves its
// space empty instead of a broken-image mark.
const hideBroken = (event) => { event.currentTarget.style.visibility = 'hidden' }

// The Vault skin pickers of the Combos tab's playlist watch: one row per stage
// with stage skins, one per character, each a picture-first GallerySelect.
// `characters` / `stages` are watch-mods/playlist-options' answer. The playlist
// popup, Combo Video's Render for real and a Combo Video clip's own skins all
// use these rows. `value(kind, id)` is the picked id ('' shows `placeholder`);
// `lead` options go before the Vault ones (a clip's explicit "Vanilla").
export default function LookRows({
  characters, stages, value, onChange, placeholder = () => 'Vanilla', lead = [],
  subtitle = () => 'Character',
}) {
  const stageRows = (stages || []).filter((s) => (s.mods || []).length > 0)
  return (
    <div className="watchmods-players">
      {stageRows.map((s) => (
        <div key={`stage-${s.stage}`} className="watchmods-player watchmods-stagerow">
          <img className="watchmods-stageicon" alt="" src={`${API}/stage-icon/${s.stage}`} onError={hideBroken} />
          <div className="watchmods-who">
            <span className="watchmods-char">{stageName(s.stage)}</span>
            <span className="watchmods-name">Stage</span>
          </div>
          <GallerySelect
            value={value('stage', s.stage)}
            onChange={(v) => onChange('stage', s.stage, v)}
            placeholder={placeholder('stage', s.stage)}
            aspect="landscape"
            searchPlaceholder="Search stage mods…"
            options={[...lead, ...s.mods.map((m) => ({
              value: m.id, label: m.name,
              icon: m.screenshot ? `${BACKEND_URL}${m.screenshot}` : undefined,
            }))]}
          />
        </div>
      ))}
      {(characters || []).map((c) => (
        <div key={`char-${c.character}`} className="watchmods-player">
          <img className="watchmods-stock" alt="" onError={hideBroken}
               src={`${API}/stock/${c.character}/${c.costumes?.[0] ?? 0}`} />
          <div className="watchmods-who">
            <span className="watchmods-char">{charName(c.character)}</span>
            <span className="watchmods-name">{subtitle(c)}</span>
          </div>
          {c.skins.length > 0 ? (
            <GallerySelect
              value={value('character', c.character)}
              onChange={(v) => onChange('character', c.character, v)}
              placeholder={placeholder('character', c.character)}
              aspect="portrait"
              searchPlaceholder="Search skins…"
              options={[...lead, ...c.skins.map((s) => ({
                value: s.id, label: s.name, icon: `${BACKEND_URL}${s.csp}`,
              }))]}
            />
          ) : (
            <span className="watchmods-noskins">No vault skins for {charName(c.character)}</span>
          )}
        </div>
      ))}
    </div>
  )
}

/** A skin or stage skin's name in the playlist options, for labels. */
export function lookName(options, kind, id, pick) {
  if (!pick) return 'Vanilla'
  const list = kind === 'stage'
    ? (options?.stages || []).find((s) => `${s.stage}` === `${id}`)?.mods
    : (options?.characters || []).find((c) => `${c.character}` === `${id}`)?.skins
  return list?.find((item) => `${item.id}` === `${pick}`)?.name || pick
}
