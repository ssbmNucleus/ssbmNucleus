import { playSound } from '../shared/audio/sounds'
import HexagonLoader from '../shared/ui/HexagonLoader'
import PosePicker from './PosePicker'
import { DEFAULT_POSE_LABEL } from './posePickerModel.js'
import './EditModal.css'

const CSP_ASPECT = 136 / 188

const Icon = {
  retake: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline>
      <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path>
    </svg>
  ),
  pose: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="4.5" r="2.5"></circle>
      <path d="M12 7v7M12 14l-4 7M12 14l4 7M5 6l7 4 7-5"></path>
    </svg>
  ),
}

export default function PortraitRetake({
  costume, cspSrc, onRetakeCsp, onNewPose, onConfirmGeneratedCsp,
  onDiscardGeneratedCsp, pendingGeneratedCsp, generatingCsp,
  posesOpen, setPosesOpen, anyBusy, onExport, exportIcon,
  onOpenCspManager, managerIcon, locked, alwaysShowActions = false,
}) {
  return (
    <div className={`edit-modal-csp-container${alwaysShowActions ? ' edit-modal-csp-container--show-actions' : ''}`} style={{ '--panel-aspect': CSP_ASPECT }}>
      {pendingGeneratedCsp ? (
        /* Fresh render wipes in over the current portrait (key
           restarts the sweep for each new retake) */
        <div className="edit-modal-reveal" key={pendingGeneratedCsp.dataUri}>
          {cspSrc && (
            <img src={cspSrc} alt="Current portrait"
              className="edit-modal-csp-image edit-modal-csp-image--cover edit-modal-reveal-old"
              onError={(e) => e.target.style.display = 'none'} />
          )}
          <img src={pendingGeneratedCsp.dataUri} alt="Retaken portrait preview"
            className="edit-modal-csp-image edit-modal-csp-image--cover edit-modal-reveal-new" />
          <div className="edit-modal-reveal-edge" aria-hidden="true"></div>
        </div>
      ) : cspSrc ? (
        <img src={cspSrc} alt="CSP"
          className="edit-modal-csp-image edit-modal-csp-image--cover"
          onError={(e) => e.target.style.display = 'none'} />
      ) : (
        <div className="edit-modal-csp-placeholder"><span>{(costume.color || '?')[0]}</span></div>
      )}
      {/* Retaken portrait: confirm ON the hero so nothing reflows */}
      {pendingGeneratedCsp && !generatingCsp && (
        <div className="edit-modal-csp-confirm-overlay">
          {'pose' in pendingGeneratedCsp && (
            <span className="edit-modal-csp-confirm-pose">
              {pendingGeneratedCsp.pose || DEFAULT_POSE_LABEL}
            </span>
          )}
          <div className="edit-modal-stock-confirm-actions">
            <button className="edit-modal-stock-confirm-btn edit-modal-stock-confirm-btn--yes"
              onClick={onConfirmGeneratedCsp}
              title="Replace the portrait with this fresh render">✓ Use it</button>
            <button className="edit-modal-stock-confirm-btn"
              onClick={onDiscardGeneratedCsp}
              title="Keep the current portrait">✗ Discard</button>
          </div>
        </div>
      )}
      {onExport && !pendingGeneratedCsp && !generatingCsp && cspSrc && (
        <div className="edit-modal-hover-actions edit-modal-hover-actions--top">
          <button className="edit-modal-image-edit-btn"
            onClick={onExport}
            title="Save this portrait out as an image file">
            {exportIcon}<span>Export CSP</span>
          </button>
        </div>
      )}
      {!pendingGeneratedCsp && !generatingCsp && !posesOpen && (
        <div className="edit-modal-hover-actions">
          {onOpenCspManager && (
            <button className="edit-modal-image-edit-btn" onClick={() => onOpenCspManager(costume)} disabled={locked}
              title="Pick the active portrait, add or remove alternates, replace the original">
              {managerIcon}<span>Portraits</span>
            </button>
          )}
          {onRetakeCsp && (
            <button className="edit-modal-image-edit-btn" onClick={() => { playSound('boop'); setPosesOpen(true) }} disabled={anyBusy}
              title="Take the portrait with another pose (you confirm before it replaces anything)">
              {Icon.pose}<span>Pose</span>
            </button>
          )}
          {onRetakeCsp && (
            <button className="edit-modal-image-edit-btn" onClick={() => onRetakeCsp()} disabled={anyBusy}
              title="Re-render the portrait from this costume with its active pose (you confirm before it replaces anything)">
              {Icon.retake}<span>Retake CSP</span>
            </button>
          )}
        </div>
      )}
      {/* Pose list, in the buttons' place: a pick renders the preview above */}
      {posesOpen && !pendingGeneratedCsp && !generatingCsp && onRetakeCsp && (
        <PosePicker character={costume.character} costume={costume}
          onPick={(pose) => { setPosesOpen(false); onRetakeCsp(pose) }}
          onNew={onNewPose ? () => { setPosesOpen(false); onNewPose(costume) } : null}
          onClose={() => setPosesOpen(false)} />
      )}
      {generatingCsp && (
        <div className="edit-modal-csp-rendering-overlay">
          <HexagonLoader size={72} label="Rendering" />
          <span>Rendering portrait…</span>
        </div>
      )}
    </div>
  )
}
