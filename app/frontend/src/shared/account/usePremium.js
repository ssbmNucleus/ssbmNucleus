import { useEffect, useState } from 'react'
import { useEntitlement } from './useEntitlement'
import { isCloudPaid, cloudPledgeKnown } from './cloudPlan'

// Premium = paid access to the cloud's paid half (the phone app and
// whole-library sync): any paid Patreon tier, keyed by the stored Patreon app
// token, completely independent of the Nucleus account. NOT ai-entitlement's
// `active`, which also covers AI-only access (grants, the free pot) and drops
// to false for payers while AI is paused (see cloudPlan.js). The free surfaces
// (Replays, Combos, start.gg) never call this. The shared entitlement updates when the user links or returns from Patreon.

// ── dev-only tier override ──
// The header's debug chip (DEV builds only) can force premium on/off so both
// tiers are previewable without touching a real Patreon pledge. Production
// builds ignore the key entirely.
const DEBUG_KEY = 'nucleus.debug.premium'
export const DEBUG_PREMIUM_EVENT = 'nucleus:debug-premium'

export function getPremiumOverride() {
  if (!import.meta.env.DEV) return null
  try {
    const v = localStorage.getItem(DEBUG_KEY)
    return v === 'on' ? true : v === 'off' ? false : null
  } catch {
    return null
  }
}

export function setPremiumOverride(value) { // true | false | null (= real tier)
  try {
    if (value == null) localStorage.removeItem(DEBUG_KEY)
    else localStorage.setItem(DEBUG_KEY, value ? 'on' : 'off')
  } catch { /* storage unavailable */ }
  window.dispatchEvent(new Event(DEBUG_PREMIUM_EVENT))
}

// `failed`: the answer says nothing about the pledge (the check errored, or AI
// is paused and the answer dropped it), so `premium` is a guess, not an
// answer. Anything that persists the pledge (the Cloud card's mirror to the
// backend autorun) must not store that guess.
// `ent` is the raw ai-entitlement answer (undefined until it lands) for callers
// that need more than yes/no (cloudPlan).
export function usePremium(active = true) {
  const ent = useEntitlement(active)
  const [override, setOverride] = useState(getPremiumOverride)

  useEffect(() => {
    if (!active) return
    const onDebug = () => setOverride(getPremiumOverride())
    onDebug()
    window.addEventListener(DEBUG_PREMIUM_EVENT, onDebug)
    return () => window.removeEventListener(DEBUG_PREMIUM_EVENT, onDebug)
  }, [active])

  if (override != null) return { premium: override, loading: false, failed: false, overridden: override, ent }
  return { premium: isCloudPaid(ent), loading: ent === undefined, failed: !cloudPledgeKnown(ent), ent }
}
