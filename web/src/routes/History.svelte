<script>
  import { onMount } from 'svelte';
  import { api, formatTime } from '../lib/api.js';
  import { app } from '../lib/state.svelte.js';
  import HistoryTabs from '../lib/HistoryTabs.svelte';

  let plays = $state([]);
  let total = $state(0);
  let error = $state('');
  let loaded = $state(false);

  const TRIGGERS = { button: 'Button', simulated_button: 'Simulated button', web: 'Web UI' };
  const STOPPED_BY = {
    button: 'the button', simulated_button: 'the simulated button', web: 'the web UI', mqtt: 'MQTT',
    relay_test: 'a relay test', song_deleted: 'deleting the song', replaced: 'another show starting',
  };

  async function load() {
    try {
      const r = await api.getPlays();
      plays = r.plays;
      total = r.total;
      error = '';
    } catch (e) {
      error = e.message;
    } finally {
      loaded = true;
    }
  }

  async function clearAll() {
    if (!confirm('Delete the whole play history?')) return;
    try {
      await api.clearPlays();
      await load();
    } catch (e) {
      alert(e.message);
    }
  }

  onMount(load);

  // Reload when a new entry is logged, so it shows up without refreshing.
  let lastKey = '';
  $effect(() => {
    const key = String(app.status.plays_logged ?? '');
    if (lastKey && key !== lastKey) load();
    lastKey = key;
  });

  function when(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return { date: iso, time: '' };
    return {
      date: d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }),
      time: d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' }),
    };
  }

  const pct = (p) => (p.song_duration > 0 ? Math.min(100, (p.played / p.song_duration) * 100) : 0);
  const finished = $derived(plays.filter((p) => p.result === 'finished').length);
</script>

<HistoryTabs active="shows" />

<div class="head">
  <h1>Play history</h1>
  <div class="actions">
    <a class="button" href={api.playsCsvUrl} download>Download CSV</a>
    <button class="danger-text" onclick={clearAll} disabled={!total}>Clear history</button>
  </div>
</div>

{#if error}
  <p class="error">Couldn't load the history: {error}</p>
{:else if !loaded}
  <p class="muted">Loading…</p>
{:else if !plays.length}
  <p class="muted">No shows have played yet. Each show is logged here when it ends.</p>
{:else}
  <p class="muted small">
    {total} show{total === 1 ? '' : 's'} logged{plays.length < total ? `, newest ${plays.length} shown` : ''} ·
    {finished} of {plays.length} played to the end. Times are in this device's timezone.
  </p>
  <div class="card">
    <table>
      <thead>
        <tr><th>When</th><th>Song</th><th>Started by</th><th>Played</th><th>Result</th></tr>
      </thead>
      <tbody>
        {#each plays as p, i (p.started_at + i)}
          {@const w = when(p.started_at)}
          <tr class:short={p.result !== 'finished'}>
            <td class="when"><span>{w.date}</span> <span class="muted">{w.time}</span></td>
            <td>{p.title}</td>
            <td>{TRIGGERS[p.trigger] ?? p.trigger}</td>
            <td class="played">
              <span class="num">{formatTime(p.played)} / {formatTime(p.song_duration)}</span>
              <span class="bar"><span style:width="{pct(p)}%"></span></span>
            </td>
            <td>
              {#if p.result === 'finished'}
                <span class="ok">✓ Played to the end</span>
              {:else if p.result === 'stopped'}
                Stopped by {STOPPED_BY[p.stopped_by] ?? p.stopped_by}
              {:else}
                <span class="error">Playback error</span>
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}

<style>
  .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
  .actions { display: flex; gap: 8px; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; font-weight: 600; color: var(--muted); padding: 10px 14px; border-bottom: 1px solid var(--border); }
  td { padding: 9px 14px; border-top: 1px solid #222838; white-space: nowrap; }
  tbody tr:first-child td { border-top: none; }
  .when span:first-child { margin-right: 4px; }
  .played { display: flex; align-items: center; gap: 10px; }
  .num { font-variant-numeric: tabular-nums; min-width: 84px; }
  .bar { width: 90px; height: 6px; border-radius: 3px; background: #2a2f3d; overflow: hidden; }
  .bar span { display: block; height: 100%; background: var(--accent); }
  tr.short .bar span { background: #d9a13b; }
  .ok { color: var(--accent); }
  .small { font-size: 12px; }
</style>
