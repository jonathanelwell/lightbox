<script>
  import { onMount } from 'svelte';
  import { api, formatTime } from '../lib/api.js';
  import { analyzeAudio } from '../lib/peaks.js';
  import { app, playShow, stopShow, pressButton } from '../lib/state.svelte.js';

  const ACCEPT = '.mp3,.wav,.ogg,.oga,.flac,.m4a,.aac,audio/*';

  let songs = $state([]);         // queue order, each with `enabled`
  let nextId = $state(null);
  let loaded = $state(false);
  let error = $state('');
  let uploads = $state([]);
  let dragOver = $state(false);
  let renaming = $state(null);
  let renameValue = $state('');
  let dragId = $state(null);      // row being reordered
  let dropIdx = $state(-1);
  let armedId = $state(null);     // row whose drag handle is held
  let buttonMsg = $state('');
  let fileInput;

  onMount(refresh);

  // Re-read the queue when the button (or anyone) moves it on.
  $effect(() => {
    const serverNext = app.status.queue_next?.id ?? null;
    if (loaded && serverNext !== nextId) refresh();
  });

  async function refresh() {
    try {
      const q = await api.getQueue();
      songs = q.items;
      nextId = q.next;
      error = '';
    } catch (e) {
      error = e.message;
    }
    loaded = true;
  }

  async function saveQueue(order, enabled) {
    try {
      const q = await api.saveQueue(order, enabled);
      songs = q.items;
      nextId = q.next;
    } catch (e) {
      alert('Could not save queue: ' + e.message);
      refresh();
    }
  }

  function move(from, to) {
    if (to < 0 || to >= songs.length || from === to) return;
    const order = songs.map((s) => s.id);
    const [id] = order.splice(from, 1);
    order.splice(to, 0, id);
    songs = order.map((sid) => songs.find((s) => s.id === sid)); // optimistic
    saveQueue(order, null);
  }

  function toggleEnabled(song) {
    saveQueue(null, { [song.id]: !song.enabled });
  }

  async function setNext(song) {
    try {
      const q = await api.setQueueNext(song.id);
      songs = q.items;
      nextId = q.next;
    } catch (e) {
      alert(e.message);
    }
  }

  // ---------- drag to reorder (only from the handle) ----------
  function onDragStart(ev, song) {
    dragId = song.id;
    ev.dataTransfer.effectAllowed = 'move';
    ev.dataTransfer.setData('text/plain', song.id);
  }
  function onDragOverRow(ev, idx) {
    if (!dragId) return;
    ev.preventDefault();
    const r = ev.currentTarget.getBoundingClientRect();
    dropIdx = ev.clientY < r.top + r.height / 2 ? idx : idx + 1;
  }
  function onDropRow(ev) {
    if (!dragId) return;
    ev.preventDefault();
    const from = songs.findIndex((s) => s.id === dragId);
    let to = dropIdx > from ? dropIdx - 1 : dropIdx;
    endDrag();
    move(from, to);
  }
  function endDrag() {
    dragId = null;
    dropIdx = -1;
    armedId = null;
  }

  // ---------- uploads ----------
  async function handleFiles(fileList) {
    for (const file of Array.from(fileList)) {
      uploads.push({ name: file.name, stage: 'Analyzing…', failed: false });
      const item = uploads[uploads.length - 1];
      try {
        const { duration, peaks } = await analyzeAudio(file);
        const title = file.name.replace(/\.[^.]+$/, '');
        await api.uploadSong(file, title, duration, peaks, (p) => (item.stage = `Uploading ${Math.round(p * 100)}%`));
        uploads.splice(uploads.indexOf(item), 1);
        await refresh();
      } catch (e) {
        item.stage = 'Failed: ' + e.message;
        item.failed = true;
      }
    }
  }

  function onDropFiles(ev) {
    if (dragId) return;
    ev.preventDefault();
    dragOver = false;
    if (ev.dataTransfer?.files?.length) handleFiles(ev.dataTransfer.files);
  }

  // ---------- row actions ----------
  function startRename(song) {
    renaming = song.id;
    renameValue = song.title;
  }

  async function finishRename(song) {
    const title = renameValue.trim();
    renaming = null;
    if (!title || title === song.title) return;
    try {
      await api.renameSong(song.id, title);
      await refresh();
    } catch (e) {
      alert('Rename failed: ' + e.message);
    }
  }

  async function remove(song) {
    if (!confirm(`Delete "${song.title}" and its sequence? This can't be undone.`)) return;
    try {
      await api.deleteSong(song.id);
      await refresh();
    } catch (e) {
      alert('Delete failed: ' + e.message);
    }
  }

  async function play(song) {
    try {
      await playShow(song.id);
    } catch (e) {
      alert('Could not start show: ' + e.message);
    }
  }

  async function simulatePress() {
    try {
      const result = await pressButton();
      const remaining = app.status.lockout_remaining;
      buttonMsg = {
        started: `Started “${app.status.title}”`,
        stopped: 'Stopped the show',
        locked: `Ignored: locked for ${remaining ?? 0}s more`,
        empty: 'Nothing to play: no songs are in the queue',
        quiet: 'Ignored: quiet hours (change them in Settings)',
      }[result] || result;
      await refresh();
    } catch (e) {
      buttonMsg = 'Failed: ' + e.message;
    }
  }

  function focus(el) {
    el.focus();
    el.select();
  }

  const nextTitle = $derived(songs.find((s) => s.id === nextId)?.title);
</script>

<div class="head">
  <h1>Show queue</h1>
  <div class="button-panel">
    <span class="muted">Next button press plays:</span>
    <strong>{nextTitle ?? '—'}</strong>
    {#if app.status.quiet_hours}
      <a class="quiet" href="#/settings" title="The button can't start a show right now">🌙 Quiet hours: button off</a>
    {/if}
    <button onclick={simulatePress} title="Does exactly what the physical button does">◉ Simulate button press</button>
    {#if buttonMsg}<span class="muted small">{buttonMsg}</span>{/if}
  </div>
</div>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="drop" class:over={dragOver}
     ondragover={(e) => { if (dragId) return; e.preventDefault(); dragOver = true; }}
     ondragleave={() => (dragOver = false)}
     ondrop={onDropFiles}>
  <p>Drop audio files here, or <button class="link" onclick={() => fileInput.click()}>choose files</button></p>
  <p class="muted small">MP3, WAV, OGG, FLAC or M4A, up to 60 MB each</p>
  <input bind:this={fileInput} type="file" accept={ACCEPT} multiple hidden
         onchange={(e) => { handleFiles(e.currentTarget.files); e.currentTarget.value = ''; }} />
</div>

{#each uploads as u}
  <div class="upload" class:failed={u.failed}>
    <span>{u.name}</span><span class="muted">{u.stage}</span>
    {#if u.failed}<button onclick={() => uploads.splice(uploads.indexOf(u), 1)}>Dismiss</button>{/if}
  </div>
{/each}

{#if error}
  <p class="error">Could not load songs: {error}</p>
{:else if loaded && !songs.length}
  <p class="muted">No songs yet. Upload one to start building a show.</p>
{/if}

{#if songs.length}
  <p class="muted small hint">
    The button plays songs in this order, skipping ones not ticked “In queue”, and loops back to the top.
    Drag ⠿ or use ↑↓ to reorder.
  </p>
  <ul class="songs">
    {#each songs as song, idx (song.id)}
      {@const live = app.status.playing && app.status.song_id === song.id}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <li class:live class:off={!song.enabled} class:dragging={dragId === song.id}
          class:drop-before={dropIdx === idx} class:drop-after={dropIdx === idx + 1 && idx === songs.length - 1}
          draggable={armedId === song.id}
          ondragstart={(e) => onDragStart(e, song)}
          ondragover={(e) => onDragOverRow(e, idx)}
          ondrop={onDropRow}
          ondragend={endDrag}>
        <div class="order">
          <span class="handle" title="Drag to reorder"
                onpointerdown={() => (armedId = song.id)} onpointerup={() => (armedId = null)}>⠿</span>
          <span class="pos">{idx + 1}</span>
          <div class="arrows">
            <button onclick={() => move(idx, idx - 1)} disabled={idx === 0} title="Move up">↑</button>
            <button onclick={() => move(idx, idx + 1)} disabled={idx === songs.length - 1} title="Move down">↓</button>
          </div>
        </div>
        <label class="enabled" title="Include in the button's queue">
          <input type="checkbox" checked={song.enabled} onchange={() => toggleEnabled(song)} /> In queue
        </label>
        <div class="info">
          {#if renaming === song.id}
            <input class="rename" bind:value={renameValue} use:focus
                   onblur={() => finishRename(song)}
                   onkeydown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') renaming = null; }} />
          {:else}
            <span class="title-row">
              <a class="title" href="#/song/{song.id}">{song.title}</a>
              {#if song.id === nextId}<span class="badge">Up next</span>{/if}
            </span>
          {/if}
          <span class="muted small" title={song.length < song.duration - 0.01 ? `Trimmed from ${formatTime(song.duration)}` : undefined}>{formatTime(song.length ?? song.duration)}{song.length < song.duration - 0.01 ? ' ✂' : ''}{live ? ` · playing ${formatTime(app.status.position)}` : ''}</span>
        </div>
        <div class="actions">
          {#if song.id !== nextId && song.enabled}
            <button onclick={() => setNext(song)} title="Play this on the next button press">Set as next</button>
          {/if}
          {#if live}
            <button class="danger" onclick={stopShow}>■ Stop</button>
          {:else}
            <button onclick={() => play(song)} title="Run this show now (doesn't change the queue)">✦ Play on lights</button>
          {/if}
          <a class="button primary" href="#/song/{song.id}">Edit sequence</a>
          <button onclick={() => startRename(song)}>Rename</button>
          <button class="danger-text" onclick={() => remove(song)}>Delete</button>
        </div>
      </li>
    {/each}
  </ul>
{/if}

<style>
  .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
  .head h1 { margin: 4px 0; }
  .quiet { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #2b2350; color: #c9b8ff;
           text-decoration: none; }
  .button-panel { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; background: var(--panel);
                  border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; }
  .drop { border: 2px dashed var(--border); border-radius: 12px; padding: 22px; text-align: center; margin-bottom: 14px;
          transition: border-color 0.15s, background 0.15s; }
  .drop.over { border-color: var(--accent); background: rgba(90, 212, 110, 0.06); }
  .drop p { margin: 4px 0; }
  .small { font-size: 12px; }
  .hint { margin: 12px 0 6px; }
  .upload { display: flex; gap: 12px; align-items: center; padding: 8px 12px; margin-bottom: 6px;
            background: var(--panel); border: 1px solid var(--border); border-radius: 8px; font-size: 13px; }
  .upload.failed { border-color: #6b2a2a; }
  .songs { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
  .songs li { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; position: relative;
              padding: 10px 14px; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; }
  .songs li.live { border-color: var(--accent); }
  .songs li.off .info { opacity: 0.45; }
  .songs li.dragging { opacity: 0.4; }
  .songs li.drop-before::before, .songs li.drop-after::after {
    content: ''; position: absolute; left: 0; right: 0; height: 3px; background: #3d6fd6; border-radius: 2px; }
  .songs li.drop-before::before { top: -6px; }
  .songs li.drop-after::after { bottom: -6px; }
  .order { display: flex; align-items: center; gap: 8px; }
  .handle { cursor: grab; color: var(--muted); font-size: 18px; padding: 0 2px; user-select: none; touch-action: none; }
  .pos { color: var(--muted); width: 20px; text-align: right; font-variant-numeric: tabular-nums; }
  .arrows { display: flex; gap: 2px; }
  .arrows button { padding: 2px 7px; }
  .enabled { display: flex; align-items: center; gap: 5px; font-size: 12px; color: var(--muted); white-space: nowrap; }
  .info { display: flex; flex-direction: column; gap: 3px; min-width: 0; flex: 1; }
  .title-row { display: flex; align-items: center; gap: 8px; }
  .title { font-weight: 600; color: var(--text); text-decoration: none; font-size: 15px; }
  .title:hover { text-decoration: underline; }
  .badge { font-size: 11px; padding: 1px 7px; border-radius: 10px; background: #1f6f35; color: #d6ffd9; }
  .rename { font-size: 15px; width: 320px; max-width: 100%; }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
</style>
