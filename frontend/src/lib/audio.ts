// Synthesize a strike from its modes with the Web Audio API: each mode is a
// decaying sinusoid A e^{-sigma t} cos(2 pi f t + phase). The server sends the
// modes; the browser does the adding up and plays the result.

import type { StrikeMode } from './api'

let ctx: AudioContext | null = null

export function render(modes: StrikeMode[], seconds = 4, rate = 48000): AudioBuffer {
  ctx ??= new AudioContext()
  const n = Math.floor(seconds * rate)
  const buf = ctx.createBuffer(1, n, rate)
  const out = buf.getChannelData(0)
  for (const m of modes) {
    if (m.freq > rate / 2 || !isFinite(m.amp) || m.amp === 0) continue
    const w = 2 * Math.PI * m.freq
    // a fast recursive oscillator: rotate a phasor and shrink it by the decay each sample
    const c = Math.cos(w / rate), s = Math.sin(w / rate), d = Math.exp(-m.sigma / rate)
    let re = m.amp * Math.cos(m.phase), im = m.amp * Math.sin(m.phase)
    for (let i = 0; i < n; i++) {
      out[i] += re
      const r2 = (re * c - im * s) * d
      im = (re * s + im * c) * d
      re = r2
    }
  }
  let peak = 0
  for (let i = 0; i < n; i++) peak = Math.max(peak, Math.abs(out[i]))
  const fade = Math.floor(0.03 * rate)
  for (let i = 0; i < n; i++) {
    out[i] = (out[i] / (peak || 1)) * 0.85
    if (i > n - fade) out[i] *= (n - i) / fade
  }
  return buf
}

export function play(buf: AudioBuffer) {
  ctx ??= new AudioContext()
  const src = ctx.createBufferSource()
  src.buffer = buf
  src.connect(ctx.destination)
  src.start()
  return () => src.stop()
}
