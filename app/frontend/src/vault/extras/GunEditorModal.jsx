import { useState, useRef } from 'react'
import { createPortal } from 'react-dom'
import { getAppContentPortalTarget } from '../../shared/ui/appContentPortal'
import { playSound } from '../../shared/audio/sounds'
import { appConfirm } from '../../shared/ui/appDialogs'
import { api } from '../../shared/transport/api'

const MODEL_FILES = /\.(dae|dat|zip)$/i
const TEXTURE_FILES = /\.(png|bmp)$/i
const canAddTextures = (file) => file && !/\.dat$/i.test(file.name)

/**
 * Import a model extra from COLLADA with its textures or the fighter DAT.
 */
export default function GunEditorModal({
  show,
  character,
  extraType,
  editingMod,
  onClose,
  onSave,
  onDelete,
}) {
  const [name, setName] = useState(editingMod?.name || '')
  const [file, setFile] = useState(null)
  const [textures, setTextures] = useState([])
  const [missingTextures, setMissingTextures] = useState([])
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState(null)
  const [dragOver, setDragOver] = useState(false)
  const fileInputRef = useRef(null)
  const textureInputRef = useRef(null)

  if (!show) return null

  const selectFiles = (files) => {
    if (saving || deleting || files.length === 0) return
    const selectedModels = files.filter((entry) => MODEL_FILES.test(entry.name))
    const images = files.filter((entry) => TEXTURE_FILES.test(entry.name))
    const [model] = selectedModels
    if (selectedModels.length > 1 || selectedModels.length + images.length !== files.length) {
      setError('Choose one .dae, .zip or .dat model. Use PNG or BMP for textures.')
      return
    }
    if (images.length && !canAddTextures(model || file)) {
      setError('Choose a .dae or .zip model to add texture files.')
      return
    }
    if (model) {
      setFile(model)
      if (!name) setName(model.name.replace(MODEL_FILES, ''))
    }
    const updated = new Map((model ? [] : textures).map((entry) => [entry.name.toLowerCase(), entry]))
    for (const image of images) updated.set(image.name.toLowerCase(), image)
    setTextures([...updated.values()])
    setMissingTextures([])
    setError(null)
  }

  const handleFileSelect = (e) => {
    selectFiles(Array.from(e.target.files))
    e.target.value = ''
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setDragOver(false)

    selectFiles(Array.from(e.dataTransfer.files))
  }

  const handleDragOver = (e) => {
    e.preventDefault()
    setDragOver(true)
  }

  const handleDragLeave = (e) => {
    e.preventDefault()
    setDragOver(false)
  }

  const handleSave = async (allowMissingTextures = false) => {
    if (!file) {
      setError('Please select a model file')
      return
    }
    if (!name.trim()) {
      setError('Please enter a name')
      return
    }

    setSaving(true)
    setError(null)

    try {
      const formData = new FormData()
      formData.append('file', file)
      formData.append('character', character)
      formData.append('extraType', extraType.id)
      formData.append('name', name.trim())
      for (const texture of textures) formData.append('textures', texture)
      if (allowMissingTextures) formData.append('allowMissingTextures', 'true')

      await api.post('/storage/models/create', formData)
      onSave?.()
      onClose()
    } catch (err) {
      if (err.data?.missingTextures?.length) {
        setMissingTextures(err.data.missingTextures)
      } else {
        setError(err.message || 'Failed to import model')
      }
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (!editingMod) return
    if (!await appConfirm(`Delete "${editingMod.name}"?`, {
      title: 'Delete Model',
      confirmText: 'Delete',
    })) return

    setDeleting(true)
    try {
      await api.post('/storage/models/delete', {
        character,
        extraType: extraType.id,
        modId: editingMod.id
      })
      onDelete?.(editingMod.id)
      onClose()
    } catch (err) {
      setError(`Delete failed: ${err.message}`)
    } finally {
      setDeleting(false)
    }
  }

  const handleClose = () => {
    playSound('back')
    onClose()
  }

  const modal = (
    <div
      className="gun-editor-overlay"
      onClick={(e) => e.target === e.currentTarget && handleClose()}
      style={{
        position: 'absolute',
        inset: 0,
        background: 'rgba(0, 0, 0, 0.8)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
        padding: 'var(--page-block-padding) var(--modal-inline-padding)',
        overflow: 'auto',
        overscrollBehavior: 'contain'
      }}
    >
      <div className="gun-editor-modal" onClick={e => e.stopPropagation()}>
        <div className="gun-editor-header">
          <h3>{editingMod ? 'Edit' : 'Import'} {extraType.name}</h3>
          <button className="gun-editor-close" onClick={handleClose}>&times;</button>
        </div>

        <div className="modal-body">
          {/* Name input */}
          <div className="form-group">
            <label>Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Enter model name"
              className="form-input"
            />
          </div>

          {/* File drop zone */}
          <div className="form-group">
            <label>Model Files</label>
            <div
              className={`file-drop-zone ${dragOver ? 'drag-over' : ''} ${file ? 'has-file' : ''}`}
              role="button"
              tabIndex={saving || deleting ? -1 : 0}
              aria-label="Choose model files"
              onClick={() => fileInputRef.current?.click()}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  fileInputRef.current?.click()
                }
              }}
              onDrop={handleDrop}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
            >
              {file ? (
                <div className="file-info">
                  <div className="file-icon">
                    {file.name.endsWith('.dae') ? (
                      <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
                        <polyline points="14 2 14 8 20 8"/>
                        <path d="M12 18v-6"/>
                        <path d="M9 15l3 3 3-3"/>
                      </svg>
                    ) : (
                      <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
                        <polyline points="14 2 14 8 20 8"/>
                        <rect x="8" y="12" width="8" height="6" rx="1"/>
                      </svg>
                    )}
                  </div>
                  <div className="file-name">{file.name}</div>
                  <div className="file-size">{(file.size / 1024).toFixed(1)} KB</div>
                </div>
              ) : (
                <div className="drop-zone-content">
                  <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
                    <polyline points="17 8 12 3 7 8"/>
                    <line x1="12" y1="3" x2="12" y2="15"/>
                  </svg>
                  <p>Drop a .dae with its textures, a .zip or a fighter .dat</p>
                  <p className="drop-zone-hint">or click to browse</p>
                </div>
              )}
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".dae,.dat,.zip,.png,.bmp"
              multiple
              disabled={saving || deleting}
              onChange={handleFileSelect}
              hidden
            />
            {canAddTextures(file) && (
              <div className="model-texture-files">
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={saving || deleting}
                  onClick={() => textureInputRef.current?.click()}
                >
                  Add Texture Files
                </button>
                {textures.length > 0 && (
                  <span>{textures.length} texture {textures.length === 1 ? 'file' : 'files'} selected</span>
                )}
                <input
                  ref={textureInputRef}
                  type="file"
                  accept=".png,.bmp"
                  multiple
                  onChange={handleFileSelect}
                  hidden
                />
              </div>
            )}
          </div>

          {!file && (
            <div className="file-type-info">
              <div className="file-type">
                <strong>.dae</strong> - COLLADA model with its PNG or BMP textures
              </div>
              <div className="file-type">
                <strong>.zip</strong> - one COLLADA model and its textures
              </div>
              <div className="file-type">
                <strong>.dat</strong> - {extraType.targetFile} containing the replacement model
              </div>
            </div>
          )}

          {/* Error message */}
          {error && (
            <div className="error-message" role="alert">{error}</div>
          )}
          {missingTextures.length > 0 && (
            <div className="error-message model-missing-textures" role="alert">
              <p>Missing texture files. Parts may appear white without them.</p>
              <ul>{missingTextures.map((texture) => <li key={texture}>{texture}</li>)}</ul>
            </div>
          )}
        </div>

        <div className="modal-footer">
          {editingMod && (
            <button className="btn-delete" onClick={handleDelete} disabled={deleting || saving}>
              {deleting ? 'Deleting...' : 'Delete'}
            </button>
          )}
          <div className="modal-footer-right">
            <button className="btn-secondary" onClick={handleClose} disabled={saving || deleting}>
              Cancel
            </button>
            <button
              className="btn-primary"
              onClick={() => handleSave(missingTextures.length > 0)}
              disabled={saving || deleting || !file}
            >
              {saving ? 'Importing...' : missingTextures.length > 0 ? 'Import Without Missing Textures' : 'Import Model'}
            </button>
          </div>
        </div>

        <style>{`
          .gun-editor-modal {
            max-width: 500px;
            width: min(100%, 500px);
            max-height: min(100%, var(--modal-max-height));
            background: #1a1a2e;
            border-radius: 12px;
            overflow: hidden;
            box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
            display: flex;
            flex-direction: column;
            margin: auto;
          }

          .gun-editor-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 20px;
            border-bottom: 1px solid #333;
          }

          .gun-editor-header h3 {
            margin: 0;
            color: #fff;
            font-size: 18px;
          }

          .gun-editor-close {
            background: none;
            border: none;
            color: #888;
            font-size: 24px;
            cursor: pointer;
            padding: 0;
            line-height: 1;
          }

          .gun-editor-close:hover {
            color: #fff;
          }

          .gun-editor-modal .modal-body {
            padding: 20px;
            overflow-y: auto;
          }

          .gun-editor-modal .form-group {
            margin-bottom: 16px;
          }

          .gun-editor-modal .form-group label {
            display: block;
            margin-bottom: 6px;
            color: #ccc;
            font-size: 13px;
          }

          .gun-editor-modal .form-input {
            width: 100%;
            padding: 10px 12px;
            background: #1a1a2e;
            border: 1px solid #333;
            border-radius: 6px;
            color: #fff;
            font-size: 14px;
          }

          .gun-editor-modal .form-input:focus {
            outline: none;
            border-color: #4a9eff;
          }

          .file-drop-zone {
            border: 2px dashed #444;
            border-radius: 8px;
            padding: 30px 20px;
            text-align: center;
            cursor: pointer;
            transition: all 0.2s ease;
            background: #1a1a2e;
          }

          .file-drop-zone:hover, .file-drop-zone:focus-visible {
            border-color: #666;
            background: #1e1e32;
          }

          .file-drop-zone.drag-over {
            border-color: #4a9eff;
            background: #1e2a3e;
          }

          .file-drop-zone.has-file {
            border-style: solid;
            border-color: #4a9eff;
            padding: 10px 12px;
          }

          .drop-zone-content svg {
            color: #666;
            margin-bottom: 12px;
          }

          .drop-zone-content p {
            margin: 0;
            color: #888;
            font-size: 14px;
          }

          .drop-zone-content .drop-zone-hint {
            font-size: 12px;
            color: #666;
            margin-top: 4px;
          }

          .file-info {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
          }

          .file-icon {
            color: #4a9eff;
          }

          .file-name {
            font-size: 14px;
            color: #fff;
            word-break: break-all;
          }

          .file-size {
            font-size: 12px;
            color: #888;
          }

          .file-type-info {
            background: #12121a;
            border-radius: 6px;
            padding: 12px;
            font-size: 12px;
            color: #888;
          }

          .file-type-info .file-type {
            margin-bottom: 6px;
          }

          .file-type-info .file-type:last-child {
            margin-bottom: 0;
          }

          .file-type-info strong {
            color: #aaa;
          }

          .error-message {
            background: #3d1f1f;
            border: 1px solid #5c2b2b;
            color: #ff8888;
            padding: 10px 12px;
            border-radius: 6px;
            font-size: 13px;
            margin-top: 12px;
          }

          .model-texture-files {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 8px 12px;
            margin-top: 10px;
            color: #ccc;
            font-size: 13px;
          }

          .model-missing-textures {
            margin-top: 0;
            padding-block: 6px;
            line-height: 1.35;
          }

          .model-missing-textures p {
            margin: 0;
          }

          .model-missing-textures ul {
            margin: 8px 0;
            padding-inline-start: 20px;
            overflow-wrap: anywhere;
            max-height: 8.25em;
            overflow-y: auto;
          }

          .modal-footer {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 20px;
            border-top: 1px solid #333;
          }

          .modal-footer-right {
            display: flex;
            flex-wrap: wrap;
            justify-content: flex-end;
            gap: 10px;
            margin-left: auto;
          }

          .btn-delete {
            padding: 10px 20px;
            border-radius: 6px;
            font-size: 14px;
            cursor: pointer;
            transition: all 0.2s ease;
            background: #5c2b2b;
            border: 1px solid #7a3a3a;
            color: #ff8888;
          }

          .btn-delete:hover:not(:disabled) {
            background: #6e3535;
          }

          .btn-delete:disabled {
            opacity: 0.5;
            cursor: not-allowed;
          }

          .btn-secondary, .btn-primary {
            padding: 10px 20px;
            border-radius: 6px;
            font-size: 14px;
            cursor: pointer;
            transition: all 0.2s ease;
          }

          .btn-secondary {
            background: #2a2a3e;
            border: 1px solid #444;
            color: #ccc;
          }

          .btn-secondary:hover:not(:disabled) {
            background: #333348;
          }

          .btn-primary {
            background: #4a9eff;
            border: none;
            color: #fff;
          }

          .btn-primary:hover:not(:disabled) {
            background: #5aafff;
          }

          .btn-primary:disabled, .btn-secondary:disabled {
            opacity: 0.5;
            cursor: not-allowed;
          }
        `}</style>
      </div>
    </div>
  )

  const portalTarget = getAppContentPortalTarget()
  return portalTarget ? createPortal(modal, portalTarget) : modal
}
