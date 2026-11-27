import { api } from './api.js';

export const CHANNELS = [1, 2, 3, 4, 5, 6, 7, 8];
export const COLORS = ['#ff5a5a', '#ffa83d', '#ffe14d', '#5ad46e', '#3cc8ff', '#5b82ff', '#b779ff', '#ff6fc8'];

export const app = $state({
  settings: null,
  status: { playing: false, channels: {} },
  offline: false,
});

export function channelName(ch) {
  return app.settings?.channels?.[String(ch)] ?? `Channel ${ch}`;
}

export async function loadSettings() {
  app.settings = await api.getSettings();
}

export async function saveSettings(patch) {
  app.settings = await api.putSettings(patch);
}

let pollTimer;
export function startStatusPolling() {
  const poll = async () => {
    try {
      app.status = await api.status();
      app.offline = false;
    } catch {
      app.offline = true;
    }
    pollTimer = setTimeout(poll, app.status.playing ? 500 : 2000);
  };
  poll();
  return () => clearTimeout(pollTimer);
}

export async function playShow(songId) {
  app.status = await api.play(songId);
}

export async function stopShow() {
  app.status = await api.stop();
}

export async function pressButton() {
  const r = await api.pressButton();
  app.status = r.status;
  return r.result;
}

export async function setLights(channel, on) {
  app.status = await api.lights(channel, on);
}
