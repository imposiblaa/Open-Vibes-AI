<script lang="ts">
  import { api, fmt, type BarDetail, type GrindPlan, type Project } from '../lib/api'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()
  let files = $state<string[]>([])
  let bar = $state<BarDetail | null>(null)
  api.files(note).then((f) => (files = f))
  api.bar(note).then((b) => (bar = b))

  const describe: Record<string, string> = {
    '.step': 'STEP solid for CAM (ISO 10303)',
    '_side.dxf': 'side outline for 2D CAM, nodes on a NODES layer',
    '_profile.csv': 'thickness at 401 points along the bar',
    '_strike.wav': 'simulated strike',
    '_report.png': 'one-page report',
    '.json': 'everything, machine-readable',
  }
  const what = (f: string) => Object.entries(describe).find(([k]) => f.endsWith(k))?.[1] ?? ''
  const report = $derived(files.find((f) => f.endsWith('_report.png')))

  // after machining: measured partials -> where to grind
  let measured = $state<(number | null)[]>([null, null, null])
  let allowTrim = $state(true)
  let plan = $state<GrindPlan | null>(null)
  let planError = $state<string | null>(null)
  async function makePlan() {
    planError = null
    const m = measured.filter((v): v is number => typeof v === 'number' && v > 0)
    if (m.length < 1) { planError = 'enter at least the fundamental'; return }
    try { plan = await api.grind(note, m, allowTrim) } catch (e) { planError = String(e) }
  }
</script>

<div class="stack">
  <div class="row"><NotePicker {project} {note} /><h2>Files: {note}</h2></div>
  {#if !files.length}
    <div class="panel muted">Nothing yet: design this bar in the bar editor first.</div>
  {:else}
    <div class="grid2">
      <div class="panel stack" style="gap:8px">
        <div class="row"><h3 class="grow">Download</h3><a href={api.setZipUrl()} download>whole set as a zip</a></div>
        {#each files as f}
          <div class="row"><a href={api.fileUrl(note, f)} download>{f}</a><span class="small muted">{what(f)}</span></div>
        {/each}
        {#if bar?.design}
          <h3 style="margin-top:10px">For the shop</h3>
          <div class="small">Cord holes (fundamental's nodes): <b class="mono">{bar.design.nodes_mm.map((v: number) => v.toFixed(1)).join(' mm and ')} mm</b> from the left end</div>
          <div class="small">Thinnest point <b class="mono">{bar.design.min_thickness.toFixed(2)} mm</b></div>
          <h3 style="margin-top:10px">Hand tuning after machining</h3>
          {#each bar.design.tuning_map.advice as a}<div class="small">{a}</div>{/each}
        {/if}
      </div>
      {#if bar?.design}
        <div class="panel stack" style="gap:8px">
          <h3>Measured it? Get a grind plan</h3>
          <div class="small muted">Hang the bar at its nodes, strike it, and read the partials from a tuner or spectrum app
            (or run <span class="mono">openvibes measure recording.wav --note {note}</span>).</div>
          <div class="row">
            {#each measured as _, k}
              <label class="small">partial {k + 1} Hz<br />
                <input type="number" step="0.01" placeholder={bar.design.targets[k].toFixed(2)} bind:value={measured[k]} style="width:110px" /></label>
            {/each}
          </div>
          <label class="row small"><input type="checkbox" bind:checked={allowTrim} /> allow shortening the bar (trimming both ends)</label>
          <div><button class="primary" onclick={makePlan}>Make a plan</button></div>
          {#if planError}<div class="bad small">{planError}</div>{/if}
          {#if plan}
            <div class="small">Now: {#each plan.start_cents as c, k}<span class="pill {fmt.centsClass(c)} mono">p{k + 1} {fmt.cents(c)} c</span> {/each}</div>
            {#if plan.trim_mm}<div><b>Trim {plan.trim_mm.toFixed(2)} mm off each end</b> <span class="muted small">(shortens the bar {(2 * plan.trim_mm).toFixed(2)} mm)</span></div>{/if}
            {#each plan.steps as s}<div><b>Grind {s.depth_mm.toFixed(2)} mm</b> off the underside at <b>{s.x_mm.toFixed(0)} mm</b> from each end</div>{/each}
            {#if !plan.steps.length && !plan.trim_mm}<div class="muted">Nothing to do: it's on pitch.</div>{/if}
            <div class="small">Then: {#each plan.predicted_cents as c, k}<span class="pill {fmt.centsClass(c)} mono">p{k + 1} {fmt.cents(c)} c</span> {/each}</div>
            {#each plan.notes as n}<div class="small warn">{n}</div>{/each}
            <div class="small muted">The plan assumes small changes: do about half of it, measure again, and repeat.</div>
          {/if}
        </div>
      {/if}
    </div>
    {#if report}<div class="panel"><img src={api.fileUrl(note, report)} alt="report" style="width:100%" /></div>{/if}
  {/if}
</div>
