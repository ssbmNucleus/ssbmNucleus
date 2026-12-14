// Feature gates for surfaces that are built but not publicly released.
//
// nucleOME shipped in 0.7.0 — the flag stays as the single choke point for the
// mode cycle (App.jsx, shared/ui/modeCycle.js), the wordmark affordance (BrandWordmark.jsx), and the
// Patreon + start.gg rows in Settings (AccountSection.jsx), in case a future
// build ever needs to gate it again. Premium (Patreon) gating is a separate
// layer and is unaffected by this flag.
export const NUCLEOME_ENABLED = true

// Trailer captures film against a dev Vite server but must show the RELEASED
// surface set — unreleased tabs in public footage would advertise features
// that aren't shipping. Capture scripts set VITE_SHIP_GATES=1 on the Vite
// they spawn (the trailer repo's capture-nucleome.mjs); normal dev keeps both.
const SHIP_GATES = import.meta.env.VITE_SHIP_GATES === '1'

const AI_BUILD = import.meta.env.DEV || import.meta.env.VITE_ASSISTANT_PREVIEW === '1'
export const ASSISTANT_ENABLED = AI_BUILD && !SHIP_GATES

// Combo Video ships in production and appears in release captures.
export const COMBO_VIDEO_ENABLED =
  Object.keys(import.meta.glob('../../tracker/video/ComboVideoPage.jsx')).length > 0

// Tracker's AI tab ships with the AI runtime and appears in release captures.
// The public source drop omits CoachPage, so its glob is empty there.
export const RANDALL_ENABLED = AI_BUILD
  && Object.keys(import.meta.glob('../../randall/coach/CoachPage.jsx')).length > 0

// The build flag controls inclusion of the Play chunk. Electron also passes the
// live gate to the mode cycle, Settings, Vault imports and other Play entry points.
const PLAY_PREVIEW = import.meta.env.VITE_PLAY_PREVIEW === '1'
export const PLAY_ENABLED = (import.meta.env.DEV || PLAY_PREVIEW) && !SHIP_GATES
  && Object.keys(import.meta.glob('../../play/PlayApp.jsx')).length > 0
  && globalThis.window?.electron?.playEnabled !== false
