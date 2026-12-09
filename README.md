# samvada-tui

Text user interface (terminal, [Textual](https://textual.textualize.io/)) for
[samvada](https://github.com/ffuhrnew/samvada), a Reticulum / LXMF client core with plugins.

The TUI is a **pure client of the core API** (HTTP `/api/v1` + WebSocket `/ws`). It never imports the core,
so it can run on another machine than the core and be replaced by any other front end.

## Run

    python -m venv .venv && . .venv/bin/activate
    pip install git+https://github.com/ffuhrnew/samvada-tui.git
    samvada-tui --url http://127.0.0.1:8000          # --token or env SAMVADA_TOKEN if the core needs one

`--url` also reads `SAMVADA_URL`.

Conversations (F1), network/announce list (F2), settings with the plugin switches (F3); every enabled plugin
page gets its own tab. Ctrl+N new conversation, Ctrl+E rename, Ctrl+X delete, Ctrl+A announce, Ctrl+S save node
to the directory, Ctrl+Q quit. Micron pages are rendered (links, colours, headings); the NomadNet page browser
itself follows with the core's page-browser API.

## Develop

    pip install -e ".[dev]"      # also installs the core from GitHub (main) for the tests
    pytest

The tests start the real core API with a fake Reticulum engine (`tests/conftest.py`) and drive the TUI
with Textual's pilot. `tests/plugins/ping` is a copy of the core's example plugin, used as a fixture.

Layout:

| Path | What |
|---|---|
| `src/samvada_tui/client.py` | small async API client (one method per endpoint) |
| `src/samvada_tui/app.py` | screens: conversations, network, settings, plugin pages |
| `src/samvada_tui/render.py` | Micron lines and declarative plugin pages → Textual widgets |
| `src/samvada_tui/micron.py` | Micron markup parser, front-end independent |
| `src/samvada_tui/samvada.tcss` | styles |

## Contract

The API is defined by the core repo. Until API v1 is written down there (OpenAPI + event docs),
the reference is the core's `src/samvada/api.py` on `main`. This repo must only use what the API offers;
missing features are requested in the core, not worked around here.

## License

Apache-2.0, see `LICENSE` and `NOTICE` (with a note on Reticulum by Mark Qvist).
