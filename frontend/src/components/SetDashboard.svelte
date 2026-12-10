<script lang="ts">
  import { api, fmt, type Project } from '../lib/api'
  import { go } from '../lib/router.svelte'
  import JobLog from './JobLog.svelte'

  let { project, onchange }: { project: Project; onchange: () => void } = $props()
  let job = $state<string | null>(null)
  let use3d = $state(true)

  const bars = $derived(project.bars)
  const done = $derived(bars.filter((b) => b.errors_cents).length)
  const n = $derived(Math.max(...bars.map((b) => b.targets.length)))

  async function runBatch() {
    job = (await api.batch(use3d)).job
  }

  // overview chart geometry
  const W = 1000, H = 220, pad = { l: 44, r: 10, t: 14, b: 26 }
  const xs = (i: number) => pad.l + ((W - pad.l - pad.r) * (i + 0.5)) / bars.length
  const yMax = $derived(Math.max(14, ...bars.flatMap((b) => b.ratios.slice(1))) * 1.05)
  const ys = (v: number) => H - pad.b - ((H - pad.t - pad.b) * v) / yMax
  const colors = ['var(--p1)', 'var(--p2)', 'var(--p3)']
</script>

<div class="stack">
  <div class="row">
    <h2 class="grow">All bars</h2>
    <span class="muted small">{done} of {bars.length} designed</span>
    <label class="row small"><input type="checkbox" bind:checked={use3d} /> refine in 3D</label>
    {#if done}<a href={api.setZipUrl()} download class="small">download all files (zip)</a>{/if}
    <button class="primary" onclick={runBatch} disabled={!!job}>Design every bar</button>
  </div>

  {#if job}<div class="panel"><JobLog {job} ondone={() => { onchange(); }} /></div>{/if}

  <div class="panel">
    <div class="row">
      <h3 class="grow">Partial ratios across the set: target (line) and achieved (dots)</h3>
      <span class="small" style="color:var(--p2)">● partial 2</span>
      <span class="small" style="color:var(--p3)">● partial 3</span>
    </div>
    <svg viewBox="0 0 {W} {H}" width="100%">
      {#each [2, 4, 6, 8, 10, 12, 14].filter((v) => v < yMax) as g}
        <line x1={pad.l} x2={W - pad.r} y1={ys(g)} y2={ys(g)} stroke="#edf0f2" />
        <text x={pad.l - 6} y={ys(g) + 4} text-anchor="end" font-size="11" fill="#8a96a1">{g}×</text>
      {/each}
      {#each [1, 2] as k}
        {#if n > k}
          <polyline fill="none" stroke={colors[k]} stroke-width="1.5" opacity="0.6"
            points={bars.map((b, i) => `${xs(i)},${ys(b.ratios[k])}`).join(' ')} />
          {#each bars as b, i}
            {#if b.freqs}
              <circle cx={xs(i)} cy={ys(b.freqs[k] / b.freqs[0])} r="3.2" fill={colors[k]} />
            {/if}
          {/each}
        {/if}
      {/each}
      {#each bars as b, i}
        {#if i % 2 === 0}<text x={xs(i)} y={H - 8} text-anchor="middle" font-size="10" fill="#8a96a1">{b.note}</text>{/if}
      {/each}
    </svg>
  </div>

  <div class="panel" style="padding:0">
    <table>
      <thead>
        <tr>
          <th>Bar</th><th class="num">Length × width mm</th><th>Targets Hz</th>
          {#each Array(n) as _, k}<th class="num">Partial {k + 1}</th>{/each}
          <th class="num">Thinnest</th><th class="num" title="how far hand tuning can move the fundamental, and how far off the CNC is expected to leave it">Hand-tunable</th><th>Status</th><th>Notes</th>
        </tr>
      </thead>
      <tbody>
        {#each bars as b}
          <tr class="clickable" onclick={() => go('bar', b.note)}>
            <td><b>{b.note}</b></td>
            <td class="num mono">{b.length} × {b.width}</td>
            <td class="mono small muted">{b.targets.map((t) => t.toFixed(1)).join(' · ')}</td>
            {#each Array(n) as _, k}
              <td class="num">
                {#if b.errors_cents}
                  <span class="pill {fmt.centsClass(b.errors_cents[k])} mono">{fmt.cents(b.errors_cents[k])} c</span>
                {:else}<span class="muted">–</span>{/if}
              </td>
            {/each}
            <td class="num mono">{b.min_thickness ? b.min_thickness.toFixed(2) + ' mm' : '–'}</td>
            <td class="num small mono">
              {#if b.tunability}
                <span class:bad={b.tunability.fixable_fraction < 0.8} title="fundamental: -{b.tunability.envelope_down_cents[0].toFixed(0)}/+{b.tunability.envelope_up_cents[0].toFixed(0)} c by hand; expected CNC error ±{b.tunability.expected_error_std[0].toFixed(0)} c">
                  {(100 * (b.tunability.aim_applied ? b.tunability.fixable_with_aim : b.tunability.fixable_fraction)).toFixed(0)}%</span>
              {:else}–{/if}
            </td>
            <td>
              <span class="pill {b.status === '3D verified' ? 'good' : b.status === '1D optimized' ? 'accent' : 'neutral'}">{b.status}</span>
            </td>
            <td class="small">
              {#if b.warnings?.length}<span class="pill bad" title={b.warnings.join('\n')}>out of reach</span>{/if}
              {#if b.tunability?.aim_applied}<span class="pill accent" title="the CNC file is deliberately off target so hand tuning can finish it">aimed {b.tunability.suggested_aim_cents.map((c) => fmt.cents(c)).join('/')} c</span>{/if}
              {#each b.nearby_modes ?? [] as m}
                <span class="pill warn" title="{m.family} mode {m.index + 1} at {m.freq.toFixed(0)} Hz">
                  {m.family} {fmt.cents(m.cents_from_partial)}c from p{m.partial}
                </span>
              {/each}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>
