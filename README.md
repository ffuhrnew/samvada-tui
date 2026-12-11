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

Conversations (F1), network/announce list (F2), settings (F3) with your own node (second name, page editor) and
the plugin switches, NomadNet page browser (F4: click links, fill in the fields under the page, ← back, ↻ reload);
every enabled plugin page gets its own tab. F5 (or Ctrl+N) new conversation, F6 rename, F7 delete, F8 announce,
F9 (or Ctrl+S) save node to the directory (in the page editor: Ctrl+S saves), Ctrl+Q quit. Esc stops a running page load.
These actions are on F-keys because a focused text field uses Ctrl+A/E/X for editing. On a network row, Enter opens a chat,
a node's page or sets the propagation node.

## Develop

    pip install -e ".[dev]"      # also installs the core from GitHub (main) for the tests
    pytest

The tests start the real core API with a fake Reticulum engine (`samvada.testing` from the core package,
including its bundled `ping` example plugin) and drive the TUI with Textual's pilot.

Layout:

| Path | What |
|---|---|
| `src/samvada_tui/client.py` | small async API client (one method per endpoint) |
| `src/samvada_tui/app.py` | screens: conversations, network, settings, plugin pages |
| `src/samvada_tui/render.py` | Micron lines and declarative plugin pages → Textual widgets |
| `src/samvada_tui/micron.py` | Micron markup parser, front-end independent |
| `src/samvada_tui/samvada.tcss` | styles |

## Contract

The API is defined by the core repo ([ffuhrnew/samvada](https://github.com/ffuhrnew/samvada)): `docs/api-v1.md` and
`docs/openapi.json`. API v1 is frozen (only additive changes); this client is written against **API 1.1.0** and ignores
unknown fields and events. Missing features are requested in the core, not worked around here.

Page browser keys: `↻` loads the page again from the node (the core may otherwise answer from its page cache and the
status line then says "cached, N s old"); `✕` or `Esc` stops a running page load or download.

## License

Apache-2.0, see `LICENSE` and `NOTICE` (with a note on Reticulum by Mark Qvist).
