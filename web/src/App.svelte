<script>
  import { onMount } from 'svelte';
  import { formatTime } from './lib/api.js';
  import { app, loadSettings, startStatusPolling, stopShow } from './lib/state.svelte.js';
  import Library from './routes/Library.svelte';
  import Editor from './routes/Editor.svelte';
  import Settings from './routes/Settings.svelte';
  import History from './routes/History.svelte';
  import ButtonLog from './routes/ButtonLog.svelte';
  import VolumeControl from './lib/VolumeControl.svelte';

  function parseRoute() {
    const h = location.hash.replace(/^#/, '') || '/';
    const m = h.match(/^\/song\/([A-Za-z0-9]+)/);
    if (m) return { name: 'editor', id: m[1] };
    if (h.startsWith('/settings')) return { name: 'settings' };
    if (h.startsWith('/history/button')) return { name: 'buttonlog' };
    if (h.startsWith('/history')) return { name: 'history' };
    return { name: 'library' };
  }

  let route = $state(parseRoute());

  onMount(() => {
    const onHash = () => (route = parseRoute());
    window.addEventListener('hashchange', onHash);
    loadSettings().catch(() => {});
    const stopPolling = startStatusPolling();
    return () => {
      window.removeEventListener('hashchange', onHash);
      stopPolling();
    };
  });
</script>

<header>
  <a class="brand" href="#/">🎄 Lightbox</a>
  <nav>
    <a href="#/" class:active={route.name === 'library' || route.name === 'editor'}>Queue</a>
    <a href="#/history" class:active={route.name === 'history' || route.name === 'buttonlog'}>History</a>
    <a href="#/settings" class:active={route.name === 'settings'}>Settings</a>
  </nav>
  <div class="status">
    {#if app.offline}
      <span class="error">Controller offline</span>
    {:else if app.status.playing}
      <span class="live">● {app.status.title} · {formatTime(app.status.position)}</span>
      <span class="muted">
        {app.status.source === 'queue' ? 'started by button' : 'started manually'}{#if app.status.source === 'queue' && app.status.lockout_remaining > 0}{` · button locked ${Math.ceil(app.status.lockout_remaining)}s`}{/if}
      </span>
      <button class="danger" onclick={stopShow}>■ Stop</button>
    {/if}
    <VolumeControl />
  </div>
</header>

<main>
  {#if route.name === 'editor'}
    {#key route.id}<Editor id={route.id} />{/key}
  {:else if route.name === 'settings'}
    <Settings />
  {:else if route.name === 'history'}
    <History />
  {:else if route.name === 'buttonlog'}
    <ButtonLog />
  {:else}
    <Library />
  {/if}
</main>

<style>
  header { display: flex; align-items: center; gap: 24px; padding: 10px 20px; border-bottom: 1px solid var(--border);
           background: #0d1017; position: sticky; top: 0; z-index: 10; }
  .brand { font-weight: 700; font-size: 17px; color: var(--text); text-decoration: none; }
  nav { display: flex; gap: 4px; }
  nav a { padding: 6px 12px; border-radius: 8px; color: var(--muted); text-decoration: none; font-size: 14px; }
  nav a.active, nav a:hover { color: var(--text); background: var(--panel); }
  .status { margin-left: auto; display: flex; gap: 10px; align-items: center; font-size: 13px; }
  .live { color: var(--accent); }
  main { padding: 18px 20px 40px; max-width: 1600px; margin: 0 auto; }
</style>
