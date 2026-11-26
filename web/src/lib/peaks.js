// Waveform peaks are computed in the browser at upload time so the Pi never has
// to decode audio. Format: { rate, data: [min0, max0, min1, max1, ...] } with
// values scaled to -127..127 (normalised to the loudest sample).

export const PEAK_RATE = 100; // peaks per second

export async function analyzeAudio(file) {
  const bytes = await file.arrayBuffer();
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  let audio;
  try {
    audio = await ctx.decodeAudioData(bytes);
  } catch {
    throw new Error('could not decode audio (unsupported format?)');
  } finally {
    ctx.close();
  }

  const n = Math.ceil(audio.duration * PEAK_RATE);
  const mins = new Float32Array(n);
  const maxs = new Float32Array(n);
  const perPeak = audio.sampleRate / PEAK_RATE;
  for (let c = 0; c < audio.numberOfChannels; c++) {
    const d = audio.getChannelData(c);
    for (let i = 0; i < n; i++) {
      const start = Math.floor(i * perPeak);
      const end = Math.min(d.length, Math.floor((i + 1) * perPeak));
      let lo = mins[i], hi = maxs[i];
      for (let j = start; j < end; j++) {
        const v = d[j];
        if (v < lo) lo = v;
        else if (v > hi) hi = v;
      }
      mins[i] = lo;
      maxs[i] = hi;
    }
  }

  let loudest = 0;
  for (let i = 0; i < n; i++) loudest = Math.max(loudest, -mins[i], maxs[i]);
  loudest = loudest || 1;
  const data = new Array(n * 2);
  for (let i = 0; i < n; i++) {
    data[2 * i] = Math.round((mins[i] / loudest) * 127);
    data[2 * i + 1] = Math.round((maxs[i] / loudest) * 127);
  }
  return { duration: audio.duration, peaks: { rate: PEAK_RATE, data } };
}
