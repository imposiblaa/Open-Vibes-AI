# Open Vibes web UI

Svelte 5 + TypeScript, built with Vite. The finished build lives in
`openvibes/server/static/` and ships inside the Python package, so using the UI
needs no Node.js: `openvibes ui`.

To work on the UI itself:

```bash
# terminal 1: the Python API server
openvibes -c path/to/openvibes.toml ui --no-browser --port 8765

# terminal 2: the UI with hot reload (forwards /api to port 8765)
cd frontend && npm install && npm run dev
```

Then `npm run build` writes a new build into the package. Layout:

- `src/lib/api.ts`: typed client for every endpoint (the server's interactive docs are at `/docs`)
- `src/lib/audio.ts`: Web Audio synthesis of a strike from its modes
- `src/lib/router.svelte.ts`: `#/view/note` hash routing
- `src/components/`: one component per screen (`SetDashboard`, `BarEditor`, `StrikeLab`, `ModeViewer`, `Files`), plus `JobLog` and `NotePicker`
