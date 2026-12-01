/**
 * usePlayCrashReport - sending a game's crash to the developer from its card (play/crash_report.py).
 *
 *   const crash = usePlayCrashReport()
 *   crash.byJob[jobId]     { status: 'checking' | 'working' | 'sent' | 'error', error } once asked
 *   crash.send(jobId)      ask what would be sent, show it, and send only on the user's Send
 *
 * Nothing is sent without the confirmation: the first click only reads the list (GET), and the POST
 * follows the dialog's Send. A crash is one ended play_launch job, so a new crash has a new id and
 * its button is enabled again; one already sent says so (the backend answers `sent` for its id).
 */
import { useCallback, useState } from 'react'
import { api } from '../shared/transport/api'
import { playSound } from '../shared/audio/sounds'
import { appConfirm } from '../shared/ui/appDialogs'
import { crashReportSummary, crashSendError } from './playCards'

export function usePlayCrashReport() {
  const [byJob, setByJob] = useState({})
  const set = (jobId, record) => setByJob((current) => ({ ...current, [jobId]: record }))

  const send = useCallback(async (jobId) => {
    if (!jobId) return
    const path = `/api/play/crash-report/${encodeURIComponent(jobId)}`
    set(jobId, { status: 'checking', error: null })
    try {
      const appVersion = await window.electron?.getAppVersion?.().catch(() => null)
      const preview = await api.get(path, { query: appVersion ? { appVersion } : undefined })
      if (preview.sent) {
        set(jobId, { status: 'sent', error: null })
        return
      }
      const yes = await appConfirm(crashReportSummary(preview), {
        title: 'Send crash report', confirmText: 'Send', cancelText: 'Cancel', confirmStyle: 'primary',
      })
      if (!yes) {
        set(jobId, undefined)
        return
      }
      set(jobId, { status: 'working', error: null })
      await api.post(path, { appVersion: appVersion || undefined })
      playSound('start')
      set(jobId, { status: 'sent', error: null })
    } catch (err) {
      playSound('back')
      set(jobId, { status: 'error', error: crashSendError(err) })
    }
  }, [])

  return { byJob, send }
}
