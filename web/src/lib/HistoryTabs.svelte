<script>
  let { active } = $props();
</script>

<nav class="tabs">
  <a href="#/history" class:active={active === 'shows'}>Shows</a>
  <a href="#/history/button" class:active={active === 'button'}>Button presses</a>
</nav>

<style>
  .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--border); margin-bottom: 4px; }
  .tabs a { padding: 8px 14px; color: var(--muted); text-decoration: none; border-bottom: 2px solid transparent;
            margin-bottom: -1px; font-size: 14px; }
  .tabs a:hover { color: var(--text); }
  .tabs a.active { color: var(--text); border-bottom-color: var(--accent); }
</style>
