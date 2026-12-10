<script lang="ts">
  import { onDestroy } from 'svelte'
  import { api, fmt, type Analysis, type BarDetail, type Project } from '../lib/api'
  import { Listener, microphones } from '../lib/listener'
  import NotePicker from './NotePicker.svelte'

  let { project, note }: { project: Project; note: string } = $props()

  let bar = $state<BarDetail | null>(null)
  let last = $state<Analysis | null>(null)
  let history = $state<Analysis[]>([])
  let listening = $state(false)
  let busy = $state(false)
  let error = $state<string | null>(null)
  let level = $state(0)
  let floor = $state(0)
  let mics = $state<MediaDeviceInfo[]>([])
  let mic = $state<string>('')
  let label = $state('')
  let priority = $state<'fundamental' | 'equal'>('fundamental')
  let allowTrim = $state(true)
  let canvas: HTMLCanvasElement | undefined = $state()
  let listener: Listener | null = null
  let raf = 0

  api.bar(note).then((b) => (bar = b))
  api.tuningLog(note).then((h) => { history = h; last = h.at(-1) ?? null })

  const targets = $derived(bar?.targets ?? [])
  const colors = ['#2a7ab0', '#d9822b', '#3c9a5f']

  async function start() {
    error = null
    try {
      listener = new Listener({
        seconds: 3,
        onLevel: (r, f) => { level = r; floor = f },
        onStrike: analyse,
      })
      await listener.start(mic || undefined)
      listening = true
      mics = await microphones()
      draw()
    } catch (e) {
      error = `Couldn't open the microphone: ${e}. On Linux check the input device in your sound settings; the page must be opened from localhost or with \`openvibes app\`.`
      listener = null
    }
  }
  function stop() {
    listener?.stop()
    listener = null
    listening = false
    cancelAnimationFrame(raf)
  }
  onDestroy(stop)

  async function analyse(samples: Float32Array, rate: number) {
    busy = true
    try {
      const w = priority === 'fundamental' ? [6, 2, 1] : [1, 1, 1]
      last = await api.analyze(note, rate, samples, label || undefined, w, allowTrim)
      history = [...history, last]
      label = ''
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }

  async function clearLog() {
    await api.clearTuningLog(note)
    history = []
    last = null
  }

  // ---- live spectrum on a canvas, log frequency axis around the targets
  function draw() {
    const an = listener?.analyser, ctx = listener?.ctx
    if (!an || !ctx || !canvas) { raf = requestAnimationFrame(draw); return }
    const g = canvas.getContext('2d')!
    const W = canvas.width = canvas.clientWidth * devicePixelRatio
    const H = canvas.height = 220 * devicePixelRatio
    const data = new Float32Array(an.frequencyBinCount)
    an.getFloatFrequencyData(data)
    const fmin = Math.max(40, (targets[0] ?? 100) * 0.6), fmax = Math.min(ctx.sampleRate / 2, (targets.at(-1) ?? 4000) * 1.6)
    const X = (f: number) => (W * Math.log(f / fmin)) / Math.log(fmax / fmin)
    const Y = (db: number) => H - ((Math.max(-140, Math.min(0, isFinite(db) ? db : -140)) + 140) / 140) * H
    g.fillStyle = '#11181f'; g.fillRect(0, 0, W, H)
    targets.forEach((t, k) => {
      g.strokeStyle = colors[k]; g.setLineDash([6, 5]); g.lineWidth = 1.5 * devicePixelRatio
      g.beginPath(); g.moveTo(X(t), 0); g.lineTo(X(t), H); g.stroke()
    })
    g.setLineDash([])
    g.strokeStyle = '#cfe0ec'; g.lineWidth = 1.2 * devicePixelRatio; g.beginPath()
    const binHz = ctx.sampleRate / an.fftSize
    let started = false
    for (let i = 1; i < data.length; i++) {
      const f = i * binHz
      if (f < fmin || f > fmax) continue
      const x = X(f), y = Y(data[i])
      started ? g.lineTo(x, y) : g.moveTo(x, y)
      started = true
    }
    g.stroke()
    g.fillStyle = '#8a96a1'; g.font = `${11 * devicePixelRatio}px sans-serif`
    for (const f of [100, 200, 500, 1000, 2000, 5000, 10000]) if (f > fmin && f < fmax) g.fillText(f >= 1000 ? `${f / 1000}k` : `${f}`, X(f) + 3, H - 6)
    raf = requestAnimationFrame(draw)
  }

  const meter = $derived(Math.min(1, Math.sqrt(level) * 3))
  const tone = (c: number | null) => (c === null ? '' : Math.abs(c) <= 3 ? 'good' : Math.abs(c) <= 10 ? 'warn' : 'bad')

  // drawing of where to grind
  const BW = 1000
  const bx = (x: number) => 20 + ((BW - 40) * x) / (bar?.length ?? 1)
</script>

{#if bar}
<div class="stack">
  <div class="row">
    <NotePicker {project} {note} />
    <h2>Tune: {note}</h2>
    <span class="muted small">targets {targets.map((t) => fmt.hz(t)).join(' · ')} Hz</span>
    <span class="grow"></span>
    {#if mics.length > 1}
      <select bind:value={mic} onchange={() => { if (listening) { stop(); start() } }}>
        <option value="">default microphone</option>
        {#each mics as m}<option value={m.deviceId}>{m.label || 'microphone'}</option>{/each}
      </select>
    {/if}
    {#if listening}
      <div class="meter" title="input level"><div style="width:{meter * 100}%"></div></div>
      <button onclick={stop}>Stop listening</button>
    {:else}
      <button class="primary" onclick={start}>🎤 Start listening</button>
    {/if}
  </div>

  {#if error}<div class="panel bad small">{error}</div>{/if}

  <div class="panel" style="padding:8px">
    <canvas bind:this={canvas} style="width:100%; height:220px; border-radius:8px; display:block"></canvas>
    <div class="small muted" style="padding:6px 4px 0">
      {#if !listening}Hang the bar on cords at its nodes ({bar.design ? bar.design.nodes_mm.map((v: number) => v.toFixed(0)).join(' and ') + ' mm' : 'about 22% from each end'}), put the mic a hand's width below its centre, and press Start listening.
      {:else if busy}Analysing the strike…
      {:else}Listening: strike the bar once, firmly, near the centre, and let it ring. Dashed lines are the targets.{/if}
    </div>
  </div>

  {#if last}
    <div class="cards">
      {#each last.partials as p, k}
        <div class="panel card" style="border-top: 3px solid {colors[k]}">
          <div class="small muted">Partial {p.partial} · target {fmt.hz(p.target)} Hz</div>
          {#if p.freq !== null && p.cents !== null}
            <div class="big mono {tone(p.cents)}">{fmt.cents(p.cents)} c</div>
            <div class="small mono">{fmt.hz(p.freq)} Hz{p.t60 ? ` · rings ${p.t60.toFixed(1)} s` : ''}</div>
            <div class="small muted">{Math.abs(p.cents) <= 3 ? 'in tune' : p.cents > 0 ? 'sharp' : 'flat'}</div>
          {:else}
            <div class="big muted">not heard</div>
            <div class="small muted">strike harder, or nearer where this partial moves</div>
          {/if}
        </div>
      {/each}
    </div>

    <div class="panel stack" style="gap:10px">
      <div class="row">
        <h3 class="grow">What to do next</h3>
        <label class="small">priority
          <select bind:value={priority}><option value="fundamental">fundamental first</option><option value="equal">all partials equally</option></select></label>
        <label class="row small"><input type="checkbox" bind:checked={allowTrim} /> allow trimming the ends</label>
      </div>
      {#if !last.designed}
        <div class="small muted">Design this bar first: the plan needs its shape.</div>
      {:else if !last.plan}
        <div class="small muted">Every partial must be heard to make a plan.</div>
      {:else if !last.plan.steps.length && !last.plan.trim_mm}
        <div class="good"><b>Nothing to remove: it's as close as removal can get it.</b></div>
      {:else}
        <svg viewBox="0 0 {BW} 70" width="100%">
          <rect x={bx(0)} y="20" width={bx(bar.length) - bx(0)} height="22" rx="3" fill="var(--metal)" />
          {#if last.plan.trim_mm}
            {#each [0, bar.length] as e}<rect x={e === 0 ? bx(0) : bx(bar.length) - 6} y="16" width="6" height="30" fill="#c0392b" opacity="0.8" />{/each}
          {/if}
          {#each last.plan.steps as s}
            {#each [s.x_mm, bar.length - s.x_mm] as x}
              <rect x={bx(x - 5)} y="42" width={bx(x + 5) - bx(x - 5)} height={4 + 40 * s.depth_mm} fill="#2a6f9e" opacity="0.85" />
            {/each}
          {/each}
          <text x={bx(bar.length / 2)} y="12" text-anchor="middle" font-size="11" fill="#66737f">underside shown below the bar; grind both halves the same</text>
        </svg>
        {#if last.plan.trim_mm}<div><b>Trim {last.plan.trim_mm.toFixed(2)} mm</b> off <b>each end</b> (raises every partial)</div>{/if}
        {#each last.plan.steps as s}
          <div><b>Grind {s.depth_mm.toFixed(2)} mm</b> off the underside, <b>{s.x_mm.toFixed(0)} mm from each end</b>, over about 10 mm</div>
        {/each}
        <div class="small">then about: {#each last.plan.predicted_cents as c, k}<span class="pill {tone(c)} mono">p{k + 1} {fmt.cents(c)} c</span> {/each}</div>
        <div class="small muted">Do about half of that, strike again, and follow the new plan: each round gets closer and corrects the model's guesses.</div>
        {#each last.plan.notes as n}<div class="small warn">{n}</div>{/each}
      {/if}
      <label class="small">What did you just do? (saved with the next strike)
        <input class="text" bind:value={label} placeholder="e.g. ground 0.1 mm at 150 mm" /></label>
    </div>
  {/if}

  {#if history.length}
    <div class="panel" style="padding:0">
      <div class="row" style="padding:10px 12px"><h3 class="grow">Tuning log</h3><button onclick={clearLog}>Clear</button></div>
      <table>
        <thead><tr><th>#</th><th>When</th><th>Note</th>{#each targets as _, k}<th class="num">Partial {k + 1}</th>{/each}</tr></thead>
        <tbody>
          {#each [...history].reverse() as h, i}
            <tr>
              <td class="muted">{history.length - i}</td>
              <td class="small mono">{new Date(h.time * 1000).toLocaleTimeString()}</td>
              <td class="small">{h.label ?? ''}</td>
              {#each h.partials as p}<td class="num"><span class="pill {tone(p.cents)} mono">{p.cents === null ? '–' : fmt.cents(p.cents) + ' c'}</span></td>{/each}
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</div>
{/if}

<style>
  .cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
  .card { display: flex; flex-direction: column; gap: 4px; }
  .big { font-size: 34px; font-weight: 650; }
  .meter { width: 120px; height: 8px; background: #e5e9ec; border-radius: 4px; overflow: hidden; }
  .meter div { height: 100%; background: var(--good); transition: width 60ms linear; }
  input.text { width: 100%; font: inherit; padding: 6px 8px; border: 1px solid var(--line); border-radius: 6px; margin-top: 4px; }
</style>
