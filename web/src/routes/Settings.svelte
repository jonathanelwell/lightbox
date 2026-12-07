<script>
  import { app, CHANNELS, COLORS, saveSettings, setLights } from '../lib/state.svelte.js';

  let names = $state({});
  let offsets = $state({});
  let latency = $state(0);
  let lockout = $state(10);
  let debounceMs = $state(30);
  let minPressMs = $state(100);
  let afterShow = $state('off');
  let quiet = $state({ enabled: false, start: '22:00', end: '07:00' });
  let initialised = false;
  let saving = $state(false);
  let message = $state('');

  // Copy the server settings into the form once they've loaded.
  $effect(() => {
    if (app.settings && !initialised) {
      initialised = true;
      names = { ...app.settings.channels };
      offsets = { ...app.settings.channel_offsets_ms };
      latency = app.settings.audio_latency_ms;
      lockout = app.settings.button_lockout_s;
      debounceMs = app.settings.button_debounce_ms;
      minPressMs = app.settings.button_min_press_ms;
      afterShow = app.settings.after_show;
      quiet = { ...app.settings.quiet_hours };
    }
  });

  async function save(ev) {
    ev.preventDefault();
    saving = true;
    message = '';
    try {
      await saveSettings({
        channels: names,
        channel_offsets_ms: Object.fromEntries(
          CHANNELS.map((ch) => [String(ch), Math.round(Number(offsets[String(ch)]) || 0)])),
        audio_latency_ms: Number(latency) || 0,
        button_lockout_s: Math.max(0, Number(lockout) || 0),
        button_debounce_ms: Math.round(Number(debounceMs) || 0),
        button_min_press_ms: Math.round(Number(minPressMs) || 0),
        after_show: afterShow,
        quiet_hours: { ...quiet },
      });
      names = { ...app.settings.channels };
      offsets = { ...app.settings.channel_offsets_ms };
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
    <h2>Channels</h2>
    <div class="channels">
      <span></span><span class="muted small">Name</span><span class="muted small">Turn-on lead</span>
      {#each CHANNELS as ch}
        <span class="ch"><span class="swatch" style:background={COLORS[ch - 1]}></span><span class="muted">{ch}</span></span>
        <input bind:value={names[String(ch)]} maxlength="40" required aria-label="Channel {ch} name" />
        <label class="lead">
          <input type="number" min="-2000" max="2000" step="10" bind:value={offsets[String(ch)]}
                 aria-label="Channel {ch} turn-on lead" /> ms
        </label>
      {/each}
    </div>
    <p class="muted small">
      Turn-on lead switches a channel's relay on this many milliseconds early during shows, for lights that are
      slow to come on. It moves every ON edge for that channel, but not the OFF edges, and the sequences themselves
      aren't changed. The editor preview shows the timing as designed.
    </p>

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

    <div class="quiet">
      <label>Minimum press <input type="number" class="ms" min="0" max="3000" step="10" bind:value={minPressMs} /> ms</label>
      <label>Debounce <input type="number" class="ms" min="5" max="200" step="5" bind:value={debounceMs} /> ms</label>
    </div>
    <p class="muted small">
      To filter out false presses from noise or wiring, the button has to be held down for the minimum press
      time before it counts. The show reacts as soon as that time is reached, while you're still holding it.
      Typical deliberate presses last 100–300 ms. Debounce is how long the pin has to stay at a new level before
      a change is noticed at all. Every press is recorded in the
      <a href="#/history/button">button press log</a> with how long it was held.
    </p>

    <div class="quiet">
      <label><input type="checkbox" bind:checked={quiet.enabled} /> Quiet hours</label>
      <label>from <input type="time" bind:value={quiet.start} required disabled={!quiet.enabled} /></label>
      <label>to <input type="time" bind:value={quiet.end} required disabled={!quiet.enabled} /></label>
      {#if app.status.quiet_hours}<span class="badge">Quiet now</span>{/if}
    </div>
    <p class="muted small">
      During quiet hours the button can't start a show (it can still stop one that's playing). A window like
      22:00 to 07:00 runs past midnight. Play on lights in this web UI still works. Times are the Pi's clock,
      which reads {app.status.clock ?? '—'} now.
    </p>

    <h2>After a show</h2>
    <label class="latency">
      Lights
      <select bind:value={afterShow}>
        <option value="restore">Back to how they were before the show</option>
        <option value="on">All on</option>
        <option value="off">All off</option>
      </select>
    </label>
    <p class="muted small">
      Applies when a show finishes, or is stopped with the button or the Stop button here. MQTT ON/OFF and the
      All on / All off test buttons set the lights themselves instead.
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
  .channels { display: grid; grid-template-columns: auto minmax(0, 320px) auto; gap: 8px 14px; align-items: center;
              justify-content: start; }
  .ch { display: flex; align-items: center; gap: 8px; }
  .lead { display: flex; align-items: center; gap: 6px; color: var(--muted); }
  .lead input { width: 80px; }
  .swatch { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .latency input { width: 90px; }
  .quiet { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin-top: 14px; }
  .quiet label { display: flex; align-items: center; gap: 6px; }
  .quiet input[type='time']:disabled { opacity: 0.5; }
  .quiet input.ms { width: 80px; }
  .badge { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #2b2350; color: #c9b8ff; }
  .small { font-size: 12px; }
  .row { display: flex; gap: 10px; align-items: center; margin-top: 14px; }
  .relays { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 8px; }
  .relay { display: flex; align-items: center; gap: 8px; justify-content: flex-start; padding: 10px 12px; }
  .dot { width: 12px; height: 12px; border-radius: 50%; background: #2a2f3d; flex: none; }
  .relay.on { border-color: var(--c); }
  .relay.on .dot { background: var(--c); box-shadow: 0 0 10px 2px var(--c); }
</style>
