<script>
  import { onMount } from 'svelte';
  import { api, formatTime } from '../lib/api.js';
  import { analyzeAudio } from '../lib/peaks.js';
  import { app, playShow, stopShow } from '../lib/state.svelte.js';

  const ACCEPT = '.mp3,.wav,.ogg,.oga,.flac,.m4a,.aac,audio/*';

  let songs = $state([]);
  let loaded = $state(false);
  let error = $state('');
  let uploads = $state([]);
  let dragOver = $state(false);
  let renaming = $state(null);
  let renameValue = $state('');
  let fileInput;

  onMount(refresh);

  async function refresh() {
    try {
      songs = await api.listSongs();
      error = '';
    } catch (e) {
      error = e.message;
    }
    loaded = true;
  }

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

  function onDrop(ev) {
    ev.preventDefault();
    dragOver = false;
    if (ev.dataTransfer?.files?.length) handleFiles(ev.dataTransfer.files);
  }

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

  function focus(el) {
    el.focus();
    el.select();
  }
</script>

<h1>Songs</h1>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="drop" class:over={dragOver}
     ondragover={(e) => { e.preventDefault(); dragOver = true; }}
     ondragleave={() => (dragOver = false)}
     ondrop={onDrop}>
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
  <ul class="songs">
    {#each songs as song (song.id)}
      {@const live = app.status.playing && app.status.song_id === song.id}
      <li class:live>
        <div class="info">
          {#if renaming === song.id}
            <input class="rename" bind:value={renameValue} use:focus
                   onblur={() => finishRename(song)}
                   onkeydown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') renaming = null; }} />
          {:else}
            <a class="title" href="#/song/{song.id}">{song.title}</a>
          {/if}
          <span class="muted small">{formatTime(song.duration)}{live ? ` · playing ${formatTime(app.status.position)}` : ''}</span>
        </div>
        <div class="actions">
          {#if live}
            <button class="danger" onclick={stopShow}>■ Stop</button>
          {:else}
            <button onclick={() => play(song)} title="Run this show on the lights">✦ Play on lights</button>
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
  .drop { border: 2px dashed var(--border); border-radius: 12px; padding: 22px; text-align: center; margin-bottom: 14px;
          transition: border-color 0.15s, background 0.15s; }
  .drop.over { border-color: var(--accent); background: rgba(90, 212, 110, 0.06); }
  .drop p { margin: 4px 0; }
  .small { font-size: 12px; }
  .upload { display: flex; gap: 12px; align-items: center; padding: 8px 12px; margin-bottom: 6px;
            background: var(--panel); border: 1px solid var(--border); border-radius: 8px; font-size: 13px; }
  .upload.failed { border-color: #6b2a2a; }
  .songs { list-style: none; padding: 0; margin: 16px 0 0; display: flex; flex-direction: column; gap: 8px; }
  .songs li { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
              padding: 12px 14px; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; }
  .songs li.live { border-color: var(--accent); }
  .info { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .title { font-weight: 600; color: var(--text); text-decoration: none; font-size: 15px; }
  .title:hover { text-decoration: underline; }
  .rename { font-size: 15px; width: 320px; max-width: 100%; }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
</style>
