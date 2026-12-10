<script lang="ts">
  import { api, type BarDetail, type Project } from '../lib/api'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()
  let files = $state<string[]>([])
  let bar = $state<BarDetail | null>(null)
  api.files(note).then((f) => (files = f))
  api.bar(note).then((b) => (bar = b))

  const describe: Record<string, string> = {
    '.step': 'STEP solid for CAM (ISO 10303)',
    '_side.dxf': 'side outline for 2D CAM, nodes on a NODES layer',
    '_profile.csv': 'thickness every 0.9 mm along the bar',
    '_strike.wav': 'simulated strike',
    '_report.png': 'one-page report',
    '.json': 'everything, machine-readable',
  }
  const what = (f: string) => Object.entries(describe).find(([k]) => f.endsWith(k))?.[1] ?? ''
  const report = $derived(files.find((f) => f.endsWith('_report.png')))
</script>

<div class="stack">
  <div class="row"><NotePicker {project} {note} /><h2>Files: {note}</h2></div>
  {#if !files.length}
    <div class="panel muted">Nothing yet: design this bar in the bar editor first.</div>
  {:else}
    <div class="grid2">
      <div class="panel stack" style="gap:8px">
        <h3>Download</h3>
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
      {#if report}<div class="panel"><img src={api.fileUrl(note, report)} alt="report" style="width:100%" /></div>{/if}
    </div>
  {/if}
</div>
