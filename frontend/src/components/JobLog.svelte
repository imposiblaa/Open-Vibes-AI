<script lang="ts">
  import { followJob, type JobView } from '../lib/api'

  let { job, ondone }: { job: string | null; ondone?: (v: JobView) => void } = $props()
  let lines = $state<string[]>([])
  let status = $state<string>('')
  let box: HTMLPreElement | undefined = $state()

  $effect(() => {
    if (!job) return
    lines = []
    status = 'queued'
    const stop = followJob(job, (v) => {
      lines = [...lines, ...v.log]
      status = v.status
      if (v.status === 'done' || v.status === 'failed') ondone?.(v)
      queueMicrotask(() => box && (box.scrollTop = box.scrollHeight))
    })
    return stop
  })
</script>

{#if job}
  <div class="stack" style="gap:6px">
    <div class="row small">
      <span class="pill {status === 'done' ? 'good' : status === 'failed' ? 'bad' : 'accent'}">{status}</span>
      {#if status === 'running' || status === 'queued'}<span class="muted">working… this runs CalculiX, a few seconds per round</span>{/if}
    </div>
    <pre class="log" bind:this={box}>{lines.join('\n') || '…'}</pre>
  </div>
{/if}
