// Canvas rendering for the sequence editor: ruler, waveform, beat grid, 8 channel lanes.
import { COLORS } from './state.svelte.js';

export const RULER_H = 24;
export const WAVE_H = 84;
export const LANE_H = 34;
export const CHANNEL_COUNT = 8;
export const LANES_TOP = RULER_H + WAVE_H;
export const HEIGHT = LANES_TOP + LANE_H * CHANNEL_COUNT;

const C = {
  ruler: '#171b26',
  rulerText: '#8b93a7',
  tick: '#3a4152',
  wave: '#1a1f2c',
  waveFill: '#6c7a99',
  waveFillPlayed: '#9fb2dc',
  lane: '#11141c',
  laneAlt: '#141823',
  laneLine: '#222838',
  pastEnd: 'rgba(0,0,0,0.45)',
  sub: 'rgba(255,255,255,0.04)',
  beat: 'rgba(255,255,255,0.09)',
  bar: 'rgba(255,255,255,0.2)',
  playhead: '#ffffff',
  selected: '#ffffff',
  region: 'rgba(110,160,255,0.16)',
  regionTime: 'rgba(110,160,255,0.10)',
  regionEdge: 'rgba(140,180,255,0.9)',
  trimmed: 'rgba(8,10,16,0.62)',
  trim: '#f2b84b',
};

export const TRIM_GRAB_PX = 7;   // how close (px) to a trim line counts as grabbing it

/** Lane (channel 1-8) under canvas y, or 0 for the ruler/waveform area. */
export function laneAt(y) {
  if (y < LANES_TOP) return 0;
  const ch = Math.floor((y - LANES_TOP) / LANE_H) + 1;
  return ch <= CHANNEL_COUNT ? ch : 0;
}

/** Nearest lane (1-8) to canvas y, clamped, for drags that leave the lanes. */
export function laneClamped(y) {
  const ch = Math.floor((y - LANES_TOP) / LANE_H) + 1;
  return Math.max(1, Math.min(CHANNEL_COUNT, ch));
}

const TICK_STEPS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];

function label(t, step) {
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  const ss = step < 1 ? s.toFixed(step < 0.5 ? 2 : 1).padStart(step < 0.5 ? 5 : 4, '0')
                      : String(Math.round(s)).padStart(2, '0');
  return `${m}:${ss}`;
}

/**
 * view:  { width, scroll, pps }
 * model: { duration, peaks, blocks, selected:Set, region:{a,b,ch0,ch1}|null, pending:{ch:startSec},
 *          playhead, grid:{bpm,offset,sub}|null, trim:{start,end,fadeIn,fadeOut}|null }
 */
export function draw(ctx, view, model) {
  const { width, scroll, pps } = view;
  const { duration, peaks, blocks, selected, region, pending, playhead, grid, trim } = model;
  const t0 = scroll / pps;
  const t1 = (scroll + width) / pps;
  const X = (t) => t * pps - scroll;

  ctx.clearRect(0, 0, width, HEIGHT);

  // Backgrounds
  ctx.fillStyle = C.ruler;
  ctx.fillRect(0, 0, width, RULER_H);
  ctx.fillStyle = C.wave;
  ctx.fillRect(0, RULER_H, width, WAVE_H);
  for (let i = 0; i < CHANNEL_COUNT; i++) {
    ctx.fillStyle = i % 2 ? C.laneAlt : C.lane;
    ctx.fillRect(0, LANES_TOP + i * LANE_H, width, LANE_H);
  }
  ctx.fillStyle = C.laneLine;
  for (let i = 0; i <= CHANNEL_COUNT; i++) ctx.fillRect(0, LANES_TOP + i * LANE_H, width, 1);

  // Beat grid (lanes + waveform)
  if (grid && grid.bpm > 0) {
    const beat = 60 / grid.bpm;
    const sub = beat / grid.sub;
    const step = [sub, beat, beat * 4].find((s) => s * pps >= 6);
    if (step) {
      const first = Math.floor((t0 - grid.offset) / step);
      const last = Math.ceil((t1 - grid.offset) / step);
      for (let i = first; i <= last; i++) {
        const t = grid.offset + i * step;
        if (t < 0 || t > duration) continue;
        const beatIdx = (t - grid.offset) / beat;
        const isBeat = Math.abs(beatIdx - Math.round(beatIdx)) < 1e-6;
        const isBar = isBeat && Math.round(beatIdx) % 4 === 0;
        ctx.fillStyle = isBar ? C.bar : isBeat ? C.beat : C.sub;
        ctx.fillRect(Math.round(X(t)), RULER_H, 1, HEIGHT - RULER_H);
      }
    }
  }

  // Ruler
  const major = TICK_STEPS.find((s) => s * pps >= 70) || 120;
  const minor = major / 5;
  ctx.font = '11px system-ui, sans-serif';
  ctx.textBaseline = 'top';
  for (let i = Math.floor(t0 / minor); i * minor <= Math.min(t1, duration); i++) {
    const t = i * minor;
    const x = Math.round(X(t));
    const isMajor = i % 5 === 0;
    ctx.fillStyle = C.tick;
    ctx.fillRect(x, isMajor ? 10 : 17, 1, isMajor ? RULER_H - 10 : RULER_H - 17);
    if (isMajor) {
      ctx.fillStyle = C.rulerText;
      ctx.fillText(label(t, major), x + 3, 3);
    }
  }

  // Waveform
  if (peaks?.data?.length) {
    const n = peaks.data.length / 2;
    const mid = RULER_H + WAVE_H / 2;
    const amp = WAVE_H / 2 - 4;
    const playX = X(playhead);
    for (let x = 0; x < width; x++) {
      const ia = Math.floor(((scroll + x) / pps) * peaks.rate);
      if (ia >= n) break;
      const ib = Math.min(n, Math.max(ia + 1, Math.floor(((scroll + x + 1) / pps) * peaks.rate)));
      let lo = 0, hi = 0;
      for (let i = ia; i < ib; i++) {
        const a = peaks.data[2 * i], b = peaks.data[2 * i + 1];
        if (a < lo) lo = a;
        if (b > hi) hi = b;
      }
      const top = mid - (hi / 127) * amp;
      const h = Math.max(1, ((hi - lo) / 127) * amp);
      ctx.fillStyle = x < playX ? C.waveFillPlayed : C.waveFill;
      ctx.fillRect(x, top, 1, h);
    }
  }

  // Blocks
  const round = typeof ctx.roundRect === 'function';
  const drawBlock = (ch, s, e, isSel, alpha) => {
    if (e < t0 || s > t1) return;
    const x = X(s);
    const w = Math.max(2, (e - s) * pps);
    const y = LANES_TOP + (ch - 1) * LANE_H + 4;
    const h = LANE_H - 8;
    ctx.globalAlpha = alpha;
    ctx.fillStyle = COLORS[ch - 1];
    ctx.beginPath();
    if (round) ctx.roundRect(x, y, w, h, Math.min(4, w / 2));
    else ctx.rect(x, y, w, h);
    ctx.fill();
    ctx.globalAlpha = 1;
    if (isSel) {
      ctx.strokeStyle = C.selected;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  };
  for (const b of blocks) drawBlock(b.ch, b.s, b.e, selected.has(b.id), 0.85);
  for (const ch in pending) drawBlock(+ch, pending[ch], Math.max(pending[ch], playhead), false, 0.5);

  // Highlighted section: tint its time span in the ruler and waveform, and box its channels.
  if (region && region.b > region.a) {
    const xa = X(region.a);
    const xb = X(region.b);
    if (xb >= 0 && xa <= width) {
      const yTop = LANES_TOP + (region.ch0 - 1) * LANE_H;
      const yBot = LANES_TOP + region.ch1 * LANE_H;
      ctx.fillStyle = C.regionTime;
      ctx.fillRect(xa, 0, xb - xa, LANES_TOP);
      ctx.fillStyle = C.region;
      ctx.fillRect(xa, yTop, xb - xa, yBot - yTop);
      ctx.strokeStyle = C.regionEdge;
      ctx.lineWidth = 1;
      ctx.strokeRect(Math.round(xa) + 0.5, yTop + 0.5, Math.max(1, Math.round(xb - xa) - 1), yBot - yTop - 1);
      ctx.fillStyle = C.regionEdge;
      ctx.fillRect(xa, RULER_H - 3, xb - xa, 3);
    }
  }

  // Trimmed-off audio: dim it, and draw the trim handles and fade ramps.
  if (trim) {
    const xs = X(trim.start);
    const xe = X(trim.end);
    ctx.fillStyle = C.trimmed;
    if (xs > 0) ctx.fillRect(0, 0, Math.min(width, xs), HEIGHT);
    if (xe < width) ctx.fillRect(Math.max(0, xe), 0, width - Math.max(0, xe), HEIGHT);

    ctx.strokeStyle = C.trim;
    ctx.lineWidth = 1.5;
    const top = RULER_H + 4;
    const bot = LANES_TOP - 4;
    ctx.beginPath();
    if (trim.fadeIn > 0) { ctx.moveTo(xs, bot); ctx.lineTo(X(trim.start + trim.fadeIn), top); }
    if (trim.fadeOut > 0) { ctx.moveTo(X(trim.end - trim.fadeOut), top); ctx.lineTo(xe, bot); }
    ctx.stroke();

    ctx.fillStyle = C.trim;
    const tabY = RULER_H + WAVE_H / 2 - 12;
    for (const [x, dir] of [[xs, 1], [xe, -1]]) {
      if (x < -10 || x > width + 10) continue;
      ctx.fillRect(Math.round(x) - (dir > 0 ? 0 : 1), 0, 2, HEIGHT);
      ctx.fillRect(dir > 0 ? x : x - 8, tabY, 8, 24);       // grab tab, pointing into the song
    }
  }

  // Past the end of the song
  const endX = X(duration);
  if (endX < width) {
    ctx.fillStyle = C.pastEnd;
    ctx.fillRect(Math.max(0, endX), 0, width - Math.max(0, endX), HEIGHT);
  }

  // Playhead
  const px = Math.round(X(playhead));
  if (px >= 0 && px <= width) {
    ctx.fillStyle = C.playhead;
    ctx.fillRect(px, 0, 1, HEIGHT);
    ctx.beginPath();
    ctx.moveTo(px - 5, 0);
    ctx.lineTo(px + 6, 0);
    ctx.lineTo(px + 0.5, 7);
    ctx.fill();
  }
}
