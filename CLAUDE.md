# samvada-tui – notes for Claude

- Answer the user in German; code, comments, commits in English (comments explain what / why / how). Type hints, tests.
- This repo is ONLY the text UI. It talks to the core via HTTP/WebSocket; never import `samvada` in `src/`
  (tests may, to start a real core API with a fake engine).
- Contract: core repo ffuhrnew/samvada, `docs/api-v1.md` + `docs/openapi.json`.
  Gaps in the API → note them for the core, don't work around them here.
- Test: `pip install -e ".[dev]" && pytest`.
- Shared test containers: TUI uses samvada-two (10.10.10.213:8000). Status of this repo: OpenCloud `/samvada/samvada-tui.md` (front-end instance space; the core plan lives elsewhere).
- Done with core API 1.0.0 (main 3b09c19): file downloads (~/Downloads), identify checkbox, own node files, new plugin UI nodes, select/multiline/password fields, refresh_seconds, announce.sent.
- Done: actions on F5–F9 (a focused Input owns Ctrl+A/E/X); Textual's built-in command palette (Ctrl+P) also switches themes. Known TODOs: own colour scheme, help screen.
