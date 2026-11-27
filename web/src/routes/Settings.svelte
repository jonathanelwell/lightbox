<script>
  import { app, CHANNELS, COLORS, saveSettings, setLights } from '../lib/state.svelte.js';

  let names = $state({});
  let latency = $state(0);
  let lockout = $state(10);
  let initialised = false;
  let saving = $state(false);
  let message = $state('');

  // Copy the server settings into the form once they've loaded.
  $effect(() => {
    if (app.settings && !initialised) {
      initialised = true;
      names = { ...app.settings.channels };
      latency = app.settings.audio_latency_ms;
      lockout = app.settings.button_lockout_s;
    }
  });

  async function save(ev) {
    ev.preventDefault();
    saving = true;
    message = '';
    try {
      await saveSettings({
        channels: names,
        audio_latency_ms: Number(latency) || 0,
        button_lockout_s: Math.max(0, Number(lockout) || 0),
      });
      names = { ...app.settings.channels };
      message = 'Saved';
    } catch (e) {
      message = 'Save failed: ' + e.message;
    } finally {
      saving = false;
    }
  }

  async function toggle(ch, on) {
    try {
      await setLights(ch, on);
    } catch (e) {
      alert(e.message);
    }
  }
</script>

<h1>Settings</h1>

{#if !app.settings}
  <p class="muted">Loading…</p>
{:else}
  <form class="card" onsubmit={save}>
    <h2>Channel names</h2>
    <div class="names">
      {#each CHANNELS as ch}
        <label>
          <span class="swatch" style:background={COLORS[ch - 1]}></span>
          <span class="muted">{ch}</span>
          <input bind:value={names[String(ch)]} maxlength="40" required />
        </label>
      {/each}
    </div>

    <h2>Audio latency</h2>
    <label class="latency">
      <input type="number" min="-2000" max="2000" step="10" bind:value={latency} /> ms
    </label>
    <p class="muted small">
      How long the speaker lags behind the player on the Pi. Positive values delay the lights to match.
      Adjust this if lights are consistently early or late during a show.
    </p>

    <h2>Show button</h2>
    <label class="latency">
      Lockout <input type="number" min="0" max="600" step="1" bind:value={lockout} /> seconds
    </label>
    <p class="muted small">
      After the button starts a show, further presses are ignored for this long. After that, a press stops the
      show, and the next press plays the next song in the queue. Stop in this web UI always works.
    </p>

    <div class="row">
      <button class="primary" type="submit" disabled={saving}>Save settings</button>
      {#if message}<span class={message === 'Saved' ? 'muted' : 'error'}>{message}</span>{/if}
    </div>
  </form>

  <div class="card">
    <h2>Test relays</h2>
    <p class="muted small">Switches the real lights. Stops any running show.</p>
    <div class="relays">
      {#each CHANNELS as ch}
        {@const on = !!app.status.channels?.[String(ch)]}
        <button class="relay" class:on style:--c={COLORS[ch - 1]} onclick={() => toggle(ch, !on)}>
          <span class="dot"></span>{app.settings.channels[String(ch)]}
        </button>
      {/each}
    </div>
    <div class="row">
      <button onclick={() => toggle(null, true)}>All on</button>
      <button onclick={() => toggle(null, false)}>All off</button>
    </div>
  </div>
{/if}

<style>
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; max-width: 760px; }
  h2 { font-size: 15px; margin: 4px 0 12px; }
  h2:not(:first-child) { margin-top: 22px; }
  .names { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px 16px; }
  .names label { display: flex; align-items: center; gap: 8px; }
  .names input { flex: 1; min-width: 0; }
  .swatch { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .latency input { width: 90px; }
  .small { font-size: 12px; }
  .row { display: flex; gap: 10px; align-items: center; margin-top: 14px; }
  .relays { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 8px; }
  .relay { display: flex; align-items: center; gap: 8px; justify-content: flex-start; padding: 10px 12px; }
  .dot { width: 12px; height: 12px; border-radius: 50%; background: #2a2f3d; flex: none; }
  .relay.on { border-color: var(--c); }
  .relay.on .dot { background: var(--c); box-shadow: 0 0 10px 2px var(--c); }
</style>
