<script>
  import { onMount } from 'svelte';
  import { api } from '../lib/api.js';
  import HistoryTabs from '../lib/HistoryTabs.svelte';

  const LIVE_POLL_MS = 300;

  let presses = $state([]);
  let total = $state(0);
  let gpio = $state(true);
  let minPress = $state(100);
  let debounce = $state(30);
  let live = $state(null);        // { down, glitches, presses_logged }
  let error = $state('');
  let loaded = $state(false);

  const RESULTS = {
    started: 'Started a show',
    stopped: 'Stopped the show',
    locked: 'Ignored: lockout',
    quiet: 'Ignored: quiet hours',
    empty: 'Ignored: queue empty',
    error: 'Error',
    too_short: 'Too short, ignored',
  };

  async function load() {
    try {
      const r = await api.getPresses();
      presses = r.presses;
      total = r.total;
      gpio = r.gpio;
      minPress = r.min_press_ms;
      debounce = r.debounce_ms;
      live = r.button;
      error = '';
    } catch (e) {
      error = e.message;
    } finally {
      loaded = true;
    }
  }

  async function clearAll() {
    if (!confirm('Delete the whole button press log?')) return;
    try {
      await api.clearPresses();
      await load();
    } catch (e) {
      alert(e.message);
    }
  }

  // Fast status poll while this page is open: shows the pin live and picks up new presses.
  onMount(() => {
    let timer;
    let stopped = false;
    const poll = async () => {
      try {
        const st = await api.status();
        const b = st.button;
        if (live && b && b.presses_logged !== live.presses_logged) load();
        live = b;
      } catch { /* offline: keep the last state */ }
      if (!stopped) timer = setTimeout(poll, LIVE_POLL_MS);
    };
    load().then(poll);
    return () => { stopped = true; clearTimeout(timer); };
  });

  function when(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return { date: iso, time: '' };
    const ms = String(d.getMilliseconds()).padStart(3, '0');
    return {
      date: d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }),
      time: d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' })
        .replace(/(:\d\d)(?!.*:\d\d)/, `$1.${ms}`),
    };
  }

  const physical = $derived(presses.filter((p) => p.source === 'button'));
  const counted = $derived(physical.filter((p) => p.counted));
  const tooShort = $derived(physical.filter((p) => p.result === 'too_short').length);
  const shortest = $derived(counted.length ? Math.min(...counted.map((p) => p.duration_ms)) : null);
  const longest = $derived(counted.length ? Math.max(...counted.map((p) => p.duration_ms)) : null);
  // Bar scale: the minimum press sits at 1/3 of the bar.
  const barMax = $derived(Math.max(300, minPress * 3));
  const pct = (ms) => Math.min(100, (ms / barMax) * 100);
</script>

<HistoryTabs active="button" />

<div class="head">
  <h1>Button presses</h1>
  <div class="actions">
    <a class="button" href={api.pressesCsvUrl} download>Download CSV</a>
    <button class="danger-text" onclick={clearAll} disabled={!total}>Clear log</button>
  </div>
</div>

<div class="live card">
  {#if !gpio}
    <span class="muted">No physical button on this machine (GPIO not available). Simulated presses are still logged.</span>
  {:else}
    <span class="pin" class:down={live?.down}>{live?.down ? '● Pressed' : '○ Released'}</span>
    <span class="muted">Glitches since startup: <strong class:warn={live?.glitches > 0}>{live?.glitches ?? '—'}</strong></span>
  {/if}
  <span class="muted">Minimum press {minPress} ms · debounce {debounce} ms · <a href="#/settings">change</a></span>
</div>

{#if error}
  <p class="error">Couldn't load the press log: {error}</p>
{:else if !loaded}
  <p class="muted">Loading…</p>
{:else if !presses.length}
  <p class="muted">No presses yet. Every press of the show button is logged here, with how long it was held.</p>
{:else}
  <p class="muted small">
    {total} press{total === 1 ? '' : 'es'} logged{presses.length < total ? `, newest ${presses.length} shown` : ''}
    {#if physical.length}
      · {counted.length} counted, {tooShort} too short{counted.length ? ` · counted presses held ${shortest}–${longest} ms` : ''}
    {/if}
  </p>
  <div class="card table">
    <table>
      <thead>
        <tr><th>When</th><th>Held</th><th>Result</th><th title="Low blips shorter than the debounce since the previous entry">Glitches before</th></tr>
      </thead>
      <tbody>
        {#each presses as p, i (p.at + i)}
          {@const w = when(p.at)}
          <tr class:ignored={!p.counted}>
            <td class="when"><span>{w.date}</span> <span class="muted">{w.time}</span></td>
            <td>
              {#if p.duration_ms == null}
                <span class="muted">—</span>
              {:else}
                <div class="held">
                  <span class="num">{p.duration_ms} ms</span>
                  <span class="bar">
                    <span class="fill" style:width="{pct(p.duration_ms)}%"></span>
                    <span class="min" style:left="{pct(minPress)}%" title="Minimum press ({minPress} ms)"></span>
                  </span>
                </div>
              {/if}
            </td>
            <td>
              {#if p.stuck}<span class="error">Stuck low (held {Math.round(p.duration_ms / 1000)} s+)</span>
              {:else}{RESULTS[p.result] ?? p.result}{/if}
              {#if p.source === 'simulated'}<span class="tag">simulated</span>{/if}
            </td>
            <td class="num" class:warn={p.glitches_before > 0}>{p.glitches_before || ''}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  <p class="muted small">
    Lots of glitches or very short presses you didn't make usually mean electrical noise: try a stronger pull-up
    (e.g. 4.7 kΩ to 3.3 V), a 100 nF capacitor from the pin to ground, and shorter or twisted wire to the button.
  </p>
{/if}

<style>
  .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
  .actions { display: flex; gap: 8px; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; }
  .live { display: flex; flex-wrap: wrap; gap: 8px 22px; align-items: center; padding: 10px 14px; font-size: 13px;
          margin-bottom: 12px; }
  .pin { font-weight: 600; color: var(--muted); min-width: 90px; }
  .pin.down { color: #f2b84b; }
  .warn { color: #f2b84b; }
  .table { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; font-weight: 600; color: var(--muted); padding: 10px 14px; border-bottom: 1px solid var(--border); }
  td { padding: 8px 14px; border-top: 1px solid #222838; white-space: nowrap; }
  tbody tr:first-child td { border-top: none; }
  tr.ignored td:not(:last-child) { color: var(--muted); }
  .when span:first-child { margin-right: 4px; }
  .held { display: flex; align-items: center; gap: 10px; }
  .num { font-variant-numeric: tabular-nums; min-width: 64px; }
  .bar { position: relative; width: 120px; height: 6px; border-radius: 3px; background: #2a2f3d; }
  .fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 3px; background: var(--accent); }
  tr.ignored .fill { background: #d9a13b; }
  .min { position: absolute; top: -3px; bottom: -3px; width: 2px; background: #fff; opacity: 0.7; }
  .tag { margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 999px; background: #2a2f3d; color: var(--muted); }
  .small { font-size: 12px; }
</style>
