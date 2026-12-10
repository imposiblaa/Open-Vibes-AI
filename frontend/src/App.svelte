<script lang="ts">
  import { api, type Project } from './lib/api'
  import { route, go } from './lib/router.svelte'
  import SetDashboard from './components/SetDashboard.svelte'
  import BarEditor from './components/BarEditor.svelte'
  import StrikeLab from './components/StrikeLab.svelte'
  import ModeViewer from './components/ModeViewer.svelte'
  import Files from './components/Files.svelte'
  import Tune from './components/Tune.svelte'

  let project = $state<Project | null>(null)
  let error = $state<string | null>(null)

  async function load() {
    try {
      project = await api.project()
      error = null
    } catch (e) {
      error = String(e)
    }
  }
  load()

  const note = $derived(route.note ?? project?.bars[0]?.note ?? null)
  const tabs = [
    { view: 'set', label: 'All bars' },
    { view: 'bar', label: 'Bar editor' },
    { view: 'strike', label: 'Strike lab' },
    { view: 'modes', label: 'Modes' },
    { view: 'files', label: 'Files' },
    { view: 'tune', label: 'Tune (mic)' },
  ]
</script>

<div class="shell">
  <header>
    <div class="brand">
      <svg width="26" height="26" viewBox="0 0 32 32"><rect x="3" y="7" width="26" height="5" rx="1.5" fill="#7aa2c4"/><rect x="6" y="15" width="20" height="5" rx="1.5" fill="#9cbad4"/><rect x="9" y="23" width="14" height="5" rx="1.5" fill="#bfd2e3"/></svg>
      <h1>Open Vibes</h1>
    </div>
    <nav>
      {#each tabs as t}
        <button class:active={route.view === t.view} onclick={() => go(t.view, t.view === 'set' ? null : note)}>
          {t.label}
        </button>
      {/each}
    </nav>
    {#if project}
      <div class="meta small muted">
        {project.material.name} · A4 = {project.a4} Hz · {project.family} cut ·
        {project.bars.length} bars
      </div>
    {/if}
  </header>

  <main>
    {#if error}
      <div class="panel bad">Couldn't reach the server: {error}</div>
    {:else if !project}
      <div class="muted">Loading…</div>
    {:else if route.view === 'set'}
      <SetDashboard {project} onchange={load} />
    {:else if note && route.view === 'bar'}
      {#key note}<BarEditor {project} {note} onchange={load} />{/key}
    {:else if note && route.view === 'strike'}
      {#key note}<StrikeLab {project} {note} />{/key}
    {:else if note && route.view === 'modes'}
      {#key note}<ModeViewer {project} {note} />{/key}
    {:else if note && route.view === 'tune'}
      {#key note}<Tune {project} {note} />{/key}
    {:else if note && route.view === 'files'}
      {#key note}<Files {project} {note} />{/key}
    {/if}
  </main>
</div>

<style>
  .shell { min-height: 100vh; display: flex; flex-direction: column; }
  header {
    display: flex; align-items: center; gap: 24px; padding: 10px 20px; background: var(--panel);
    border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 5;
  }
  .brand { display: flex; align-items: center; gap: 8px; }
  nav { display: flex; gap: 4px; }
  nav button { border: none; background: none; color: var(--muted); padding: 7px 12px; }
  nav button.active { background: var(--accent-soft); color: var(--accent); font-weight: 500; }
  .meta { margin-left: auto; }
  main { padding: 20px; max-width: 1400px; width: 100%; margin: 0 auto; }
</style>
