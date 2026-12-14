/**
 * looks.js — the skins a real render dresses each clip in.
 *
 * The vocabulary is the Combos tab's playlist watch (watch-mods/playlist-start):
 * a character id -> a Vault skin id, a stage id -> a stage-skin (variant) id.
 * The project holds the defaults ({characters, stages}); a clip may override a
 * character (its own {characters}) or its stage skin (its `stage`), where ''
 * is an explicit Vanilla and a missing key inherits the default. The backend
 * applies the same rule (timeline.effective_look) for the render cache key.
 */

export const EMPTY_LOOK = { characters: {}, stages: {} }

/** What a clip's control shows for a character (`kind` 'character', `id` its
 * character id) or its stage ('stage', the stage id): { value, inherited }. */
export function clipPick(projectLook, clipLook, kind, id) {
  const key = String(id)
  if (kind === 'stage') {
    if (clipLook && Object.hasOwn(clipLook, 'stage')) return { value: clipLook.stage, inherited: false }
    return { value: projectLook?.stages?.[key] || '', inherited: true }
  }
  const own = clipLook?.characters || {}
  if (Object.hasOwn(own, key)) return { value: own[key], inherited: false }
  return { value: projectLook?.characters?.[key] || '', inherited: true }
}

/** A clip's overrides after one pick: `value` null inherits again, '' is
 * Vanilla, anything else a skin id. Returns undefined when nothing is left. */
export function setClipPick(clipLook, kind, id, value) {
  const next = { ...(clipLook || {}) }
  if (kind === 'stage') {
    if (value == null) delete next.stage
    else next.stage = value
  } else {
    const characters = { ...(next.characters || {}) }
    if (value == null) delete characters[String(id)]
    else characters[String(id)] = value
    if (Object.keys(characters).length) next.characters = characters
    else delete next.characters
  }
  return Object.keys(next).length ? next : undefined
}

/** The project's defaults after one pick ('' or null = Vanilla). */
export function setProjectPick(projectLook, kind, id, value) {
  const field = kind === 'stage' ? 'stages' : 'characters'
  const picks = { ...(projectLook?.[field] || {}) }
  if (value) picks[String(id)] = value
  else delete picks[String(id)]
  return { ...EMPTY_LOOK, ...(projectLook || {}), [field]: picks }
}

/** How many skins a clip sets for itself. */
export function overrideCount(clipLook) {
  return Object.keys(clipLook?.characters || {}).length + (clipLook && Object.hasOwn(clipLook, 'stage') ? 1 : 0)
}
