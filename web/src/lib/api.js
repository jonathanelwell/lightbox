async function req(method, url, data) {
  const opts = { method, headers: {} };
  if (data !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(data);
  }
  const res = await fetch(url, opts);
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.status === 204 ? null : res.json();
}

async function errorMessage(res) {
  try {
    return (await res.json()).error || res.statusText;
  } catch {
    return res.statusText || `HTTP ${res.status}`;
  }
}

function uploadSong(file, title, duration, peaks, onProgress) {
  const form = new FormData();
  form.append('file', file);
  form.append('title', title);
  form.append('duration', String(duration));
  form.append('peaks', new Blob([JSON.stringify(peaks)], { type: 'application/json' }), 'peaks.json');
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/songs');
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else reject(new Error(body?.error || `HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error('network error'));
    xhr.send(form);
  });
}

export const api = {
  getSettings: () => req('GET', '/api/settings'),
  putSettings: (s) => req('PUT', '/api/settings', s),
  listSongs: () => req('GET', '/api/songs'),
  getSong: (id) => req('GET', `/api/songs/${id}`),
  renameSong: (id, title) => req('PATCH', `/api/songs/${id}`, { title }),
  updateSong: (id, patch) => req('PATCH', `/api/songs/${id}`, patch),
  deleteSong: (id) => req('DELETE', `/api/songs/${id}`),
  getPeaks: (id) => req('GET', `/api/songs/${id}/peaks`),
  getSequence: (id) => req('GET', `/api/songs/${id}/sequence`),
  saveSequence: (id, seq) => req('PUT', `/api/songs/${id}/sequence`, seq),
  audioUrl: (id) => `/api/songs/${id}/audio`,
  uploadSong,
  status: () => req('GET', '/api/show/status'),
  play: (songId) => req('POST', '/api/show/play', { song_id: songId }),
  stop: () => req('POST', '/api/show/stop', {}),
  lights: (channel, on) => req('POST', '/api/lights', { channel, on }),
  getQueue: () => req('GET', '/api/queue'),
  saveQueue: (order, enabled) => req('PUT', '/api/queue', { order, enabled }),
  setQueueNext: (songId) => req('POST', '/api/queue/next', { song_id: songId }),
  pressButton: () => req('POST', '/api/button', {}),
  getPlays: (limit = 500) => req('GET', `/api/plays?limit=${limit}`),
  clearPlays: () => req('DELETE', '/api/plays'),
  playsCsvUrl: '/api/plays.csv',
  getPresses: (limit = 500) => req('GET', `/api/button/presses?limit=${limit}`),
  clearPresses: () => req('DELETE', '/api/button/presses'),
  pressesCsvUrl: '/api/button/presses.csv',
  getVolume: () => req('GET', '/api/volume'),
  setVolume: (volume) => req('PUT', '/api/volume', { volume }),
};

export function formatTime(sec, decimals = 0) {
  if (!isFinite(sec)) sec = 0;
  const m = Math.floor(sec / 60);
  const s = sec - m * 60;
  const ss = decimals ? s.toFixed(decimals).padStart(3 + decimals, '0') : String(Math.floor(s)).padStart(2, '0');
  return `${m}:${ss}`;
}
