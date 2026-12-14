import { ACTIVE } from '../../shared/jobs/jobStore.js'
import { jobOutcome } from '../../shared/jobs/jobOutcome.js'

/** Reconnect to a running render when the popup reopens. */
export function finalRenderView(jobs, starting = false, jobId = null) {
  const job = jobs.find(record => record.kind === 'combo_video_render'
    && (record.id === jobId || ACTIVE.has(record.status))) || null
  const busy = starting || (!!job && ACTIVE.has(job.status))
  const done = !busy && job?.status === 'done'
  const failed = !busy && job && !done ? jobOutcome(job)?.error : null
  return { job, busy, done, failed }
}
