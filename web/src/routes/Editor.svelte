<script module>
  // Copied sequence section, shared by every editor instance so you can paste into another song.
  // { len, ch0, ch1, items: [{ ch, s, e }] relative to the start, overwrite }
  let clipboard = null;
</script>

<script>
  import { onMount, onDestroy, tick } from 'svelte';
  import { api, formatTime } from '../lib/api.js';
  import { app, channelName, CHANNELS, COLORS, playShow, stopShow } from '../lib/state.svelte.js';
  import * as TL from '../lib/timeline.js';

  let { id } = $props();

  const MIN_BLOCK = 0.02;      // seconds
  const MIN_PLAY = 1;          // shortest trimmed song (s); the server checks this too
  const FADES = [0, 0.5, 1, 2, 3, 5, 8];
  const MAX_PPS = 2000;        // max zoom, pixels per second
  const UNDO_LIMIT = 100;

  // ---------- reactive UI state ----------
  let song = $state(null);
  let loadError = $state('');
  let bpm = $state(null);
  let beatOffset = $state(0);  // seconds
  let subdivision = $state(4);
  let snapOn = $state(true);
  let follow = $state(true);
  let recording = $state(false);
  let playing = $state(false);
  let currentTime = $state(0);
  let pps = $state(100);
  let bulbs = $state(Array(8).fill(false));
  let selCount = $state(0);
  let dirty = $state(false);
  let saving = $state(false);
  let saveError = $state('');
  let canUndo = $state(false);
  let canRedo = $state(false);
  let tapOffsetMs = $state(loadTapOffset());
  let regionInfo = $state(null);   // reactive copy of `region` for the toolbar
  let hasClip = $state(!!clipboard);
  let clipMsg = $state('');
  let clipMsgTimer;
  // Trim (audio-file seconds). Blocks stay in audio-file time, so trimming never moves them.
  let trimStart = $state(0);
  let trimEnd = $state(0);
  let fadeIn = $state(0);
  let fadeOut = $state(0);
  let trimDirty = $state(false);
  let trimMsg = $state('');
  let outsideCount = $state(0);  // blocks wholly in the trimmed-off audio
  let trimCount = 0;
  let trimTimer;
  let trimMsgTimer;
  let stopAtTrimEnd = false;     // preview: pause at the trim end (set when play starts before it)

  // ---------- non-reactive editor model (redrawn explicitly) ----------
  let peaks = null;
  let blocks = [];             // { id, ch, s, e } in seconds
  let nextId = 1;
  let selected = new Set();
  let region = null;           // highlighted section { a, b, ch0, ch1 }: seconds, channel range
  const pending = {};          // live recording: ch -> start (s)
  let undoStack = [];
  let redoStack = [];
  let drag = null;
  let changeCount = 0;
  let saveTimer;

  let audio = $state();
  let canvas = $state();
  let wrap = $state();
  let scrollbar = $state();
  let viewWidth = 0;
  let dpr = 1;
  let drawQueued = false;
  let rafId = 0;

  const duration = $derived(song?.duration ?? 0);
  const isTrimmed = $derived(trimStart > 0.0005 || trimEnd < duration - 0.0005 || fadeIn > 0 || fadeOut > 0);
  const showOnPi = $derived(app.status.playing && app.status.song_id === id);

  function loadTapOffset() {
    try { return Number(localStorage.getItem('lightbox.tapOffsetMs')) || 0; } catch { return 0; }
  }
  function storeTapOffset() {
    try { localStorage.setItem('lightbox.tapOffsetMs', String(tapOffsetMs || 0)); } catch { /* ignore */ }
  }

  // ---------- loading & saving ----------
  onMount(() => {
    (async () => {
      try {
        const [s, p, seq] = await Promise.all([api.getSong(id), api.getPeaks(id), api.getSequence(id)]);
        peaks = p;
        bpm = seq.bpm;
        beatOffset = (seq.beat_offset || 0) / 1000;
        subdivision = seq.subdivision || 4;
        blocks = [];
        for (const ch of CHANNELS) {
          for (const [s0, e0] of seq.channels[String(ch)] || []) {
            blocks.push({ id: nextId++, ch, s: s0 / 1000, e: e0 / 1000 });
          }
        }
        trimStart = s.trim_start || 0;
        trimEnd = s.trim_end ?? s.duration;
        fadeIn = s.fade_in || 0;
        fadeOut = s.fade_out || 0;
        song = s;
        countOutside();
        await tick();
        resize();
        fit();
        seek(trimStart);
      } catch (e) {
        loadError = e.message;
      }
    })();

    const ro = new ResizeObserver(() => resize());
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => {
      ro.disconnect();
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('beforeunload', onBeforeUnload);
    };

    function resize() {
      if (!wrap || !canvas) return;
      ro.observe(wrap);
      dpr = window.devicePixelRatio || 1;
      viewWidth = wrap.clientWidth;
      canvas.width = Math.round(viewWidth * dpr);
      canvas.height = Math.round(TL.HEIGHT * dpr);
      canvas.style.width = viewWidth + 'px';
      canvas.style.height = TL.HEIGHT + 'px';
      if (pps < minPps()) pps = minPps();
      requestDraw();
    }
  });

  onDestroy(() => {
    cancelAnimationFrame(rafId);
    if (dirty || trimDirty) save();
  });

  function onBeforeUnload(ev) {
    if (dirty || trimDirty) { save(); ev.preventDefault(); }
  }

  function toSequence() {
    const channels = {};
    for (const ch of CHANNELS) channels[String(ch)] = [];
    for (const b of [...blocks].sort((a, b2) => a.s - b2.s)) {
      channels[String(b.ch)].push([Math.round(b.s * 1000), Math.round(b.e * 1000)]);
    }
    return {
      version: 1,
      bpm: validBpm(),
      beat_offset: Math.round((beatOffset || 0) * 1000),
      subdivision,
      channels,
    };
  }

  function changed() {
    changeCount++;
    dirty = true;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 1500);
    countOutside();
    updateBulbs();
    requestDraw();
  }

  async function save() {
    clearTimeout(saveTimer);
    clearTimeout(trimTimer);
    if ((!dirty && !trimDirty) || !song) return;
    saving = true;
    try {
      if (trimDirty) {
        const at = trimCount;
        song = await api.updateSong(id, {
          trim_start: round3(trimStart),
          trim_end: trimEnd >= duration - 0.005 ? null : round3(trimEnd),
          fade_in: fadeIn,
          fade_out: fadeOut,
        });
        if (trimCount === at) trimDirty = false;
      }
      if (dirty) {
        const at = changeCount;
        await api.saveSequence(id, toSequence());
        if (changeCount === at) dirty = false;
      }
      saveError = '';
    } catch (e) {
      saveError = e.message;
    } finally {
      saving = false;
    }
  }

  // ---------- model helpers ----------
  const clampT = (t) => Math.max(0, Math.min(duration, t));
  const round3 = (t) => Math.round(t * 1000) / 1000;

  function serialize() {
    return blocks.map((b) => [b.ch, b.s, b.e]);
  }
  function pushUndo(snapshot = serialize()) {
    undoStack.push(snapshot);
    if (undoStack.length > UNDO_LIMIT) undoStack.shift();
    redoStack = [];
    canUndo = true;
    canRedo = false;
  }
  function restore(snapshot) {
    blocks = snapshot.map(([ch, s, e]) => ({ id: nextId++, ch, s, e }));
    setSelection([]);
    setRegion(null);
  }
  function undo() {
    if (!undoStack.length) return;
    redoStack.push(serialize());
    restore(undoStack.pop());
    canUndo = undoStack.length > 0;
    canRedo = true;
    changed();
  }
  function redo() {
    if (!redoStack.length) return;
    undoStack.push(serialize());
    restore(redoStack.pop());
    canUndo = true;
    canRedo = redoStack.length > 0;
    changed();
  }

  /** Sort, clamp, drop tiny blocks and merge overlapping blocks within each lane. */
  function normalize() {
    const out = [];
    for (const ch of CHANNELS) {
      const lane = blocks
        .filter((b) => b.ch === ch)
        .map((b) => ({ ...b, s: clampT(b.s), e: clampT(b.e) }))
        .filter((b) => b.e - b.s >= MIN_BLOCK)
        .sort((a, b) => a.s - b.s);
      for (const b of lane) {
        const last = out[out.length - 1];
        if (last && last.ch === ch && b.s <= last.e) {
          last.e = Math.max(last.e, b.e);
          if (selected.has(b.id)) selected.add(last.id);
        } else {
          out.push(b);
        }
      }
    }
    blocks = out;
    setSelection([...selected].filter((sid) => out.some((b) => b.id === sid)));
  }

  function setSelection(ids) {
    selected = new Set(ids);
    selCount = selected.size;
    requestDraw();
  }

  // ---------- region selection & clipboard ----------
  function setRegion(r) {
    region = r;
    regionInfo = r ? { ...r } : null;
    requestDraw();
  }

  /** Cut every block in channels ch0..ch1 at a and b and drop the parts in between. */
  function clearRange(a, b, ch0, ch1) {
    const out = [];
    for (const bl of blocks) {
      if (bl.ch < ch0 || bl.ch > ch1 || bl.e <= a || bl.s >= b) { out.push(bl); continue; }
      if (bl.s < a) out.push({ id: nextId++, ch: bl.ch, s: bl.s, e: a });
      if (bl.e > b) out.push({ id: nextId++, ch: bl.ch, s: b, e: bl.e });
    }
    blocks = out;
  }

  /** The highlighted region (clipped to its edges), or else the selected blocks, as a clip. */
  function makeClip() {
    if (region) {
      const { a, b, ch0, ch1 } = region;
      const items = blocks
        .filter((bl) => bl.ch >= ch0 && bl.ch <= ch1 && bl.e > a && bl.s < b)
        .map((bl) => ({ ch: bl.ch, s: Math.max(bl.s, a) - a, e: Math.min(bl.e, b) - a }));
      return { len: b - a, ch0, ch1, items, overwrite: true };
    }
    const sel = blocks.filter((bl) => selected.has(bl.id));
    if (!sel.length) return null;
    const a = Math.min(...sel.map((bl) => bl.s));
    const b = Math.max(...sel.map((bl) => bl.e));
    return {
      len: b - a,
      ch0: Math.min(...sel.map((bl) => bl.ch)),
      ch1: Math.max(...sel.map((bl) => bl.ch)),
      items: sel.map((bl) => ({ ch: bl.ch, s: bl.s - a, e: bl.e - a })),
      overwrite: false,
    };
  }

  function flash(msg) {
    clipMsg = msg;
    clearTimeout(clipMsgTimer);
    clipMsgTimer = setTimeout(() => (clipMsg = ''), 2500);
  }

  const describe = (clip) =>
    `${clip.items.length} block${clip.items.length === 1 ? '' : 's'}, ${clip.len.toFixed(2)} s`;

  function copy() {
    const clip = makeClip();
    if (!clip) return false;
    clipboard = clip;
    hasClip = true;
    flash(`Copied ${describe(clip)}`);
    return true;
  }

  function cut() {
    if (!copy()) return;
    if (region) clearRegion();
    else deleteSelected();
    flash(`Cut ${describe(clipboard)}`);
  }

  /** Delete what's inside the highlighted region, trimming blocks that cross its edges. */
  function clearRegion() {
    if (!region) return;
    pushUndo();
    clearRange(region.a, region.b, region.ch0, region.ch1);
    setSelection([]);
    normalize();
    changed();
  }

  /** Paste a clip starting at time `at`. A region clip replaces what was there; blocks merge in. */
  function pasteClip(clip, at) {
    if (!clip) return false;
    const p = clampT(snap(at));
    if (p >= duration) { flash('Nothing pasted: the paste point is at the end of the song'); return false; }
    pushUndo();
    if (clip.overwrite) clearRange(p, p + clip.len, clip.ch0, clip.ch1);
    const ids = [];
    for (const it of clip.items) {
      const b = { id: nextId++, ch: it.ch, s: p + it.s, e: p + it.e };
      blocks.push(b);
      ids.push(b.id);
    }
    selected = new Set(ids);
    normalize();
    if (clip.overwrite) {
      setSelection([]);
      setRegion({ a: p, b: Math.min(duration, p + clip.len), ch0: clip.ch0, ch1: clip.ch1 });
    } else {
      setRegion(null);
    }
    changed();
    return true;
  }

  function paste() {
    if (!clipboard || !pasteClip(clipboard, currentTime)) return;
    flash(`Pasted ${describe(clipboard)} at ${formatTime(clampT(snap(currentTime)), 2)}`);
  }

  /** Paste a copy of the region (or selected blocks) straight after itself. */
  function duplicate() {
    const clip = makeClip();
    if (!clip) return;
    const end = region ? region.b : clip.len + Math.min(...blocks.filter((bl) => selected.has(bl.id)).map((bl) => bl.s));
    if (!pasteClip(clip, end)) return;
    flash(`Duplicated ${describe(clip)}`);
  }

  function deleteSelected() {
    if (region) { clearRegion(); return; }
    if (!selected.size) return;
    pushUndo();
    blocks = blocks.filter((b) => !selected.has(b.id));
    setSelection([]);
    changed();
  }

  function clearChannel(ch) {
    if (!blocks.some((b) => b.ch === ch)) return;
    if (!confirm(`Remove all blocks from "${channelName(ch)}"?`)) return;
    pushUndo();
    blocks = blocks.filter((b) => b.ch !== ch);
    setSelection([]);
    changed();
  }

  // ---------- trim ----------
  /** Set the trim start and/or end (null = keep), keeping at least MIN_PLAY and room for the fades. */
  function setTrim(s, e) {
    const moving = s != null && e == null ? 'start' : e != null && s == null ? 'end' : null;
    s = clampT(s ?? trimStart);
    e = clampT(e ?? trimEnd);
    const min = Math.min(duration, Math.max(MIN_PLAY, fadeIn + fadeOut));
    if (e - s < min) {
      if (moving === 'start') s = Math.max(0, e - min);
      else if (moving === 'end') e = Math.min(duration, s + min);
      else { s = 0; e = duration; }
    }
    trimStart = round3(s);
    trimEnd = round3(e);
    trimChanged();
  }

  function setFade(which, v) {
    v = Number(v) || 0;
    const room = trimEnd - trimStart - (which === 'in' ? fadeOut : fadeIn);
    v = Math.max(0, Math.min(v, room));
    if (which === 'in') fadeIn = v; else fadeOut = v;
    trimChanged();
  }

  function trimChanged() {
    trimCount++;
    trimDirty = true;
    clearTimeout(trimTimer);
    trimTimer = setTimeout(save, 700);
    countOutside();
    requestDraw();
  }

  function resetTrim() {
    fadeIn = 0;
    fadeOut = 0;
    setTrim(0, duration);
    trimFlash('Trim removed: the whole file plays');
  }

  function trimFlash(msg) {
    trimMsg = msg;
    clearTimeout(trimMsgTimer);
    trimMsgTimer = setTimeout(() => (trimMsg = ''), 3500);
  }

  /** Cut the silence at each end, found from the waveform peaks. */
  function autoTrim() {
    const d = peaks?.data;
    if (!d?.length) return;
    const n = d.length / 2;
    const amp = (i) => Math.max(-d[2 * i], d[2 * i + 1]);
    let loudest = 0;
    for (let i = 0; i < n; i++) loudest = Math.max(loudest, amp(i));
    const thr = Math.max(2, loudest * 0.03);      // about -30 dB below the loudest point
    let first = -1, last = -1;
    for (let i = 0; i < n; i++) if (amp(i) >= thr) { first = i; break; }
    for (let i = n - 1; i >= 0; i--) if (amp(i) >= thr) { last = i; break; }
    if (first < 0) { trimFlash('No sound found to trim to'); return; }
    const s = Math.max(0, first / peaks.rate - 0.1);
    const e = Math.min(duration, (last + 1) / peaks.rate + 0.3);
    setTrim(s, e);
    const cutS = trimStart, cutE = duration - trimEnd;
    trimFlash(cutS < 0.05 && cutE < 0.05 ? 'No silence at either end'
      : `Cut ${cutS.toFixed(1)} s of silence from the start and ${cutE.toFixed(1)} s from the end`);
  }

  function countOutside() {
    outsideCount = blocks.filter((b) => b.e <= trimStart || b.s >= trimEnd).length;
  }

  /** Preview volume for the fades at audio time t. */
  function fadeGain(t) {
    let g = 1;
    if (fadeIn > 0 && t >= trimStart && t < trimStart + fadeIn) g = (t - trimStart) / fadeIn;
    if (fadeOut > 0 && t > trimEnd - fadeOut && t <= trimEnd) g = Math.min(g, (trimEnd - t) / fadeOut);
    return Math.max(0, Math.min(1, g));
  }

  function hitTrim(x) {
    const ds = Math.abs(x - (trimStart * pps - scrollX()));
    const de = Math.abs(x - (trimEnd * pps - scrollX()));
    if (Math.min(ds, de) > TL.TRIM_GRAB_PX) return null;
    return ds <= de ? 'start' : 'end';
  }

  // ---------- grid / snapping ----------
  const validBpm = () => (bpm >= 20 && bpm <= 400 ? bpm : null);
  const gridStep = () => (validBpm() ? 60 / bpm / subdivision : 0);

  function snap(t, ev) {
    const step = gridStep();
    if (!snapOn || !step || ev?.altKey) return t;
    const off = beatOffset || 0;
    return off + Math.round((t - off) / step) * step;
  }

  function gridChanged() {
    changed();
  }

  let taps = [];
  function tapTempo() {
    const now = performance.now();
    if (taps.length && now - taps[taps.length - 1] > 2000) taps = [];
    taps.push(now);
    if (taps.length > 8) taps.shift();
    if (taps.length >= 3) {
      const avg = (taps[taps.length - 1] - taps[0]) / (taps.length - 1);
      bpm = Math.round((60000 / avg) * 10) / 10;
      gridChanged();
    }
  }

  function offsetToPlayhead() {
    beatOffset = Math.round(currentTime * 1000) / 1000;
    gridChanged();
  }

  // ---------- drawing ----------
  function requestDraw() {
    if (drawQueued) return;
    drawQueued = true;
    requestAnimationFrame(() => {
      drawQueued = false;
      render();
    });
  }

  function render() {
    if (!canvas || !song) return;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    TL.draw(ctx, { width: viewWidth, scroll: scrollX(), pps }, {
      duration,
      peaks,
      blocks,
      selected,
      region,
      pending,
      playhead: currentTime,
      grid: validBpm() ? { bpm, offset: beatOffset || 0, sub: subdivision } : null,
      trim: { start: trimStart, end: trimEnd, fadeIn, fadeOut },
    });
  }

  function updateBulbs() {
    const t = currentTime;
    const st = Array(8).fill(false);
    for (const b of blocks) if (t >= b.s && t < b.e) st[b.ch - 1] = true;
    for (const ch in pending) st[ch - 1] = true;
    if (st.some((v, i) => v !== bulbs[i])) bulbs = st;
  }

  // ---------- scrolling & zoom ----------
  const scrollX = () => scrollbar?.scrollLeft ?? 0;
  const minPps = () => (duration > 0 && viewWidth > 0 ? viewWidth / duration : 1);

  async function setZoom(newPps, anchorX = viewWidth / 2) {
    const t = (scrollX() + anchorX) / pps;
    pps = Math.max(minPps(), Math.min(MAX_PPS, newPps));
    await tick();
    scrollbar.scrollLeft = t * pps - anchorX;
    requestDraw();
  }

  function fit() {
    pps = minPps();
    tick().then(() => {
      scrollbar.scrollLeft = 0;
      requestDraw();
    });
  }

  function onWheel(ev) {
    ev.preventDefault();
    if (ev.ctrlKey || ev.metaKey) {
      const r = canvas.getBoundingClientRect();
      setZoom(pps * Math.exp(-ev.deltaY * 0.002), ev.clientX - r.left);
    } else {
      scrollbar.scrollLeft += Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY;
    }
  }

  // Registered manually so it is non-passive and can preventDefault (page zoom / scroll).
  $effect(() => {
    if (!canvas) return;
    canvas.addEventListener('wheel', onWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', onWheel);
  });

  function keepPlayheadVisible() {
    const x = currentTime * pps - scrollX();
    if (x > viewWidth * 0.85 || x < 0) scrollbar.scrollLeft = currentTime * pps - viewWidth * 0.15;
  }

  // ---------- transport ----------
  function togglePlay() {
    if (!audio) return;
    if (!audio.paused) { audio.pause(); return; }
    // At the trim end (where the last preview stopped): go round again from the trim start.
    if (Math.abs(currentTime - trimEnd) < 0.05 && trimEnd < duration) seek(trimStart);
    // Stop at the trim end, unless you start past it (to listen to the cut-off part).
    stopAtTrimEnd = currentTime < trimEnd - 0.05;
    audio.volume = fadeGain(currentTime);
    audio.play();
  }

  function toStart() {
    seek(currentTime > trimStart + 0.01 || trimStart === 0 ? trimStart : 0);
  }

  function seek(t) {
    t = clampT(t);
    if (audio) audio.currentTime = t;
    currentTime = t;
    updateBulbs();
    requestDraw();
  }

  function frame() {
    currentTime = audio.currentTime;
    if (stopAtTrimEnd && currentTime >= trimEnd) {
      audio.pause();
      audio.currentTime = currentTime = trimEnd;
    }
    audio.volume = fadeGain(currentTime);
    if (follow) keepPlayheadVisible();
    updateBulbs();
    render();
    if (playing) rafId = requestAnimationFrame(frame);
  }

  function onPlay() {
    playing = true;
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(frame);
  }

  function onPause() {
    playing = false;
    for (const ch in pending) commitRecording(+ch, audio.currentTime);
    currentTime = audio.currentTime;
    updateBulbs();
    requestDraw();
  }

  async function playOnLights() {
    try {
      audio?.pause();
      await save();
      await playShow(id);
    } catch (e) {
      alert('Could not start show: ' + e.message);
    }
  }

  // ---------- live tap recording ----------
  function commitRecording(ch, endTime) {
    const start = pending[ch];
    delete pending[ch];
    if (start === undefined) return;
    const off = (tapOffsetMs || 0) / 1000;
    let s = snap(start - off);
    let e = snap(endTime - off);
    if (e - s < 0.05) e = s + (snapOn && gridStep() ? gridStep() : 0.1);
    pushUndo();
    blocks.push({ id: nextId++, ch, s, e });
    normalize();
    changed();
  }

  function isTyping(ev) {
    const el = ev.target;
    return el instanceof Element && !!el.closest('input, textarea, select');
  }

  function onKeyDown(ev) {
    if (isTyping(ev) || !song) return;
    const k = ev.key;
    const mod = ev.ctrlKey || ev.metaKey;
    if (k === ' ') { ev.preventDefault(); togglePlay(); return; }
    if (mod && k.toLowerCase() === 's') { ev.preventDefault(); save(); return; }
    if (mod && k.toLowerCase() === 'z') { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
    if (mod && k.toLowerCase() === 'y') { ev.preventDefault(); redo(); return; }
    if (mod && k.toLowerCase() === 'a') {
      ev.preventDefault(); setRegion(null); setSelection(blocks.map((b) => b.id)); return;
    }
    if (mod && k.toLowerCase() === 'c') { ev.preventDefault(); copy(); return; }
    if (mod && k.toLowerCase() === 'x') { ev.preventDefault(); cut(); return; }
    if (mod && k.toLowerCase() === 'v') { ev.preventDefault(); paste(); return; }
    if (mod && k.toLowerCase() === 'd') { ev.preventDefault(); duplicate(); return; }
    if (k === 'Delete' || k === 'Backspace') { ev.preventDefault(); deleteSelected(); return; }
    if (k === 'Escape') { setSelection([]); setRegion(null); return; }
    if (k === 'Home') { toStart(); return; }
    if (/^[1-8]$/.test(k) && !mod && !ev.altKey) {
      ev.preventDefault();
      if (ev.repeat || !recording || !playing) return;
      pending[+k] = audio.currentTime;
      updateBulbs();
    }
  }

  function onKeyUp(ev) {
    if (/^[1-8]$/.test(ev.key) && pending[+ev.key] !== undefined) {
      commitRecording(+ev.key, audio.currentTime);
    }
  }

  // ---------- mouse editing ----------
  function pointerPos(ev) {
    const r = canvas.getBoundingClientRect();
    const x = ev.clientX - r.left;
    const y = ev.clientY - r.top;
    return { x, y, t: (scrollX() + x) / pps };
  }

  function hitTest(ch, x) {
    const sx = scrollX();
    for (const b of blocks) {
      if (b.ch !== ch) continue;
      const xl = b.s * pps - sx;
      const xr = b.e * pps - sx;
      if (x < xl - 3 || x > xr + 3) continue;
      const tol = Math.min(6, (xr - xl) / 3);
      if (x <= xl + tol) return { block: b, edge: 'l' };
      if (x >= xr - tol) return { block: b, edge: 'r' };
      return { block: b, edge: null };
    }
    return null;
  }

  function onPointerDown(ev) {
    if (ev.button !== 0 || !song) return;
    canvas.setPointerCapture(ev.pointerId);
    const p = pointerPos(ev);
    const ch = TL.laneAt(p.y);
    const trimHandle = !ch && hitTrim(p.x);
    if (trimHandle) {                         // ruler/waveform: drag a trim handle
      drag = { mode: 'trim', which: trimHandle };
      return;
    }
    if (!ch) {
      if (p.y < TL.RULER_H) {                 // ruler: click/drag to scrub
        drag = { mode: 'seek' };
        seek(p.t);
      } else {                                // waveform: drag to highlight a section on every channel
        drag = { mode: 'region', x0: p.x, t0: snap(p.t, ev), lane0: 0, moved: false };
      }
      return;
    }
    const base = { x0: p.x, moved: false, snapshot: serialize() };
    const hit = hitTest(ch, p.x);
    if (!hit?.edge && !hit && ev.shiftKey) {  // Shift+drag in the lanes: box over a time range × channels
      drag = { mode: 'region', x0: p.x, t0: snap(p.t, ev), lane0: ch, moved: false };
      return;
    }
    setRegion(null);
    if (hit?.edge) {
      setSelection([hit.block.id]);
      drag = { ...base, mode: 'resize', edge: hit.edge, b: hit.block };
    } else if (hit) {
      const b = hit.block;
      if (ev.shiftKey) {
        const ids = new Set(selected);
        ids.has(b.id) ? ids.delete(b.id) : ids.add(b.id);
        setSelection([...ids]);
        if (!ids.has(b.id)) return;
      } else if (!selected.has(b.id)) {
        setSelection([b.id]);
      }
      const items = blocks.filter((x) => selected.has(x.id)).map((x) => ({ b: x, s: x.s, e: x.e }));
      drag = { ...base, mode: 'move', t0: p.t, items, anchorS: b.s };
    } else {
      if (!ev.shiftKey) setSelection([]);
      drag = { ...base, mode: 'create', ch, t0: snap(p.t, ev), b: null };
    }
  }

  function onPointerMove(ev) {
    if (!song) return;
    const p = pointerPos(ev);
    if (!drag) {
      const ch = TL.laneAt(p.y);
      const hit = ch && hitTest(ch, p.x);
      canvas.style.cursor = !ch ? (hitTrim(p.x) ? 'ew-resize' : p.y < TL.RULER_H ? 'pointer' : 'text')
        : hit?.edge ? 'ew-resize' : hit ? 'grab' : 'crosshair';
      return;
    }
    if (drag.mode === 'seek') { seek(p.t); return; }
    if (drag.mode === 'trim') {
      if (drag.which === 'start') setTrim(p.t, null);
      else setTrim(null, p.t);
      return;
    }
    if (drag.mode === 'region') {
      if (!drag.moved) {
        if (Math.abs(p.x - drag.x0) < 3) return;
        drag.moved = true;
        setSelection([]);
      }
      const t = snap(p.t, ev);
      const lane = TL.laneClamped(p.y);
      setRegion({
        a: clampT(Math.min(drag.t0, t)),
        b: clampT(Math.max(drag.t0, t)),
        ch0: drag.lane0 ? Math.min(drag.lane0, lane) : 1,
        ch1: drag.lane0 ? Math.max(drag.lane0, lane) : CHANNELS.length,
      });
      return;
    }
    if (!drag.moved) {
      if (Math.abs(p.x - drag.x0) < 3) return;
      drag.moved = true;
      pushUndo(drag.snapshot);
    }
    if (drag.mode === 'create') {
      const t = snap(p.t, ev);
      if (!drag.b) {
        drag.b = { id: nextId++, ch: drag.ch, s: drag.t0, e: drag.t0 };
        blocks.push(drag.b);
        selected.add(drag.b.id);
        selCount = selected.size;
      }
      drag.b.s = clampT(Math.min(drag.t0, t));
      drag.b.e = clampT(Math.max(drag.t0, t));
    } else if (drag.mode === 'resize') {
      const t = clampT(snap(p.t, ev));
      if (drag.edge === 'l') drag.b.s = Math.min(t, drag.b.e - MIN_BLOCK);
      else drag.b.e = Math.max(t, drag.b.s + MIN_BLOCK);
    } else if (drag.mode === 'move') {
      let dt = snap(drag.anchorS + (p.t - drag.t0), ev) - drag.anchorS;
      const minS = Math.min(...drag.items.map((i) => i.s));
      const maxE = Math.max(...drag.items.map((i) => i.e));
      dt = Math.max(-minS, Math.min(duration - maxE, dt));
      for (const i of drag.items) {
        i.b.s = i.s + dt;
        i.b.e = i.e + dt;
      }
      canvas.style.cursor = 'grabbing';
    }
    updateBulbs();
    requestDraw();
  }

  function onPointerUp(ev) {
    if (drag?.mode === 'region') {
      if (!drag.moved) {
        setRegion(null);                      // a plain click: drop the highlight
        if (!drag.lane0) seek(pointerPos(ev).t);
      } else if (region && region.b - region.a < MIN_BLOCK) {
        setRegion(null);
      }
      drag = null;
      return;
    }
    if (drag && drag.mode !== 'seek' && drag.moved) {
      normalize();
      changed();
    }
    drag = null;
  }

  function onContextMenu(ev) {
    ev.preventDefault();
    const p = pointerPos(ev);
    const ch = TL.laneAt(p.y);
    const hit = ch && hitTest(ch, p.x);
    if (!hit) return;
    pushUndo();
    blocks = blocks.filter((b) => b !== hit.block);
    selected.delete(hit.block.id);
    setSelection([...selected]);
    changed();
  }
</script>

{#if loadError}
  <p class="error">Could not load song: {loadError}</p>
  <p><a href="#/">Back to library</a></p>
{:else if !song}
  <p class="muted">Loading…</p>
{:else}
  <div class="editor">
    <div class="title-row">
      <div>
        <a href="#/" class="muted back">← Library</a>
        <h1>{song.title}</h1>
      </div>
      <div class="save-state">
        {#if saveError}<span class="error">Save failed: {saveError}</span>
        {:else if saving}<span class="muted">Saving…</span>
        {:else if dirty || trimDirty}<span class="muted">Unsaved changes</span>
        {:else}<span class="muted">Saved</span>{/if}
        <button onclick={save} disabled={(!dirty && !trimDirty) || saving}>Save</button>
      </div>
    </div>

    <audio bind:this={audio} src={api.audioUrl(id)} preload="auto"
           onplay={onPlay} onpause={onPause} onended={onPause}></audio>

    <div class="toolbar">
      <div class="group">
        <button class="primary" onclick={togglePlay} title="Play/pause (Space)">{playing ? '❚❚ Pause' : '▶ Play'}</button>
        <button onclick={toStart} title="Back to the trim start; again for the very start (Home)">⏮</button>
        <span class="time">{formatTime(currentTime, 2)} / {formatTime(duration)}</span>
      </div>

      <div class="group">
        <button class={recording ? 'rec active' : 'rec'} onclick={() => (recording = !recording)}
                title="While playing, hold keys 1–8 to record blocks">● Record</button>
        <label title="Shifts recorded blocks earlier to make up for your reaction time">
          Tap offset <input type="number" class="num" step="10" bind:value={tapOffsetMs} onchange={storeTapOffset} /> ms
        </label>
      </div>

      <div class="group">
        <label>BPM <input type="number" class="num" min="20" max="400" step="0.1" bind:value={bpm} onchange={gridChanged} /></label>
        <button onclick={tapTempo} title="Click in time with the beat">Tap</button>
        <label title="Time of the first downbeat, in seconds">Beat 1 at
          <input type="number" class="num" step="0.01" bind:value={beatOffset} onchange={gridChanged} /> s</label>
        <button onclick={offsetToPlayhead} title="Put beat 1 at the playhead">⇤ here</button>
        <select bind:value={subdivision} onchange={gridChanged} title="Grid resolution">
          <option value={1}>1/4 (beats)</option>
          <option value={2}>1/8</option>
          <option value={4}>1/16</option>
          <option value={8}>1/32</option>
        </select>
        <label title="Hold Alt while dragging to bypass"><input type="checkbox" bind:checked={snapOn} /> Snap</label>
      </div>

      <div class="group">
        <button onclick={() => setZoom(pps / 1.5)} title="Zoom out (Ctrl+wheel)">−</button>
        <button onclick={() => setZoom(pps * 1.5)} title="Zoom in (Ctrl+wheel)">+</button>
        <button onclick={fit}>Fit</button>
        <label><input type="checkbox" bind:checked={follow} /> Follow</label>
      </div>

      <div class="group">
        <button onclick={undo} disabled={!canUndo} title="Undo (Ctrl+Z)">↶</button>
        <button onclick={redo} disabled={!canRedo} title="Redo (Ctrl+Shift+Z)">↷</button>
        <button onclick={deleteSelected} disabled={!selCount && !regionInfo}
                title={regionInfo ? 'Clear the highlighted section (Del)' : 'Delete selected (Del)'}>
          {regionInfo ? 'Clear' : `Delete ${selCount || ''}`}
        </button>
      </div>

      <div class="group">
        <button onclick={copy} disabled={!selCount && !regionInfo} title="Copy the highlighted section or selected blocks (Ctrl+C)">Copy</button>
        <button onclick={cut} disabled={!selCount && !regionInfo} title="Cut (Ctrl+X)">Cut</button>
        <button onclick={paste} disabled={!hasClip} title="Paste at the playhead (Ctrl+V)">Paste</button>
        <button onclick={duplicate} disabled={!selCount && !regionInfo} title="Paste a copy straight after (Ctrl+D)">Duplicate</button>
        {#if clipMsg}
          <span class="muted">{clipMsg}</span>
        {:else if regionInfo}
          <span class="muted region-info">
            {formatTime(regionInfo.a, 2)}–{formatTime(regionInfo.b, 2)} ·
            {regionInfo.ch0 === 1 && regionInfo.ch1 === CHANNELS.length ? 'all channels'
              : regionInfo.ch0 === regionInfo.ch1 ? channelName(regionInfo.ch0) : `ch ${regionInfo.ch0}–${regionInfo.ch1}`}
          </span>
        {/if}
      </div>

      <div class="group right">
        {#if showOnPi}
          <button class="danger" onclick={stopShow}>■ Stop lights</button>
        {:else}
          <button class="primary" onclick={playOnLights} title="Save and run this show on the lights">✦ Play on lights</button>
        {/if}
      </div>
    </div>

    <div class="toolbar trimbar">
      <div class="group">
        <strong class="glabel" title="Skip audio at the start and end. The audio file isn't changed, so you can undo this any time.">✂ Trim</strong>
        <label title="The show starts here; audio before it is skipped">Start
          <input type="number" class="num" min="0" max={duration} step="0.01" value={trimStart.toFixed(2)}
                 onchange={(e) => setTrim(+e.currentTarget.value, null)} /> s</label>
        <button onclick={() => setTrim(currentTime, null)} title="Start the song at the playhead">⇥ here</button>
        <label title="The show ends here; audio after it is skipped">End
          <input type="number" class="num" min="0" max={duration} step="0.01" value={trimEnd.toFixed(2)}
                 onchange={(e) => setTrim(null, +e.currentTarget.value)} /> s</label>
        <button onclick={() => setTrim(null, currentTime)} title="End the song at the playhead">here ⇤</button>
      </div>
      <div class="group">
        <button onclick={autoTrim} title="Cut the silence at the start and end">Auto-trim silence</button>
        <button onclick={resetTrim} disabled={!isTrimmed} title="Play the whole file again">Reset</button>
      </div>
      <div class="group">
        <label title="Fade the sound in from the trim start">Fade in
          <select value={fadeIn} onchange={(e) => setFade('in', e.currentTarget.value)}>
            {#each FADES as f}<option value={f}>{f ? `${f} s` : 'none'}</option>{/each}
            {#if !FADES.includes(fadeIn)}<option value={fadeIn}>{fadeIn} s</option>{/if}
          </select></label>
        <label title="Fade the sound out before the trim end — useful when you end the song early">Fade out
          <select value={fadeOut} onchange={(e) => setFade('out', e.currentTarget.value)}>
            {#each FADES as f}<option value={f}>{f ? `${f} s` : 'none'}</option>{/each}
            {#if !FADES.includes(fadeOut)}<option value={fadeOut}>{fadeOut} s</option>{/if}
          </select></label>
      </div>
      <div class="group">
        <span class="muted">
          {#if trimMsg}{trimMsg}
          {:else}Plays {formatTime(trimEnd - trimStart, 1)}{trimEnd - trimStart < duration - 0.01 ? ` of ${formatTime(duration, 1)}` : ''}{/if}
        </span>
        {#if outsideCount}
          <span class="warn" title="These blocks are in the trimmed-off audio, so they won't play">
            ⚠ {outsideCount} block{outsideCount === 1 ? '' : 's'} outside the trim</span>
        {/if}
      </div>
    </div>

    <div class="timeline">
      <div class="labels">
        <div style:height="{TL.RULER_H}px"></div>
        <div class="wave-label" style:height="{TL.WAVE_H}px">Audio</div>
        {#each CHANNELS as ch}
          <div class="lane-label" style:height="{TL.LANE_H}px" title="Right-click a block to delete it">
            <span class="swatch" style:background={COLORS[ch - 1]}></span>
            <span class="key">{ch}</span>
            <span class="name">{channelName(ch)}</span>
            <button class="clear" onclick={() => clearChannel(ch)} title="Clear this channel">×</button>
          </div>
        {/each}
      </div>
      <div class="track" bind:this={wrap}>
        <canvas bind:this={canvas}
                onpointerdown={onPointerDown} onpointermove={onPointerMove}
                onpointerup={onPointerUp} onpointercancel={onPointerUp}
                oncontextmenu={onContextMenu}></canvas>
        <div class="scrollbar" bind:this={scrollbar} onscroll={requestDraw}>
          <div style:width="{duration * pps}px" style:height="1px"></div>
        </div>
      </div>
    </div>

    <div class="preview">
      {#each CHANNELS as ch}
        <div class="bulb" class:on={bulbs[ch - 1]} style:--c={COLORS[ch - 1]}>
          <div class="light"></div>
          <div class="bulb-name">{channelName(ch)}</div>
        </div>
      {/each}
    </div>

    <p class="help muted">
      Drag in a lane to add a block · drag a block to move, its edges to resize · Shift-click to multi-select ·
      right-click or Del to delete · Ctrl+wheel to zoom · Space to play/pause ·
      Record: while playing, hold keys 1–8 to switch channels on.<br />
      Trim: drag the yellow handles at each end of the waveform, or use the trim bar.<br />
      Highlight a section: drag across the waveform (all channels) or Shift+drag in the lanes (some channels) ·
      Ctrl+C / Ctrl+X copy or cut it · click the ruler to put the playhead where it should go, then Ctrl+V to paste
      (a pasted section replaces what was there) · Ctrl+D duplicates it straight after · Del clears it · Esc
      drops the highlight. Copies can be pasted into another song.
    </p>
  </div>
{/if}

<style>
  .editor { display: flex; flex-direction: column; gap: 12px; }
  .title-row { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
  .title-row h1 { margin: 2px 0 0; }
  .back { font-size: 13px; }
  .save-state { display: flex; gap: 10px; align-items: center; font-size: 13px; }

  .toolbar { display: flex; flex-wrap: wrap; gap: 10px 18px; align-items: center;
             background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
  .group { display: flex; gap: 6px; align-items: center; font-size: 13px; }
  .group.right { margin-left: auto; }
  .group label { display: flex; gap: 5px; align-items: center; color: var(--muted); }
  .num { width: 64px; }
  .time { font-variant-numeric: tabular-nums; color: var(--muted); min-width: 92px; margin-left: 4px; }
  .region-info { font-variant-numeric: tabular-nums; }
  .trimbar { padding: 8px 12px; }
  .glabel { font-size: 13px; color: #f2b84b; margin-right: 4px; }
  .warn { color: #f2b84b; }
  .rec.active { background: #b3261e; border-color: #e5483f; color: #fff; }

  .timeline { display: flex; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: var(--panel); }
  .labels { width: 170px; flex: none; border-right: 1px solid var(--border); background: #161a24; }
  .wave-label { display: flex; align-items: center; padding: 0 10px; color: var(--muted); font-size: 12px;
                border-top: 1px solid var(--border); }
  .lane-label { display: flex; align-items: center; gap: 7px; padding: 0 6px 0 10px; font-size: 13px;
                border-top: 1px solid #222838; }
  .swatch { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .key { color: var(--muted); font-size: 11px; width: 10px; }
  .name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .clear { padding: 0 6px; background: none; border: none; color: var(--muted); visibility: hidden; }
  .lane-label:hover .clear { visibility: visible; }
  .track { flex: 1; min-width: 0; position: relative; }
  canvas { display: block; touch-action: none; }
  .scrollbar { overflow-x: auto; overflow-y: hidden; }

  .preview { display: grid; grid-template-columns: repeat(8, 1fr); gap: 8px; }
  .bulb { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 10px 4px;
          background: var(--panel); border: 1px solid var(--border); border-radius: 10px; }
  .light { width: 26px; height: 26px; border-radius: 50%; background: #2a2f3d; transition: background 40ms, box-shadow 40ms; }
  .bulb.on .light { background: var(--c); box-shadow: 0 0 18px 4px var(--c); }
  .bulb-name { font-size: 12px; color: var(--muted); text-align: center; overflow: hidden; text-overflow: ellipsis;
               white-space: nowrap; max-width: 100%; }
  .bulb.on .bulb-name { color: var(--text); }
  .help { font-size: 12px; line-height: 1.6; }

  @media (max-width: 700px) {
    .preview { grid-template-columns: repeat(4, 1fr); }
    .labels { width: 110px; }
  }
</style>
