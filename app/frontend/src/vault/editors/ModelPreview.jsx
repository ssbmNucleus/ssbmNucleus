import { useEffect, useRef, useState } from 'react'
import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'

// The native paint stream can't move individual meshes. Use its HSDRaw export
// for direct manipulation, then review the saved costume in the native viewer.
function makeMesh(part, images, render) {
  let map = null
  if (images[part.image]) {
    map = new T.TextureLoader().load('data:image/png;base64,' + images[part.image], render)
    map.colorSpace = T.SRGBColorSpace
    const wrap = [T.ClampToEdgeWrapping, T.RepeatWrapping, T.MirroredRepeatWrapping]
    map.wrapS = wrap[part.wrap[0]]
    map.wrapT = wrap[part.wrap[1]]
    map.repeat.set(part.wrap[0] === 2 ? 2 : 1, part.wrap[1] === 2 ? 2 : 1)
  }
  const geometry = new T.BufferGeometry()
  geometry.setAttribute('position', new T.Float32BufferAttribute(part.positions, 3))
  if (part.normals.length) geometry.setAttribute('normal', new T.Float32BufferAttribute(part.normals, 3))
  else geometry.computeVertexNormals()
  if (part.uv.length) geometry.setAttribute('uv', new T.Float32BufferAttribute(part.uv, 2))
  geometry.computeBoundingBox()
  const center = geometry.boundingBox.getCenter(new T.Vector3())
  geometry.center()
  const material = new T.MeshLambertMaterial({
    map, side: T.DoubleSide, alphaTest: .35,
  })
  const mesh = new T.Mesh(geometry, material)
  mesh.userData = { center, index: part.index }
  mesh.position.copy(center)
  return mesh
}

function disposeMesh(mesh) {
  mesh.geometry.dispose()
  mesh.material.map?.dispose()
  mesh.material.dispose()
}

export default function ModelPreview({ base, donor, edits, selected, onSelect, highlight }) {
  const host = useRef(null)
  const view = useRef(null)
  const [unavailable, setUnavailable] = useState(false)
  useEffect(() => {
    const el = host.current
    let renderer
    try {
      renderer = new T.WebGLRenderer({ antialias: true, alpha: true })
    } catch {
      setUnavailable(true)
      return
    }
    const canvas = renderer.domElement
    el.append(canvas)
    const scene = new T.Scene()
    const camera = new T.PerspectiveCamera(32, 1, .1, 500)
    const controls = new OrbitControls(camera, canvas)
    let disposed = false
    const render = () => { if (!disposed) renderer.render(scene, camera) }
    const meshes = base.parts.map(part => makeMesh(part, base.images, render))
    const group = new T.Group()
    group.add(...meshes)
    const bounds = new T.Box3()
    meshes.forEach((mesh, i) => { if (!base.parts[i].variant) bounds.expandByObject(mesh) })
    const size = bounds.getSize(new T.Vector3())
    const light = new T.DirectionalLight(0xfff4e5, 1.8)
    light.position.set(4, 10, 8)
    scene.add(group, light, new T.HemisphereLight(0xffffff, 0xc2d4ff, 2))
    const resize = () => {
      const { clientWidth: w, clientHeight: h } = el
      if (!w || !h) return
      renderer.setSize(w, h)
      camera.aspect = w / h
      camera.updateProjectionMatrix()
      bounds.getCenter(controls.target)
      const distance = 2.05 * Math.max(size.x / camera.aspect, size.y)
      camera.position.set(.33, .085, 1).multiplyScalar(distance).add(controls.target)
      controls.update()
      render()
    }
    const observer = new ResizeObserver(resize)
    observer.observe(el)
    controls.addEventListener('change', render)
    let start
    const pick = event => {
      if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4) return
      const r = canvas.getBoundingClientRect()
      const ray = new T.Raycaster()
      ray.setFromCamera({ x: 2 * (event.clientX-r.left)/r.width - 1, y: 1 - 2*(event.clientY-r.top)/r.height }, camera)
      const hit = ray.intersectObjects(group.children.filter(m => m.visible))[0]
      if (hit) onSelect(hit.object.userData.index)
    }
    canvas.onpointerdown = e => { start = { x: e.clientX, y: e.clientY } }
    canvas.onpointerup = pick
    view.current = { group, meshes, render, resize }
    return () => {
      disposed = true
      view.current = null
      observer.disconnect()
      controls.dispose()
      meshes.forEach(disposeMesh)
      renderer.dispose()
      canvas.remove()
    }
  }, [base, onSelect])

  useEffect(() => {
    if (!view.current) return
    const { group, render } = view.current
    const swaps = donor?.parts.map(part => makeMesh(part, donor.images, render)) || []
    for (const mesh of swaps) {
      mesh.visible = false
      group.add(mesh)
    }
    view.current.swaps = swaps
    return () => swaps.forEach(mesh => {
      group.remove(mesh)
      disposeMesh(mesh)
    })
  }, [base, donor])

  useEffect(() => {
    if (!view.current) return
    const { meshes, swaps, render } = view.current
    for (const mesh of meshes) {
      const { index } = mesh.userData
      const edit = edits[index]
      const active = (edit?.swap && swaps[index]) || mesh
      mesh.visible = false
      if (swaps[index]) swaps[index].visible = false
      active.visible = !edit?.hidden && (!base.parts[index].variant || index === selected)
      active.position.copy(active.userData.center).add(new T.Vector3(...(edit?.move || [0,0,0])))
      active.scale.setScalar(edit?.scale ?? 1)
      active.material.emissive.setHex(highlight && index === selected ? 0x007680 : 0)
    }
    render()
  }, [base, donor, edits, selected, highlight])

  if (unavailable) return <div className="viewer-placeholder" role="alert">
    The 3D preview requires WebGL 2. You can still select parts from the list.
  </div>
  return <div ref={host} className="model-preview">
    <button onClick={() => view.current.resize()}>Reset view</button>
    <span>Click a part to select · Drag to orbit · Scroll to zoom</span>
  </div>
}
