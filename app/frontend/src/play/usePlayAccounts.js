/**
 * usePlayAccounts - the Slippi accounts Play remembers and the one games sign in with
 * (play/accounts.py, /api/play/accounts*).
 *
 *   const accounts = usePlayAccounts(visible, running)
 *
 * data        the newest answer ({ active, accounts, chosen, busy, busyReason }), or null before one
 * working     a switch, a removal or a check is under way
 * error       a refused request in plain words (a game is running), cleared on the next try
 * checked     the line "Check again" last answered (playAccounts.checkResult), or null
 * choose(id)  make a remembered account the one games sign in with; resolves to whether it worked
 * forget(account)  after a confirmation, delete Play's copy of a remembered account
 * check()     look again for a new account in the Slippi Launcher's file
 *
 * The list is read each time the page shows and each time a game starts or ends (`running` changes),
 * so the page never offers a switch the backend would refuse. Only names and connect codes come back.
 */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../shared/transport/api'
import { playSound } from '../shared/audio/sounds'
import { appConfirm } from '../shared/ui/appDialogs'
import { checkResult, forgetQuestion } from './playAccounts'

const BASE = '/api/play/accounts'
const NONE = { active: null, accounts: [], chosen: false, busy: false, busyReason: null }

export function usePlayAccounts(visible, running) {
  const [data, setData] = useState(null)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState(null)
  const [checked, setChecked] = useState(null)

  useEffect(() => {
    if (!visible) return undefined
    let live = true
    api.get(BASE)
      .then((answer) => { if (live) setData(answer) })
      .catch(() => { if (live) setData((current) => current || NONE) })
    return () => { live = false }
  }, [visible, running])

  const act = useCallback(async (work, fallback) => {
    setError(null)
    setWorking(true)
    try {
      await work()
      return true
    } catch (err) {
      playSound('back')
      setError(err.message || fallback)
      return false
    } finally {
      setWorking(false)
    }
  }, [])

  const choose = useCallback((id) => act(async () => {
    setChecked(null)
    setData(await api.post(`${BASE}/active`, { id }))
    playSound('boop')
  }, 'The account could not be switched.'), [act])

  const forget = useCallback((account) => act(async () => {
    const yes = await appConfirm(forgetQuestion(account), { title: 'Forget account', confirmText: 'Forget' })
    if (!yes) return
    setChecked(null)
    setData(await api.delete(`${BASE}/${encodeURIComponent(account.id)}`))
    playSound('back')
  }, 'The account could not be forgotten.'), [act])

  const check = useCallback(() => act(async () => {
    const answer = await api.post(`${BASE}/check`, {})
    setChecked(checkResult(data, answer))
    setData(answer)
  }, 'Nucleus could not look for a new account.'), [act, data])

  const clearNotes = useCallback(() => { setError(null); setChecked(null) }, [])

  return { data, working, error, checked, choose, forget, check, clearNotes }
}
