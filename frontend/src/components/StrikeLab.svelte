<script lang="ts">
  import { api, fmt, type BarDetail, type Project, type StrikeData } from '../lib/api'
  import { play, render } from '../lib/audio'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()

  let bar = $state<BarDetail | null>(null)
  let data = $state<StrikeData | null>(null)
  let mallet = $state(project.strike.mallet)
  let contact = $state(project.mallets[project.strike.mallet].contact_ms)
  let mass = $state(project.mallets[project.strike.mallet].mass_g)
  let exponent = $state(project.mallets[project.strike.mallet].exponent)
  let at = $state(project.strike.at)
  let offset = $state(project.strike.offset_mm)
  let speed = $state(1.5)
  let last: AudioBuffer | null = null
  let prev = $state<{ label: string; buf: AudioBuffer } | null>(null)

  api.bar(note).then((b) => { bar = b; run() })

  function preset(name: string) {
    const m = project.mallets[name]
    mallet = name; contact = m.contact_ms; mass = m.mass_g; exponent = m.exponent
    run()
  }

  let inflight = false, queued = false
  async function run() {
    if (!bar) return
    if (inflight) { queued = true; return }
    inflight = true
    try {
      data = await api.strike({ note, profile: bar.profile, mallet, mass_g: mass, exponent, contact_ms: contact, speed, at, offset_mm: offset })
      last = null
    } finally {
      inflight = false
      if (queued) { queued = false; run() }
    }
  }

  const label = $derived(`${mallet} mallet (${contact.toFixed(2)} ms) at ${at.toFixed(2)} L${offset ? `, ${offset.toFixed(0)} mm off centre` : ''}`)
  function playNow() {
    if (!data) return
    last ??= render(data.modes, 4)
    play(last)
    prev = { label, buf: last }
  }

  const bending = $derived(data ? data.modes.filter((m) => m.family === 'bending') : [])
  const audible = $derived(data ? data.modes.filter((m) => m.level_db > -70) : [])

  // spectrum of the force pulse: shows the low-pass filtering of a soft mallet
  const pulseSpec = $derived.by(() => {
    if (!data) return []
    const t = data.force_t_ms.map((v) => v / 1000), F = data.force_N
    const out: { f: number; db: number }[] = []
    let ref = 0
    for (let j = 0; j <= 80; j++) {
      const f = 100 * Math.pow(100, j / 80) // 100 Hz .. 10 kHz
      let re = 0, im = 0
      for (let i = 1; i < t.length; i++) {
        const dt = t[i] - t[i - 1], w = 2 * Math.PI * f * t[i]
        re += F[i] * Math.cos(w) * dt; im -= F[i] * Math.sin(w) * dt
      }
      const mag = Math.hypot(re, im)
      if (j === 0) ref = mag
      out.push({ f, db: 20 * Math.log10(mag / ref + 1e-9) })
    }
    return out
  })

  // chart helpers
  const W = 640, Hc = 230, P = { l: 44, r: 12, t: 12, b: 28 }
  const lx = (f: number) => P.l + ((W - P.l - P.r) * Math.log10(f / 100)) / 2
  const ly = (db: number) => P.t + ((Hc - P.t - P.b) * Math.min(80, -db)) / 80
  const colors = ['var(--p1)', 'var(--p2)', 'var(--p3)']

  const BW = 1100
  const bx = (x: number) => 30 + ((BW - 60) * x) / (bar?.length ?? 1)
</script>

{#if bar}
<div class="stack">
  <div class="row">
    <NotePicker {project} {note} />
    <h2>Strike lab: {note}</h2>
    {#if data}<span class="pill {data.used_3d_freqs ? 'good' : 'neutral'}">{data.used_3d_freqs ? 'using 3D-verified frequencies' : '1D frequencies (design not saved)'}</span>{/if}
    <span class="grow"></span>
    <button class="primary" onclick={playNow} disabled={!data}>▶ Play</button>
    {#if prev}<button onclick={() => prev && play(prev.buf)} title={prev.label}>▶ Play last ({prev.label})</button>{/if}
  </div>

  <!-- where on the bar -->
  <div class="panel" style="padding:8px">
    <svg viewBox="0 0 {BW} 90" width="100%">
      <rect x={bx(0)} y="28" width={bx(bar.length) - bx(0)} height="22" rx="3" fill="var(--metal)" />
      {#if data}
        {#each Object.entries(data.nodes) as [name, xs], k}
          {#each xs as xn}
            <line x1={bx(xn)} x2={bx(xn)} y1={22 - k * 6} y2="56" stroke={colors[k]} stroke-width="2" />
          {/each}
          <text x={30 + k * 120} y="80" font-size="11" fill={colors[k]}>— {name} nodes</text>
        {/each}
        <circle cx={bx(data.x_mm)} cy="39" r="8" fill="#c0392b" opacity="0.85" />
        <text x={bx(data.x_mm)} y="18" text-anchor="middle" font-size="11" fill="#c0392b">strike</text>
      {/if}
    </svg>
    <div class="small muted" style="padding:0 8px">Striking on a partial's node (its coloured lines) leaves that partial silent. The centre is a node of partial 2.</div>
  </div>

  <div class="grid3">
    <div class="panel stack" style="gap:10px">
      <h3>Mallet</h3>
      <div class="row">
        {#each Object.keys(project.mallets) as m}
          <button class:primary={mallet === m} onclick={() => preset(m)}>{m}</button>
        {/each}
      </div>
      <label class="small">contact time on a hard surface <b class="mono">{contact.toFixed(2)} ms</b>
        <input type="range" min="0.1" max="3" step="0.05" bind:value={contact} oninput={run} /></label>
      <label class="small">head mass <b class="mono">{mass.toFixed(0)} g</b>
        <input type="range" min="5" max="80" step="1" bind:value={mass} oninput={run} /></label>
      <label class="small">felt stiffening exponent p <b class="mono">{exponent.toFixed(2)}</b>
        <input type="range" min="1.5" max="3.5" step="0.05" bind:value={exponent} oninput={run} /></label>
      <label class="small">speed <b class="mono">{speed.toFixed(1)} m/s</b>
        <input type="range" min="0.3" max="4" step="0.1" bind:value={speed} oninput={run} /></label>
      <h3 style="margin-top:6px">Where</h3>
      <label class="small">along the bar <b class="mono">{at.toFixed(2)} L</b>
        <input type="range" min="0.02" max="0.98" step="0.005" bind:value={at} oninput={run} /></label>
      <label class="small">off the centreline <b class="mono">{offset.toFixed(0)} mm</b>
        <input type="range" min="0" max={bar.width / 2} step="1" bind:value={offset} oninput={run} /></label>
    </div>

    <div class="panel">
      <h3>Partial levels right after the strike</h3>
      <svg viewBox="0 0 {W} {Hc}" width="100%">
        {#each [0, -20, -40, -60] as g}
          <line x1={P.l} x2={W - P.r} y1={ly(g)} y2={ly(g)} stroke="#edf0f2" />
          <text x={P.l - 6} y={ly(g) + 4} text-anchor="end" font-size="11" fill="#8a96a1">{g} dB</text>
        {/each}
        {#each [100, 200, 500, 1000, 2000, 5000, 10000] as f}
          <text x={lx(f)} y={Hc - 8} text-anchor="middle" font-size="11" fill="#8a96a1">{f >= 1000 ? f / 1000 + 'k' : f}</text>
        {/each}
        {#each audible as m}
          <line x1={lx(m.freq)} x2={lx(m.freq)} y1={ly(-80)} y2={ly(m.level_db)}
            stroke={m.family === 'bending' ? (m.index < 3 ? colors[m.index] : '#7d8a96') : '#c9ced3'} stroke-width="6" />
        {/each}
      </svg>
      <div class="small muted">Vibration energy per mode, relative to the fundamental. Dark grey: higher bending modes; light grey: twisting modes (strike off the centreline to excite them).</div>
    </div>

    <div class="panel">
      <h3>Contact</h3>
      {#if data}
        <div class="row small"><span>contact <b class="mono">{data.contact_ms.toFixed(2)} ms</b></span><span>peak force <b class="mono">{data.peak_force.toFixed(0)} N</b></span></div>
        <svg viewBox="0 0 300 110" width="100%">
          {#if data.force_N.length}
            {@const fm = Math.max(...data.force_N)}
            {@const tm = Math.max(...data.force_t_ms)}
            <polyline fill="none" stroke="#c0392b" stroke-width="1.8"
              points={data.force_t_ms.map((t, i) => `${10 + (280 * t) / tm},${100 - (85 * data!.force_N[i]) / fm}`).join(' ')} />
            <text x="10" y="12" font-size="10" fill="#8a96a1">force vs time</text>
          {/if}
        </svg>
        <svg viewBox="0 0 300 110" width="100%">
          <polyline fill="none" stroke="#2a6f9e" stroke-width="1.8"
            points={pulseSpec.map((p) => `${10 + (280 * Math.log10(p.f / 100)) / 2},${10 + (90 * Math.min(60, -p.db)) / 60}`).join(' ')} />
          <text x="10" y="106" font-size="10" fill="#8a96a1">its spectrum, 100 Hz – 10 kHz (0 to −60 dB)</text>
        </svg>
        <div class="small muted">A longer contact rolls off the spectrum sooner, so fewer high partials get energy.</div>
      {/if}
    </div>
  </div>

  {#if data}
    <div class="panel" style="padding:0">
      <table>
        <thead><tr><th>Mode</th><th class="num">Hz</th><th class="num">Level</th><th class="num">Rings for (T60)</th></tr></thead>
        <tbody>
          {#each data.modes.filter((m) => m.level_db > -90).slice(0, 10) as m}
            <tr>
              <td>{m.family === 'bending' ? `partial ${m.index + 1}` : `${m.family} ${m.index + 1}`}</td>
              <td class="num mono">{fmt.hz(m.freq)}</td>
              <td class="num mono">{m.level_db.toFixed(1)} dB</td>
              <td class="num mono">{m.t60.toFixed(1)} s</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <div class="small muted" style="padding:8px">Decay times come from an estimated damping model (air and cord losses) until you measure a bar and add its Q values to the project file.</div>
    </div>
  {/if}
</div>
{/if}

<style>
  .grid3 { display: grid; grid-template-columns: 300px 1fr 320px; gap: 16px; }
</style>
