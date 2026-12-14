import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { fetchPathTable, pathRequest } from './camera'

/** Each path clip's camera on every frame of its trim, from the backend's camera_path.table (the table the real
 * render plays), asked again when its keyframes or trim change. A clip keeps its last table until the new one
 * arrives, so an edit never flashes the preview's own camera. -> clip id -> {key, first, cameras} */
export function useCameraPaths(entries) {
  const [tables, setTables] = useState({})
  const latest = useRef({})
  const asked = JSON.stringify(entries.map((entry) => [entry.id, pathRequest(entry)]).filter(([, key]) => key))

  useEffect(() => {
    const wanted = JSON.parse(asked)
    const ids = new Set(wanted.map(([id]) => id))
    if (Object.keys(latest.current).some((id) => !ids.has(id))) {
      latest.current = Object.fromEntries(Object.entries(latest.current).filter(([id]) => ids.has(id)))
      setTables(latest.current)
    }
    const controller = new AbortController()
    const timer = setTimeout(() => {
      for (const [id, key] of wanted) {
        if (latest.current[id]?.key === key) continue
        fetchPathTable(api, key, { signal: controller.signal }).then((table) => {
          latest.current = { ...latest.current, [id]: table }
          setTables(latest.current)
        }).catch(() => {})
      }
    }, 30)
    return () => { clearTimeout(timer); controller.abort() }
  }, [asked])

  return tables
}
