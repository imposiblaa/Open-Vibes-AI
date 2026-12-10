<script lang="ts">
  import * as THREE from 'three'
  import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
  import { api, fmt, type BarDetail, type Evaluation, type Modes3D, type Project } from '../lib/api'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()

  let bar = $state<BarDetail | null>(null)
  let ev = $state<Evaluation | null>(null)
  let m3 = $state<Modes3D | null>(null)
  let source = $state<'3d' | '1d'>('1d')
  let loading3d = $state(false)
  let sel = $state(0)
  let amp = $state(1)
  let slow = $state(true)
  let host: HTMLDivElement | undefined = $state()

  api.bar(note).then(async (b) => {
    bar = b
    ev = await api.evaluate(note, b.profile, true)
    if (b.design) load3d()
  })

  async function load3d() {
    loading3d = true
    try { m3 = await api.modes3d(note); source = '3d'; sel = 0 } finally { loading3d = false }
  }

  const label = (fam: string, i: number) =>
    fam === 'bending' ? (i < 3 ? `partial ${i + 1}` : `bending ${i + 1}`) : `${fam} ${i + 1}`

  // one list for whichever source is showing
  const modes = $derived.by(() => {
    if (source === '3d' && m3) return m3.modes.map((m, k) => ({ key: k, family: m.family, i: m.index, freq: m.freq, label: label(m.family, m.index) }))
    if (!ev?.family_shapes) return []
    const out: { key: number; family: string; i: number; freq: number; label: string }[] = []
    for (const [fam, list] of Object.entries(ev.family_shapes))
      list.forEach((m, i) => out.push({ key: out.length, family: fam, i, freq: m.freq, label: label(fam, i) }))
    return out.sort((a, b) => a.freq - b.freq)
  })
  const current = $derived(modes.find((m) => m.key === sel) ?? modes[0])

  $effect(() => {
    if (!host || !bar || !(source === '3d' ? m3 : ev)) return
    const B = bar, L = B.length, H = B.thickness, b = B.width
    const width = host.clientWidth, height = 460
    const renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(window.devicePixelRatio)
    renderer.setSize(width, height)
    renderer.setClearColor(0xf3f5f7)
    host.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(35, width / height, 1, 5000)
    camera.position.set(L * 0.35, -L * 0.9, L * 0.5)
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.update()
    scene.add(new THREE.AmbientLight(0xffffff, 0.55))
    const sun = new THREE.DirectionalLight(0xffffff, 1.2); sun.position.set(L, -L, 2 * L); scene.add(sun)
    const fill = new THREE.DirectionalLight(0xffffff, 0.4); fill.position.set(-L, L, -L); scene.add(fill)

    // base geometry: CalculiX's outer surface, or a box swept along the 1D profile
    const base: number[] = []
    const idx: number[] = []
    let xsOf: number[] = []   // for 1D: station index of each vertex
    if (source === '3d' && m3) {
      for (let v = 0; v < m3.vertices.length; v += 3)
        base.push(m3.vertices[v] - L / 2, m3.vertices[v + 1] - b / 2, m3.vertices[v + 2] - H / 2)
      for (let q = 0; q < m3.quads.length; q += 4) {
        const [a, c, d, e] = m3.quads.slice(q, q + 4)
        idx.push(a, c, d, a, d, e)
      }
    } else if (ev) {
      const n = ev.x.length
      for (let k = 0; k < n; k++) {
        const zb = H - ev.h[k]
        for (const [y, z] of [[-b / 2, H], [b / 2, H], [b / 2, zb], [-b / 2, zb]]) { base.push(ev.x[k] - L / 2, y, z - H / 2); xsOf.push(k) }
      }
      for (let k = 0; k < n - 1; k++) for (let s = 0; s < 4; s++) {
        const a = 4 * k + s, c = 4 * k + ((s + 1) % 4)
        idx.push(a, a + 4, c, c, a + 4, c + 4)
      }
      for (const k of [0, n - 1]) { const o = 4 * k; k === 0 ? idx.push(o, o + 1, o + 2, o, o + 2, o + 3) : idx.push(o, o + 2, o + 1, o, o + 3, o + 2) }
    }
    const geo = new THREE.BufferGeometry()
    const pos = new Float32Array(base)
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3))
    geo.setIndex(idx)
    geo.computeVertexNormals()
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xb9c6cf, metalness: 0.55, roughness: 0.35, side: THREE.DoubleSide }))
    scene.add(mesh)
    const wire = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x33414a, wireframe: true, transparent: true, opacity: 0.12 }))
    scene.add(wire)

    let raf = 0
    const t0 = performance.now()
    const tick = () => {
      const m = current
      const t = (performance.now() - t0) / 1000
      const scale = amp * L * 0.06 * Math.sin(2 * Math.PI * (slow ? 0.6 : 2.0) * t)
      const nv = base.length / 3
      if (source === '3d' && m3 && m) {
        const u = m3.modes[m.key].u
        for (let v = 0; v < 3 * nv; v++) pos[v] = base[v] + u[v] * scale
      } else if (ev && m) {
        const shape = ev.family_shapes?.[m.family]?.[m.i]?.shape
        for (let v = 0; v < nv; v++) {
          const s = shape ? shape[xsOf[v]] : 0, y0 = base[3 * v + 1], z0 = base[3 * v + 2]
          let dy = 0, dz = 0
          if (m.family === 'bending') dz = s * scale
          else if (m.family === 'lateral') dy = s * scale
          else if (m.family === 'torsion') { const th = (s * scale) / (b / 2); dz = y0 * th; dy = -z0 * th }
          pos[3 * v] = base[3 * v]; pos[3 * v + 1] = y0 + dy; pos[3 * v + 2] = z0 + dz
        }
      }
      geo.attributes.position.needsUpdate = true
      geo.computeVertexNormals()
      renderer.render(scene, camera)
      raf = requestAnimationFrame(tick)
    }
    tick()
    return () => { cancelAnimationFrame(raf); renderer.dispose(); host?.removeChild(renderer.domElement) }
  })
</script>

{#if bar}
<div class="stack">
  <div class="row">
    <NotePicker {project} {note} />
    <h2>Modes: {note}</h2>
    <div class="row seg">
      <button class:primary={source === '3d'} disabled={!bar.design || loading3d} onclick={() => (m3 ? (source = '3d', sel = 0) : load3d())}
        title={bar.design ? '' : 'design this bar first'}>{loading3d ? 'solving in CalculiX…' : '3D (CalculiX)'}</button>
      <button class:primary={source === '1d'} onclick={() => { source = '1d'; sel = 0 }}>1D model (live)</button>
    </div>
    <span class="grow"></span>
    <label class="row small">size <input type="range" min="0.2" max="3" step="0.1" bind:value={amp} style="width:120px" /></label>
    <label class="row small"><input type="checkbox" bind:checked={slow} /> slow motion</label>
  </div>
  <div class="layout">
    <div class="panel" style="padding:0">
      <table>
        <thead><tr><th>Mode</th><th class="num">Hz</th><th>family</th></tr></thead>
        <tbody>
          {#each modes as m}
            <tr class="clickable" class:sel={current?.key === m.key} onclick={() => (sel = m.key)}>
              <td>{m.label}</td>
              <td class="num mono">{fmt.hz(m.freq)}</td>
              <td class="small muted">{m.family === 'bending' ? 'up and down' : m.family === 'torsion' ? 'twisting' : m.family === 'lateral' ? 'side to side' : m.family}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <div class="small muted" style="padding:8px">
        {source === '3d' ? 'Shapes and frequencies from the full 3D CalculiX model of the saved design.' : 'Fast 1D model of the current shape (bending values include the last 3D correction).'}
      </div>
    </div>
    <div class="panel" style="padding:0; overflow:hidden">
      {#key source}<div bind:this={host}></div>{/key}
      <div class="small muted" style="padding:8px">Drag to rotate, scroll to zoom. Motion is exaggerated.</div>
    </div>
  </div>
</div>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 320px 1fr; gap: 16px; }
  tr.sel td { background: var(--accent-soft); }
  .seg { gap: 4px; }
</style>
