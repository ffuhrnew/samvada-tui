# samvada-tui – notes for Claude

- Answer the user in German; code, comments, commits in English (comments explain what / why / how). Type hints, tests.
- This repo is ONLY the text UI. It talks to the core via HTTP/WebSocket; never import `samvada` in `src/`
  (tests may, to start a real core API with a fake engine).
- Contract: core repo ffuhrnew/samvada (API v1 docs once written; until then `src/samvada/api.py` on main).
  Gaps in the API → note them for the core, don't work around them here.
- Test: `pip install -e ".[dev]" && pytest`.
- Shared test containers: TUI uses samvada-two (10.10.10.213:8000). Status of this repo: OpenCloud `/samvada/samvada-tui.md` (front-end instance space; the core plan lives elsewhere).
- Known TODOs: shortcuts vs. focused input field, colours/theme, command palette.
