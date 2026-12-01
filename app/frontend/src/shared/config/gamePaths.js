import { useSyncExternalStore } from 'react'
import { api } from '../transport/api'

const settings = {
  iso: { key: 'vanilla_iso_path', url: '/settings/vanilla-iso', field: 'isoPath' },
  slippi: { key: 'slippi_dolphin_path', url: '/settings/slippi-path', field: 'slippiPath' },
}
const saved = new Map()
const ready = new Map()
const pending = new Map()
const initialized = new Set()
export const GAME_PATHS_EVENT = 'nucleus:game-paths-changed'

function legacyPath(kind) {
  try { return localStorage.getItem(settings[kind].key) } catch { return null }
}

function readPath(kind) {
  return saved.get(kind)?.path || ''
}

export const readIsoPath = () => readPath('iso')
export const readSlippiPath = () => readPath('slippi')

// The empty record also remembers an explicit clear, including across restarts.
export const isoWasCleared = () => saved.has('iso')
  ? saved.get('iso').configured && !readIsoPath() : legacyPath('iso') === ''

function publish(kind, record) {
  const previous = readPath(kind)
  saved.set(kind, record)
  if (previous !== readPath(kind)) window.dispatchEvent(new Event(GAME_PATHS_EVENT))
}

function write(kind, path) {
  const { url, field } = settings[kind]
  return path ? api.post(url, { [field]: path }) : api.delete(url)
}

// Keep refreshes and writes in order so a delayed read cannot undo a local save.
function enqueue(kind, operation) {
  const request = (pending.get(kind) || Promise.resolve()).catch(() => {}).then(operation)
  pending.set(kind, request)
  const finish = () => { if (pending.get(kind) === request) pending.delete(kind) }
  request.then(finish, finish)
  return request
}

function loadPath(kind, refresh = false) {
  if (!refresh && ready.has(kind)) return ready.get(kind)
  const request = enqueue(kind, async () => {
    const { url } = settings[kind]
    const legacy = !initialized.has(kind) && legacyPath(kind)
    const record = legacy ? await api.post(url, { legacyPath: legacy }) : await api.get(url)
    initialized.add(kind)
    publish(kind, record)
  })
  ready.set(kind, request)
  request.catch(() => { if (ready.get(kind) === request) ready.delete(kind) })
  return request
}

export const loadGamePaths = () => Promise.all([loadPath('iso'), loadPath('slippi')])

export function watchGamePaths() {
  const refresh = () => Promise.all([loadPath('iso', true), loadPath('slippi', true)]).catch(() => {})
  window.addEventListener('focus', refresh)
  loadGamePaths().catch(() => {})
  return () => window.removeEventListener('focus', refresh)
}

export function saveGamePath(kind, path, { onlyIfUnset = false, expectedPath } = {}) {
  const initial = loadPath(kind)
  return enqueue(kind, async () => {
    try {
      await initial
    } catch (error) {
      // Explicit choices still need to work if the old setting could not be imported.
      if (onlyIfUnset || expectedPath !== undefined) throw error
    }
    if (onlyIfUnset && saved.get(kind)?.configured) return null
    if (expectedPath !== undefined && readPath(kind) !== expectedPath) return null
    const result = await write(kind, path)
    if (!path || result.valid === true) {
      publish(kind, { ...saved.get(kind), path: path ? result.path ?? path : '', configured: true })
    }
    return result
  })
}

export async function restoreAlternateGamePath(kind) {
  const path = saved.get(kind)?.alternatePath
  if (!path || path === readPath(kind)) return false
  const result = await saveGamePath(kind, path).catch(() => null)
  return result?.valid === true
}

function subscribe(listener) {
  window.addEventListener(GAME_PATHS_EVENT, listener)
  return () => window.removeEventListener(GAME_PATHS_EVENT, listener)
}

export function useGamePath(kind) {
  const read = kind === 'iso' ? readIsoPath : readSlippiPath
  return useSyncExternalStore(subscribe, read, read)
}
