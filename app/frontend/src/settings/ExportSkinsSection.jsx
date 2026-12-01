import { useState } from 'react'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { useActiveJob } from '../shared/jobs/useJobs'
import SkinExportDialog from '../vault/characters/SkinExportDialog'

export default function ExportSkinsSection({ backupBusy }) {
  const [open, setOpen] = useState(false)
  const restoring = useActiveJob('vault_restore')
  return (
    <section className="settings-section">
      <h3>Skin export</h3>
      <p className="section-description">Save selected skins to one ZIP.</p>
      <button type="button" className="backup-button" disabled={backupBusy || !!restoring} onMouseEnter={playHoverSound}
        onClick={() => { playSound('start'); setOpen(true) }}>
        Export skins
      </button>
      {open && <SkinExportDialog onClose={() => setOpen(false)} />}
    </section>
  )
}
