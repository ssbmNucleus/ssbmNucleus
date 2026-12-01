import { useEffect, useSyncExternalStore } from 'react'
import { getEntitlement, readEntitlement, subscribeEntitlement } from './entitlement'

const unsubscribe = () => {}
const skipSubscription = () => unsubscribe

export function useEntitlement(active = true) {
  const ent = useSyncExternalStore(active ? subscribeEntitlement : skipSubscription, readEntitlement, readEntitlement)
  useEffect(() => { if (active) getEntitlement().catch(() => {}) }, [active])
  return ent
}
