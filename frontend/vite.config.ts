import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

// `npm run dev` serves the UI with hot reload and forwards /api to the Python
// server (`openvibes ui --no-browser --port 8765`). `npm run build` writes the
// finished static files into the Python package, so `pip install` ships the UI.
export default defineConfig({
  plugins: [svelte()],
  base: './',
  build: { outDir: '../openvibes/server/static', emptyOutDir: true },
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8765', ws: true } },
  },
})
