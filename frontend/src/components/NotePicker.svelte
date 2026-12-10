<script lang="ts">
  import type { Project } from '../lib/api'
  import { go, route } from '../lib/router.svelte'

  let { project, note }: { project: Project; note: string } = $props()
  const idx = $derived(project.bars.findIndex((b) => b.note === note))
  const step = (d: number) => {
    const b = project.bars[idx + d]
    if (b) go(route.view, b.note)
  }
</script>

<div class="row">
  <button onclick={() => step(-1)} disabled={idx <= 0} title="previous bar">‹</button>
  <select value={note} onchange={(e) => go(route.view, (e.target as HTMLSelectElement).value)}>
    {#each project.bars as b}<option value={b.note}>{b.note}</option>{/each}
  </select>
  <button onclick={() => step(1)} disabled={idx >= project.bars.length - 1} title="next bar">›</button>
</div>
