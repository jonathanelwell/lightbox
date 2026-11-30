<script>
  import { onMount } from 'svelte';
  import { api } from './api.js';

  let volume = $state(null);   // null until loaded, or if the mixer can't be read
  let simulated = $state(false);
  let error = $state('');
  let lastAudible = 70;

  // Send at most one request at a time, always ending on the latest slider value.
  let inFlight = false;
  let pending = null;
  async function send(level) {
    pending = level;
    if (inFlight) return;
    inFlight = true;
    try {
      while (pending !== null) {
        const v = pending;
        pending = null;
        try {
          await api.setVolume(v);
          error = '';
        } catch (e) {
          error = e.message;
        }
      }
    } finally {
      inFlight = false;
    }
  }

  async function load() {
    try {
      const r = await api.getVolume();
      if (!inFlight) volume = r.volume;
      simulated = r.simulated;
      error = '';
    } catch (e) {
      error = e.message;
    }
  }

  function onInput(ev) {
    volume = Number(ev.currentTarget.value);
    if (volume > 0) lastAudible = volume;
    send(volume);
  }

  function toggleMute() {
    if (volume === null) return;
    volume = volume > 0 ? 0 : lastAudible;
    send(volume);
  }

  onMount(() => {
    load();
    // Pick up changes made from another device when this tab comes back into view.
    const onVisible = () => document.visibilityState === 'visible' && load();
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  });

  const icon = $derived(volume === 0 ? '🔇' : volume < 40 ? '🔈' : volume < 75 ? '🔉' : '🔊');
</script>

<div class="volume" title={simulated ? 'Volume (simulated: no ALSA mixer on this machine)' : 'Master volume'}>
  <button class="mute" onclick={toggleMute} disabled={volume === null}
          aria-label={volume === 0 ? 'Unmute' : 'Mute'}>{icon}</button>
  <input type="range" min="0" max="100" step="1" value={volume ?? 0} disabled={volume === null}
         oninput={onInput} aria-label="Master volume" />
  <span class="pct">{volume === null ? '—' : `${volume}%`}</span>
  {#if error}<span class="error" title={error}>!</span>{/if}
</div>

<style>
  .volume { display: flex; align-items: center; gap: 6px; font-size: 13px; }
  .mute { padding: 2px 6px; background: none; border: none; font-size: 16px; line-height: 1; cursor: pointer; }
  input[type='range'] { width: 110px; accent-color: var(--accent); }
  .pct { width: 3.2em; text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
</style>
