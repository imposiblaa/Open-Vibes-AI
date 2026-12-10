// Typed client for the Python server. Every call is a plain HTTP request with a
// JSON body; the shapes below mirror openvibes/server/app.py.

export interface ProfileD {
  kind: string
  length: number
  width: number
  thickness: number
  params: Record<string, any>
  samples?: { x: number[]; h: number[] }
}

export interface NearbyMode {
  family: string
  index: number
  freq: number
  partial: number
  cents_from_partial: number
}

export interface BarRow {
  note: string
  length: number
  width: number
  thickness: number
  targets: number[]
  ratios: number[]
  status: string
  freqs?: number[]
  errors_cents?: number[]
  min_thickness?: number
  nearby_modes?: NearbyMode[]
  kind?: string
  warnings?: string[]
  tunability?: Tunability | null
}

export interface Tunability {
  envelope_down_cents: number[]
  envelope_up_cents: number[]
  expected_error_std: number[]
  suggested_aim_cents: number[]
  fixable_fraction: number
  fixable_with_aim: number
  aim_applied: boolean
  cnc_targets: number[] | null
}

export interface Project {
  path: string
  out: string
  a4: number
  family: string
  material: { name: string; E_MPa: number; nu: number; density_kg_m3: number }
  machining: { min_thickness: number; tool_radius: number; end_margin: number; max_start_fraction: number }
  tolerance_cents: number
  use_3d: boolean
  strike: { mallet: string; at: number; offset_mm: number }
  mallets: Record<string, { name: string; mass_g: number; exponent: number; contact_ms: number }>
  bars: BarRow[]
}

export interface BarDetail extends BarRow {
  profile: ProfileD
  design: any | null
}

export interface Evaluation {
  freqs: number[]
  ratios: number[]
  targets?: number[]
  errors_cents?: number[]
  correction?: string
  correction_cents?: number[]
  nearby?: NearbyMode[]
  min_thickness: number
  min_concave_radius: number
  nodes_mm: number[]
  others: { family: string; index: number; freq: number }[]
  x: number[]
  h: number[]
  shapes: number[][]
  family_shapes?: Record<string, { freq: number; shape: number[] }[]>
  limits: { min_thickness: number; tool_radius: number }
}

export interface StrikeMode {
  freq: number
  family: string
  index: number
  level_db: number
  t60: number
  sigma: number
  amp: number
  phase: number
}

export interface StrikeData {
  modes: StrikeMode[]
  contact_ms: number
  peak_force: number
  force_t_ms: number[]
  force_N: number[]
  mallet: { name: string; mass_g: number; exponent: number; contact_ms: number }
  x_mm: number
  used_3d_freqs: boolean
  nodes: Record<string, number[]>
}

export interface Modes3D {
  vertices: number[]      // x, y, z per surface vertex (mm)
  quads: number[]         // 4 vertex indices per outer face
  modes: { freq: number; family: string; index: number; u: number[] }[]  // ux, uy, uz per vertex
}

export interface MeasuredPartial {
  partial: number
  target: number
  freq: number | null
  cents: number | null
  level_db: number | null
  t60: number | null
  q: number | null
}

export interface Analysis {
  time: number
  label: string | null
  partials: MeasuredPartial[]
  plan: { steps: { x_mm: number; depth_mm: number }[]; trim_mm: number; predicted_cents: number[]; notes: string[] } | null
  spectrum?: { f: number[]; db: number[] }
  designed?: boolean
}

export interface GrindPlan {
  steps: { x_mm: number; depth_mm: number }[]
  trim_mm: number
  start_cents: number[]
  predicted_cents: number[]
  notes: string[]
  text: string
}

export interface JobView {
  id: string
  kind: string
  title: string
  status: 'queued' | 'running' | 'done' | 'failed'
  log: string[]
  log_len: number
  error: string | null
  result: any
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`./api${path}`, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status} ${await res.text()}`)
  return res.json() as Promise<T>
}

export const api = {
  project: () => call<Project>('GET', '/project'),
  reload: () => call('POST', '/project/reload'),
  bar: (note: string) => call<BarDetail>('GET', `/bars/${note}`),
  evaluate: (note: string | null, profile: ProfileD, families = false) =>
    call<Evaluation>('POST', '/evaluate', { note, profile, families }),
  strike: (body: Record<string, unknown>) => call<StrikeData>('POST', '/strike', body),
  optimize: (note: string, use_3d = true, family?: string) =>
    call<{ job: string }>('POST', `/bars/${note}/optimize`, { use_3d, family }),
  save: (note: string, profile: ProfileD) => call<{ job: string }>('POST', `/bars/${note}/save`, { profile }),
  batch: (use_3d = true) => call<{ job: string }>('POST', `/batch?use_3d=${use_3d}`),
  grind: (note: string, measured: number[], allow_trim = true) =>
    call<GrindPlan>('POST', `/bars/${note}/grind`, { measured, allow_trim }),
  modes3d: (note: string) => call<Modes3D>('GET', `/bars/${note}/modes3d`),
  analyze: (note: string, rate: number, samples: Float32Array, label?: string, weights = [6, 2, 1], allow_trim = true) => {
    const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength)
    let bin = ''
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    return call<Analysis>('POST', `/bars/${note}/analyze`, { rate, samples_b64: btoa(bin), label, weights, allow_trim })
  },
  tuningLog: (note: string) => call<Analysis[]>('GET', `/bars/${note}/tuning_log`),
  clearTuningLog: (note: string) => call('DELETE', `/bars/${note}/tuning_log`),
  micDevices: () => call<{ available: boolean; error?: string; devices: { index: number; name: string; default: boolean }[] }>('GET', '/mic/devices'),
  files: (note: string) => call<string[]>('GET', `/bars/${note}/files`),
  fileUrl: (note: string, name: string) => `./api/bars/${note}/files/${name}`,
  setFileUrl: (name: string) => `./api/set/${name}`,
  setZipUrl: () => './api/set.zip',
}

/** Follow a job over a WebSocket; calls onUpdate with each new chunk of log. */
export function followJob(id: string, onUpdate: (v: JobView) => void): () => void {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const base = location.pathname.replace(/[^/]*$/, '')
  const ws = new WebSocket(`${proto}://${location.host}${base}api/jobs/${id}/ws`)
  ws.onmessage = (ev) => onUpdate(JSON.parse(ev.data))
  return () => ws.close()
}

/** The app's own microphone (read by the Python side through PortAudio). */
export function computerMic(note: string, device: string, weights: number[], trim: boolean, h: {
  onOpen?: () => void
  onLevel?: (rms: number, f: number[], db: number[]) => void
  onBusy?: () => void
  onAnalysis?: (a: Analysis) => void
  onError?: (e: string) => void
}) {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const base = location.pathname.replace(/[^/]*$/, '')
  const q = new URLSearchParams({ note, weights: weights.join(','), trim: String(trim) })
  if (device) q.set('device', device)
  const ws = new WebSocket(`${proto}://${location.host}${base}api/mic/ws?${q}`)
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data)
    if (m.type === 'open') h.onOpen?.()
    else if (m.type === 'level') h.onLevel?.(m.rms, m.f, m.db)
    else if (m.type === 'busy') h.onBusy?.()
    else if (m.type === 'analysis') h.onAnalysis?.(m.analysis)
    else if (m.type === 'error') h.onError?.(m.error)
  }
  ws.onerror = () => h.onError?.('lost the connection to the app')
  return { close: () => ws.close(), label: (text: string) => ws.readyState === 1 && ws.send(JSON.stringify({ label: text })) }
}

export const fmt = {
  hz: (f: number) => (f >= 1000 ? f.toFixed(1) : f.toFixed(2)),
  cents: (c: number) => `${c >= 0 ? '+' : ''}${c.toFixed(Math.abs(c) < 10 ? 2 : 0)}`,
  centsClass: (c: number | undefined) =>
    c === undefined ? '' : Math.abs(c) <= 2 ? 'good' : Math.abs(c) <= 5 ? 'warn' : 'bad',
}
