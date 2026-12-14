import { EXTRA_TYPES, UNIT_PARTS } from './extraTypes.generated.js'

export { EXTRA_TYPES, UNIT_PARTS }

/**
 * Check if a character has any extras available (including shared)
 * @param {string} character - Character name
 * @returns {boolean}
 */
export function hasExtras(character) {
  if (EXTRA_TYPES[character]?.some(t => !t.hidden)) {
    return true
  }
  // Check if any other character has shared extras for this character
  for (const [otherChar, extras] of Object.entries(EXTRA_TYPES)) {
    for (const extra of extras) {
      if (!extra.hidden && extra.shared && extra.sharedWith?.includes(character)) {
        return true
      }
    }
  }
  return false
}

/**
 * Get all extra types for a character, including shared extras from other characters.
 * Texture-type extras are excluded: they have no standalone card/editor (their
 * hue slider lives inside a sibling color editor, e.g. upb_texture inside
 * EffectEditorPage) and are applied via the backend /storage/textures/* routes.
 * @param {string} character - Character name
 * @returns {Array}
 */
export function getExtraTypes(character) {
  return collectExtraTypes(character).filter(t => t.type !== 'texture' && !t.hidden && !t.partOf)
}

/**
 * A move is ONE extra whose mod carries nested parts (mirrors the backend's
 * core.extra_types.UNIT_PARTS). The parts stay in EXTRA_TYPES for id lookups
 * and install logic but are edited inside the primary's page and never listed
 * on their own. Returns the part configs THIS character has (charge_flames is
 * Fox-only even though Up-B is shared with Falco).
 */
export function getUnitParts(character, typeId) {
  return (UNIT_PARTS[typeId] || []).map(id => getExtraType(character, id)).filter(Boolean)
}

/**
 * All extra types for a character including shared AND texture-type entries
 * (the unfiltered list, for id lookups).
 */
function collectExtraTypes(character) {
  // Start with the character's own extras
  const result = [...(EXTRA_TYPES[character] || [])]

  // Add shared extras from other characters
  for (const [otherChar, extras] of Object.entries(EXTRA_TYPES)) {
    if (otherChar === character) continue
    for (const extra of extras) {
      if (extra.shared && extra.sharedWith?.includes(character)) {
        // Include the shared extra (it's already configured with owner info)
        result.push(extra)
      }
    }
  }

  return result
}

/**
 * Get a specific extra type by id (including shared and texture extras)
 * @param {string} character - Character name
 * @param {string} typeId - Extra type id (e.g., 'laser')
 * @returns {Object|null}
 */
export function getExtraType(character, typeId) {
  const types = collectExtraTypes(character)
  return types.find(t => t.id === typeId) || null
}

