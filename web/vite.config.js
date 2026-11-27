import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

// `npm run dev` proxies /api to the backend. Defaults to a local `python lightbox.py`;
// set LIGHTBOX_API=http://10.85.125.40:8080 to develop against the Pi.
export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: { '/api': process.env.LIGHTBOX_API || 'http://localhost:8080' },
  },
  build: { outDir: 'dist', emptyOutDir: true },
});
