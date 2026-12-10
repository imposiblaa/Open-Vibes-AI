<script lang="ts">
  import * as THREE from 'three'
  import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
  import { api, fmt, type BarDetail, type Evaluation, type Project } from '../lib/api'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()

  let bar = $state<BarDetail | null>(null)
  let ev = $state<Evaluation | null>(null)
  let sel = $state<{ family: string; i: number }>({ family: 'bending', i: 0 })
  let amp = $state(1)
  let slow = $state(true)
  let host: HTMLDivElement | undefined = $state()

  api.bar(note).then(async (b) => {
    bar = b
    ev = await api.evaluate(note, b.profile, true)
  })

  const modes = $derived.by(() => {
    if (!ev?.family_shapes) return []
    const out: { family: string; i: number; freq: number; label: string; freq3d?: number }[] = []
    const others3d: { family: string; index: number; freq: number }[] = bar?.design?.other_modes ?? []
    for (const [fam, list] of Object.entries(ev.family_shapes)) {
      list.forEach((m, i) => {
        const label = fam === 'bending' ? (i < 3 ? `partial ${i + 1}` : `bending ${i + 1}`) : `${fam} ${i + 1}`
        const f3 = fam === 'bending' ? (bar?.design && i < bar.design.freqs.length ? bar.design.freqs[i] : undefined)
          : others3d.find((o) => o.family === fam && o.index === i)?.freq
        out.push({ family: fam, i, freq: m.freq, label, freq3d: f3 })
      })
    }
    return out.sort((a, b) => (a.freq3d ?? a.freq) - (b.freq3d ?? b.freq))
  })

  // ---- three.js scene, rebuilt when the bar loads; animated every frame
  $effect(() => {
    if (!host || !ev || !bar) return
    const E = ev, B = bar
    const width = host.clientWidth, height = 460
    const renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(window.devicePixelRatio)
    renderer.setSize(width, height)
    renderer.setClearColor(0xf3f5f7)
    host.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(35, width / height, 1, 5000)
    const L = B.length
    camera.position.set(L * 0.35, -L * 0.9, L * 0.5)
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.set(0, 0, 0)
    controls.update()
    scene.add(new THREE.AmbientLight(0xffffff, 0.55))
    const sun = new THREE.DirectionalLight(0xffffff, 1.2)
    sun.position.set(L, -L, 2 * L)
    scene.add(sun)
    const fill = new THREE.DirectionalLight(0xffffff, 0.4)
    fill.position.set(-L, L, -L)
    scene.add(fill)

    // geometry: a ring of 4 corners per station along the bar (top face at z = H)
    const xs = E.x, n = xs.length, H = B.thickness, b = B.width
    const base: number[] = [] // x, y, z per vertex
    for (let k = 0; k < n; k++) {
      const zb = H - E.h[k]
      for (const [y, z] of [[-b / 2, H], [b / 2, H], [b / 2, zb], [-b / 2, zb]]) base.push(xs[k] - L / 2, y, z - H / 2)
    }
    const idx: number[] = []
    for (let k = 0; k < n - 1; k++) for (let s = 0; s < 4; s++) {
      const a = 4 * k + s, c = 4 * k + ((s + 1) % 4), a2 = a + 4, c2 = c + 4
      idx.push(a, a2, c, c, a2, c2)
    }
    for (const k of [0, n - 1]) { const o = 4 * k; k === 0 ? idx.push(o, o + 1, o + 2, o, o + 2, o + 3) : idx.push(o, o + 2, o + 1, o, o + 3, o + 2) }
    const geo = new THREE.BufferGeometry()
    const pos = new Float32Array(base)
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3))
    geo.setIndex(idx)
    geo.computeVertexNormals()
    const mat = new THREE.MeshStandardMaterial({ color: 0xb9c6cf, metalness: 0.55, roughness: 0.35, side: THREE.DoubleSide })
    const mesh = new THREE.Mesh(geo, mat)
    scene.add(mesh)
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 30), new THREE.LineBasicMaterial({ color: 0x55636e }))
    scene.add(edges)
    const ghost = new THREE.Mesh(geo.clone(), new THREE.MeshBasicMaterial({ color: 0x2a6f9e, wireframe: true, transparent: true, opacity: 0.12 }))
    scene.add(ghost)

    let raf = 0
    const t0 = performance.now()
    const tick = () => {
      const shapes = E.family_shapes?.[sel.family]
      const shape = shapes?.[sel.i]?.shape
      const t = (performance.now() - t0) / 1000
      const phase = Math.sin(2 * Math.PI * (slow ? 0.6 : 2.0) * t)
      const scale = amp * L * 0.06 * phase
      for (let k = 0; k < n; k++) {
        const s = shape ? shape[k] : 0
        for (let c = 0; c < 4; c++) {
          const v = 4 * k + c, y0 = base[3 * v + 1], z0 = base[3 * v + 2]
          let dy = 0, dz = 0
          if (sel.family === 'bending') dz = s * scale
          else if (sel.family === 'lateral') dy = s * scale
          else if (sel.family === 'torsion') { const th = (s * scale) / (b / 2); dz = y0 * th; dy = -z0 * th }
          pos[3 * v + 1] = y0 + dy
          pos[3 * v + 2] = z0 + dz
        }
      }
      geo.attributes.position.needsUpdate = true
      geo.computeVertexNormals()
      edges.geometry.dispose()
      edges.geometry = new THREE.EdgesGeometry(geo, 30)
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
    <span class="grow"></span>
    <label class="row small">size <input type="range" min="0.2" max="3" step="0.1" bind:value={amp} style="width:120px" /></label>
    <label class="row small"><input type="checkbox" bind:checked={slow} /> slow motion</label>
  </div>
  <div class="layout">
    <div class="panel" style="padding:0">
      <table>
        <thead><tr><th>Mode</th><th class="num">Live Hz</th><th class="num">3D Hz</th></tr></thead>
        <tbody>
          {#each modes as m}
            <tr class="clickable" class:sel={sel.family === m.family && sel.i === m.i} onclick={() => (sel = { family: m.family, i: m.i })}>
              <td>{m.label}</td>
              <td class="num mono">{fmt.hz(m.freq)}</td>
              <td class="num mono">{m.freq3d ? fmt.hz(m.freq3d) : '–'}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <div class="small muted" style="padding:8px">Shapes and live frequencies come from the fast 1D model (bending values include the last 3D correction). 3D frequencies appear once the bar has been checked in CalculiX.</div>
    </div>
    <div class="panel" style="padding:0; overflow:hidden"><div bind:this={host}></div>
      <div class="small muted" style="padding:8px">Drag to rotate, scroll to zoom. Motion is exaggerated.</div></div>
  </div>
</div>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; }
  tr.sel td { background: var(--accent-soft); }
</style>
