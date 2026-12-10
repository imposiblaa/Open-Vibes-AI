// Microphone capture with automatic strike detection.
//
// An AudioWorklet copies raw samples out of the audio thread; here they go into a
// ring buffer, a running noise floor is tracked, and a sudden jump in level is
// taken as a strike. The recording from just before the strike to `seconds`
// after it is handed to onStrike. Echo cancellation, noise suppression and
// automatic gain are turned off: they would distort exactly what we measure.

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(2048); this.n = 0 }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0]
    if (ch) {
      // batch 2048 samples per message: far fewer messages for the main thread to keep up with
      for (let i = 0; i < ch.length; i++) {
        this.buf[this.n++] = ch[i]
        if (this.n === this.buf.length) { this.port.postMessage(this.buf); this.buf = new Float32Array(2048); this.n = 0 }
      }
    }
    return true
  }
}
registerProcessor('ov-tap', Tap)
`

export interface ListenerOptions {
  seconds?: number          // how much to record after a strike
  preroll?: number          // seconds kept from before the strike
  onLevel?: (rms: number, floor: number) => void
  onStrike: (samples: Float32Array, rate: number) => void
}

export class Listener {
  ctx: AudioContext | null = null
  analyser: AnalyserNode | null = null
  private stream: MediaStream | null = null
  private ring = new Float32Array(0)
  private w = 0
  private floor = 1e-4      // slow-moving level of the room
  private recent = 1e-4     // faster-moving level, follows a ringing bar down
  private capturing = -1   // samples still to collect after a strike, or -1
  private strikeAt = 0
  private cooldown = 0      // samples to wait before listening for the next strike
  constructor(private opts: ListenerOptions) {}

  async start(deviceId?: string) {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { deviceId, echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
    })
    this.ctx = new AudioContext()
    const rate = this.ctx.sampleRate
    this.ring = new Float32Array(Math.ceil(rate * ((this.opts.seconds ?? 3) + (this.opts.preroll ?? 0.05) + 1)))
    // audio devices glitch for a moment as they start: don't take a strike in the first second
    this.cooldown = rate
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
    await this.ctx.audioWorklet.addModule(url)
    const src = this.ctx.createMediaStreamSource(this.stream)
    const tap = new AudioWorkletNode(this.ctx, 'ov-tap')
    this.analyser = this.ctx.createAnalyser()
    this.analyser.fftSize = 32768
    this.analyser.smoothingTimeConstant = 0.6
    src.connect(this.analyser)
    src.connect(tap)
    tap.port.onmessage = (e) => this.push(e.data as Float32Array)
  }

  stop() {
    this.stream?.getTracks().forEach((t) => t.stop())
    this.ctx?.close()
    this.ctx = null
    this.analyser = null
  }

  private push(block: Float32Array) {
    const rate = this.ctx!.sampleRate
    const n = this.ring.length
    let sum = 0
    for (let i = 0; i < block.length; i++) {
      this.ring[this.w] = block[i]
      this.w = (this.w + 1) % n
      sum += block[i] * block[i]
    }
    const rms = Math.sqrt(sum / block.length)
    this.opts.onLevel?.(rms, this.floor)
    if (this.capturing >= 0) {
      this.capturing -= block.length
      if (this.capturing < 0) this.finish(rate)
      return
    }
    const prevRecent = this.recent
    this.recent = 0.9 * this.recent + 0.1 * rms
    if (this.cooldown > 0) { this.cooldown -= block.length; return }
    // strike: a sudden jump, both above the room's noise and well above what was
    // just sounding (so a bar still ringing from the last strike doesn't re-trigger)
    if (rms > Math.max(8 * this.floor, 1.8 * prevRecent, 0.004)) {
      this.capturing = Math.floor(rate * (this.opts.seconds ?? 3))
      this.strikeAt = (this.w - block.length + n) % n
      return
    }
    if (rms < 3 * this.floor) this.floor = 0.995 * this.floor + 0.005 * rms
  }

  private finish(rate: number) {
    const n = this.ring.length
    const pre = Math.floor(rate * (this.opts.preroll ?? 0.05))
    const len = pre + Math.floor(rate * (this.opts.seconds ?? 3))
    const out = new Float32Array(len)
    const start = (this.strikeAt - pre + n) % n
    for (let i = 0; i < len; i++) out[i] = this.ring[(start + i) % n]
    this.capturing = -1
    this.cooldown = Math.floor(rate * 0.5)
    this.opts.onStrike(out, rate)
  }
}

export async function microphones(): Promise<MediaDeviceInfo[]> {
  const all = await navigator.mediaDevices.enumerateDevices()
  return all.filter((d) => d.kind === 'audioinput')
}
