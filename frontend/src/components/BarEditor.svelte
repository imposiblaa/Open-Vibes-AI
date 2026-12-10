<script lang="ts">
  import { api, fmt, type BarDetail, type Evaluation, type ProfileD, type Project } from '../lib/api'
  import JobLog from './JobLog.svelte'
  import NotePicker from './NotePicker.svelte'

  let { project, note, onchange }: { project: Project; note: string; onchange: () => void } = $props()

  let bar = $state<BarDetail | null>(null)
  let prof = $state<ProfileD | null>(null)
  let ev = $state<Evaluation | null>(null)
  let job = $state<string | null>(null)
  let exaggerate = $state(true)
  let dirty = $state(false)

  async function load() {
    bar = await api.bar(note)
    prof = $state.snapshot(bar.profile) as ProfileD
    dirty = false
    evaluate()
  }
  load()

  // ---- live evaluation: at most one request in flight, always the latest shape
  let inflight = false
  let queued = false
  async function evaluate() {
    if (!prof) return
    if (inflight) { queued = true; return }
    inflight = true
    try {
      ev = await api.evaluate(note, $state.snapshot(prof) as ProfileD)
    } finally {
      inflight = false
      if (queued) { queued = false; evaluate() }
    }
  }
  function changed() { dirty = true; evaluate() }

  // ---- drawing geometry
  const W = 1100, PX = 40
  const L = $derived(prof?.length ?? 1)
  const H = $derived(prof?.thickness ?? 12.7)
  const sx = $derived((W - 2 * PX) / L)
  const sz = $derived(exaggerate ? sx * 6 : sx)
  const top = 30
  const barH = $derived(H * sz)
  const X = (x: number) => PX + x * sx
  const Zb = (h: number) => top + h * sz      // y of the bottom surface for remaining thickness h
  const svgH = $derived(top + barH + 40)

  const outline = $derived.by(() => {
    if (!ev) return ''
    const pts = ev.x.map((x, i) => `${X(x)},${Zb(ev!.h[i])}`)
    return `M${X(0)},${top} L${X(L)},${top} L${pts.reverse().join(' L')} Z`
  })

  // spline handles
  const knots = $derived.by(() => {
    if (!prof || prof.kind !== 'spline') return []
    const k: number[] = prof.params.knots
    const start: number = prof.params.start
    const c = L / 2
    return k.map((h, i) => ({ i, x: start + ((c - start) * (i + 1)) / k.length, h }))
  })

  let svg: SVGSVGElement | undefined = $state()
  let drag: { kind: 'knot' | 'start'; i: number; mirror: boolean } | null = null
  function toLocal(e: PointerEvent) {
    const p = svg!.createSVGPoint()
    p.x = e.clientX; p.y = e.clientY
    return p.matrixTransform(svg!.getScreenCTM()!.inverse())
  }
  function down(e: PointerEvent, kind: 'knot' | 'start', i: number, mirror: boolean) {
    drag = { kind, i, mirror }
    svg!.setPointerCapture(e.pointerId)
    e.preventDefault()
  }
  function move(e: PointerEvent) {
    if (!drag || !prof) return
    const p = toLocal(e)
    const m = project.machining
    if (drag.kind === 'knot') {
      const h = (p.y - top) / sz
      prof.params.knots[drag.i] = Math.round(Math.min(H, Math.max(m.min_thickness, h)) * 100) / 100
    } else {
      let x = (p.x - PX) / sx
      if (drag.mirror) x = L - x
      prof.params.start = Math.round(Math.min(m.max_start_fraction * L, Math.max(m.end_margin, x)) * 10) / 10
    }
    changed()
  }
  function up() { drag = null }

  // ---- jobs
  let running = $state(false)
  async function optimize(use3d: boolean) { running = true; job = (await api.optimize(note, use3d)).job }
  async function save() { if (prof) { running = true; job = (await api.save(note, $state.snapshot(prof) as ProfileD)).job } }
  function jobDone() { running = false; onchange(); load() }

  const colors = ['var(--p1)', 'var(--p2)', 'var(--p3)']
  const tooThin = $derived(ev ? ev.min_thickness < ev.limits.min_thickness - 1e-6 : false)
  const tooSharp = $derived(ev ? ev.min_concave_radius < ev.limits.tool_radius : false)

  // mode-shape strip under the bar
  const modeH = 120
  const modeTop = $derived(svgH + 10)
</script>

{#if bar && prof}
<div class="stack">
  <div class="row">
    <NotePicker {project} {note} />
    <h2>{note}</h2>
    <span class="muted">{bar.length} × {bar.width} × {bar.thickness} mm · {prof.kind} cut</span>
    <span class="pill {bar.status === '3D verified' ? 'good' : bar.status === 'not started' ? 'neutral' : 'accent'}">{bar.status}</span>
    {#if dirty}<span class="pill warn">edited, not saved</span>{/if}
    <span class="grow"></span>
    <label class="row small"><input type="checkbox" bind:checked={exaggerate} /> 6× vertical scale</label>
  </div>

  <div class="grid-partials">
    {#if ev}
      {#each ev.freqs as f, k}
        <div class="panel partial" style="border-top: 3px solid {colors[k]}">
          <div class="small muted">Partial {k + 1}</div>
          <div class="big mono">{fmt.hz(f)} <span class="small muted">Hz</span></div>
          {#if ev.targets && ev.errors_cents}
            <div class="row small">
              <span class="muted">target {fmt.hz(ev.targets[k])}</span>
              <span class="pill {fmt.centsClass(ev.errors_cents[k])} mono">{fmt.cents(ev.errors_cents[k])} c</span>
            </div>
          {/if}
          <div class="small muted">ratio {ev.ratios[k].toFixed(3)}×</div>
        </div>
      {/each}
      <div class="panel partial">
        <div class="small muted">Checks</div>
        <div class="small">thinnest <b class:bad={tooThin}>{ev.min_thickness.toFixed(2)} mm</b> <span class="muted">(min {ev.limits.min_thickness})</span></div>
        <div class="small">tightest curve <b class:bad={tooSharp}>{isFinite(ev.min_concave_radius) ? ev.min_concave_radius.toFixed(1) + ' mm' : 'none'}</b> <span class="muted">(cutter {ev.limits.tool_radius})</span></div>
        <div class="small">cord holes at <b class="mono">{ev.nodes_mm.map((v) => v.toFixed(1)).join(' / ')}</b> mm</div>
        {#if ev.correction}<div class="small muted" title="Live numbers come from the fast 1D model, shifted by how far it was from CalculiX at this bar's last 3D check.">incl. 3D correction {ev.correction_cents?.map((c) => fmt.cents(c)).join(' / ')} c</div>{/if}
      </div>
    {/if}
  </div>

  <div class="panel" style="padding:8px">
    <svg bind:this={svg} viewBox="0 0 {W} {modeTop + modeH + 20}" width="100%" onpointermove={move} onpointerup={up} role="application">
      <!-- bar -->
      <path d={outline} fill="var(--metal)" stroke="#33414a" stroke-width="1.2" />
      <!-- nodes -->
      {#if ev}
        {#each ev.nodes_mm as xn}
          <line x1={X(xn)} x2={X(xn)} y1={top - 14} y2={modeTop + modeH} stroke="#c0392b" stroke-dasharray="4 3" stroke-width="1" />
          <text x={X(xn)} y={top - 18} text-anchor="middle" font-size="11" fill="#c0392b">node {xn.toFixed(1)}</text>
        {/each}
      {/if}
      <!-- spline handles -->
      {#if prof.kind === 'spline'}
        {#each knots as k}
          {#each [false, true] as mirror}
            {@const x = mirror ? L - k.x : k.x}
            <circle class="handle" cx={X(x)} cy={Zb(k.h)} r="7" onpointerdown={(e) => down(e, 'knot', k.i, mirror)} role="slider" aria-valuenow={k.h} tabindex="0" />
          {/each}
        {/each}
        {#each [false, true] as mirror}
          {@const x = mirror ? L - prof.params.start : prof.params.start}
          <rect class="handle start" x={X(x) - 5} y={top + barH - 5} width="10" height="10" onpointerdown={(e) => down(e, 'start', 0, mirror)} role="slider" aria-valuenow={prof.params.start} tabindex="0" />
        {/each}
        <text x={X(prof.params.start)} y={top + barH + 22} text-anchor="middle" font-size="11" fill="#66737f">cut starts {prof.params.start.toFixed(1)} mm</text>
      {/if}
      <!-- mode shapes -->
      {#if ev}
        <line x1={X(0)} x2={X(L)} y1={modeTop + modeH / 2} y2={modeTop + modeH / 2} stroke="#dde2e6" />
        {#each ev.shapes as s, k}
          <polyline fill="none" stroke={colors[k]} stroke-width="1.8"
            points={ev.x.map((x, i) => `${X(x)},${modeTop + modeH / 2 - (s[i] * modeH) / 2.2}`).join(' ')} />
        {/each}
        <text x={X(0)} y={modeTop + modeH + 16} font-size="11" fill="#66737f">mode shapes of the three partials (vertical motion along the bar)</text>
      {/if}
    </svg>
    {#if prof.kind === 'spline'}
      <div class="small muted" style="padding: 0 8px 4px">Drag the circles to change the thickness at each control point (mirrored on both halves), or the squares to move where the cut starts.</div>
    {/if}
  </div>

  {#if prof.kind === 'flat_fillet' || prof.kind === 'arc'}
    <div class="panel grid2">
      {#each Object.keys(prof.params).filter((k) => k !== 'radius' || prof!.kind === 'flat_fillet') as key}
        <label class="small">{key}: <b class="mono">{Number(prof.params[key]).toFixed(2)} mm</b>
          <input type="range" min={key === 'floor' ? project.machining.min_thickness : key === 'depth' ? 0 : 1}
            max={key === 'floor' || key === 'depth' ? prof.thickness : prof.length} step="0.05"
            bind:value={prof.params[key]} oninput={changed} />
        </label>
      {/each}
    </div>
  {/if}

  <div class="row">
    <button class="primary" onclick={() => optimize(true)} disabled={running}>Optimize (1D + 3D)</button>
    <button onclick={() => optimize(false)} disabled={running}>Optimize, 1D only</button>
    <button onclick={save} disabled={!dirty || running}>Check in 3D and save this shape</button>
    <button onclick={load} disabled={!dirty}>Revert</button>
    <span class="grow"></span>
    {#if ev?.nearby?.length}
      {#each ev.nearby as m}
        <span class="pill warn">{m.family} mode {m.index + 1} at {m.freq.toFixed(0)} Hz, {fmt.cents(m.cents_from_partial)} c from partial {m.partial}</span>
      {/each}
    {/if}
  </div>
  {#if job}<div class="panel"><JobLog {job} ondone={jobDone} /></div>{/if}
</div>
{/if}

<style>
  .grid-partials { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  .partial { display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; }
  .big { font-size: 22px; font-weight: 600; }
  :global(.handle) { fill: white; stroke: var(--accent); stroke-width: 2.5; cursor: ns-resize; }
  :global(.handle:hover) { fill: var(--accent-soft); }
  :global(.handle.start) { cursor: ew-resize; }
</style>
