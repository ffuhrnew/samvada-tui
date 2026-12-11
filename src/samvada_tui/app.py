"""samvada text UI: conversations, network, page browser, plugin pages and settings, in the spirit of the NomadNet client."""
from __future__ import annotations
import asyncio
import re
import time
import uuid
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, DataTable, Footer, Input, Label, ListItem, ListView, RichLog, Select,
                             Static, Switch, TabbedContent, TabPane, TextArea)

from . import micron
from .client import Api, ApiError
from .render import ActionButton, FormView, MicronView, build_page

HASH_RE = re.compile(r"^[0-9a-f]{32}$")
ASPECTS = [("All", "all"), ("Peers (lxmf.delivery)", "lxmf.delivery"),
           ("Nodes (nomadnetwork.node)", "nomadnetwork.node"), ("Propagation nodes", "lxmf.propagation")]


def short(h: str) -> str:
    return f"{h[:8]}…{h[-4:]}"


def ago(ts: float) -> str:
    d = max(0, int(time.time() - ts))
    if d < 60: return f"{d}s"
    if d < 3600: return f"{d // 60}m"
    if d < 86400: return f"{d // 3600}h"
    return f"{d // 86400}d"


def save_download(name: str, data: bytes) -> Path:
    """Write a downloaded file to ~/Downloads (else the current folder). The name comes from the remote node, so it is
    reduced to safe characters and an existing file is never overwritten (name-1.ext, name-2.ext, ...)."""
    safe = "".join(ch if ch.isalnum() or ch in "._- " else "_" for ch in name).strip(". ")[:100] or "download"
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        folder = Path.cwd()
    target, n = folder / safe, 0
    while target.exists():
        n += 1
        target = folder / f"{Path(safe).stem}-{n}{Path(safe).suffix}"
    target.write_bytes(data)
    return target


class PromptScreen(ModalScreen):
    """Asks for one line of text."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, value: str = "", placeholder: str = "") -> None:
        super().__init__()
        self.title_text, self.value, self.placeholder = title, value, placeholder

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt"):
            yield Label(self.title_text)
            yield Input(self.value, placeholder=self.placeholder, id="prompt-input")
            yield Label("Enter = OK, Esc = cancel", classes="hint")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    @on(Input.Submitted)
    def _ok(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class EditorScreen(ModalScreen):
    """Full-screen Micron editor for one page of the own node; returns the new text, or None when cancelled."""
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("ctrl+s", "save", "Save")]

    def __init__(self, name: str, content: str) -> None:
        super().__init__()
        self.page_name, self.content = name, content

    def compose(self) -> ComposeResult:
        with Vertical(id="editor"):
            yield Label(f"Edit {self.page_name}  –  Ctrl+S save, Esc cancel", classes="panel-title")
            yield TextArea(self.content, id="editarea")
            with Horizontal(classes="btnrow"):
                yield Button("Save", id="edsave", variant="primary")
                yield Button("Cancel", id="edcancel")

    def on_mount(self) -> None:
        self.query_one("#editarea", TextArea).focus()

    @on(Button.Pressed, "#edsave")
    def action_save(self) -> None:
        self.dismiss(self.query_one("#editarea", TextArea).text)

    @on(Button.Pressed, "#edcancel")
    def action_cancel(self) -> None:
        self.dismiss(None)


# Message colours as explicit RGB values: named ANSI colours ("yellow", "red") are remapped by many terminal
# themes, which made incoming messages look like errors. Only real failures use the red tone.
COLOR_IN = "#8fd18f"      # incoming: soft green
COLOR_OUT = "#6cc6d9"     # outgoing: soft cyan
COLOR_OK = "#5fd75f"      # delivered mark
COLOR_FAIL = "#ff6b6b"    # failed / rejected / cancelled mark
COLOR_UNREAD = "#e5c07b"  # unread counter in the conversation list


class ConvItem(ListItem):
    def __init__(self, conv: dict) -> None:
        name = conv.get("name") or short(conv["peer"])
        unread = conv.get("unread") or 0
        label = Text(name, style="bold" if unread else "")
        if unread:
            label.append(f"  ({unread})", style=f"bold {COLOR_UNREAD}")
        super().__init__(Label(label))
        self.peer = conv["peer"]


class ConversationsView(Horizontal):
    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.peer: str | None = None
        self.names: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="convleft"):
            yield Label("Conversations", classes="panel-title")
            yield ListView(id="convlist")
        with Vertical(id="convright"):
            yield Label("(select a conversation or press Ctrl+N)", id="convtitle", classes="panel-title")
            yield RichLog(id="msgs", wrap=True, markup=False, highlight=False)
            yield Input(placeholder="Message – Enter sends", id="compose", disabled=True)

    @property
    def api(self) -> Api:
        return self.app.api  # type: ignore[attr-defined]

    async def reload(self) -> None:
        convs = await self.api.conversations()
        self.names = {c["peer"]: c.get("name") or "" for c in convs}
        lv = self.query_one("#convlist", ListView)
        await lv.clear()
        peers = [c["peer"] for c in convs]
        if self.peer and self.peer not in peers:  # new conversation without messages yet stays selectable
            convs.insert(0, {"peer": self.peer, "name": self.names.get(self.peer), "unread": 0})
        await lv.extend([ConvItem(c) for c in convs])
        for i, c in enumerate(convs):
            if c["peer"] == self.peer:
                lv.index = i
        if self.peer:
            await self.reload_messages(mark_read=False)

    async def reload_messages(self, mark_read: bool = True) -> None:
        if not self.peer:
            return
        msgs = await self.api.messages(self.peer)
        log = self.query_one("#msgs", RichLog)
        log.clear()
        for m in msgs:
            when = time.strftime("%d.%m %H:%M", time.localtime(m["timestamp"]))
            if m["direction"] == "out":
                mark = {"delivered": "✓", "failed": "✗", "rejected": "✗", "cancelled": "✗"}.get(m["state"], "…")
                line = Text(f"{when} → ", style=COLOR_OUT)
                line.append(m["content"])
                line.append(f"  {mark}", style=COLOR_OK if mark == "✓" else COLOR_FAIL if mark == "✗" else "dim")
            else:
                line = Text(f"{when} ← ", style=COLOR_IN)
                line.append(m["content"])
            if m.get("title"):
                log.write(Text(m["title"], style="bold"))
            log.write(line)
        title = self.names.get(self.peer) or short(self.peer)
        self.query_one("#convtitle", Label).update(f"{title}  [{self.peer}]")
        if mark_read:
            await self.api.mark_read(self.peer)

    async def select_peer(self, peer: str) -> None:
        self.peer = peer
        box = self.query_one("#compose", Input)
        box.disabled = False
        await self.reload_messages()
        await self.reload()
        box.focus()

    @on(ListView.Selected, "#convlist")
    async def _selected(self, event: ListView.Selected) -> None:
        item = event.item
        if isinstance(item, ConvItem):
            await self.select_peer(item.peer)

    @on(Input.Submitted, "#compose")
    async def _send(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text or not self.peer:
            return
        try:
            await self.api.send(self.peer, text)
        except ApiError as exc:
            self.app.notify(exc.detail or exc.code, title="Not sent", severity="error", timeout=8)
            return
        event.input.value = ""
        await self.reload()


class NetworkView(Vertical):
    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.rows: dict[str, dict] = {}

    def compose(self) -> ComposeResult:
        with Horizontal(id="netbar"):
            yield Select(ASPECTS, value="all", allow_blank=False, id="aspect")
            yield Input(placeholder="Search name or hash", id="q")
        yield DataTable(id="ann", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        self.query_one("#ann", DataTable).add_columns("Name", "Kind", "Hash", "Hops", "Seen")

    @property
    def api(self) -> Api:
        return self.app.api  # type: ignore[attr-defined]

    async def reload(self) -> None:
        aspect = self.query_one("#aspect", Select).value
        q = self.query_one("#q", Input).value.strip()
        rows = await self.api.announces(None if aspect in ("all", Select.BLANK) else str(aspect), q)
        table = self.query_one("#ann", DataTable)
        keep = None
        if table.row_count and table.cursor_row is not None:
            try:
                keep = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
            except Exception:
                keep = None
        table.clear()
        self.rows = {r["destination_hash"]: r for r in rows}
        kinds = {"lxmf.delivery": "peer", "nomadnetwork.node": "node", "lxmf.propagation": "propagation"}
        for r in rows:
            table.add_row(r.get("display_name") or "—", kinds.get(r["aspect"], r["aspect"]), r["destination_hash"],
                          "" if r.get("hops") is None else str(r["hops"]), ago(r["last_seen"]),
                          key=r["destination_hash"])
        if keep and keep in self.rows:
            table.move_cursor(row=list(self.rows).index(keep))

    @on(Select.Changed, "#aspect")
    async def _aspect(self, _e: Select.Changed) -> None:
        await self.reload()

    @on(Input.Submitted, "#q")
    async def _search(self, _e: Input.Submitted) -> None:
        await self.reload()

    @on(DataTable.RowSelected, "#ann")
    async def _row(self, event: DataTable.RowSelected) -> None:
        r = self.rows.get(event.row_key.value or "")
        if not r:
            return
        h, aspect = r["destination_hash"], r["aspect"]
        if aspect == "lxmf.delivery":
            await self.app.open_conversation(h)  # type: ignore[attr-defined]
        elif aspect == "nomadnetwork.node":
            await self.app.action_open_link(f"{h}:/page/index.mu")  # type: ignore[attr-defined]
        elif aspect == "lxmf.propagation":
            try:
                await self.api.set_propagation(h)
                self.app.notify(f"Propagation node set to {short(h)}")
            except ApiError as exc:
                self.app.notify(exc.detail or exc.code, severity="error")

    async def save_selected(self) -> None:
        table = self.query_one("#ann", DataTable)
        if not table.row_count:
            return
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        r = self.rows.get(key or "")
        if r:
            await self.api.put_contact(r["destination_hash"], r.get("display_name"), True)
            self.app.notify(f"Saved to directory: {r.get('display_name') or short(r['destination_hash'])}")


class BrowserView(Vertical):
    """NomadNet page browser: the core fetches pages over Reticulum, this view shows and navigates them.

    Input fields of a page are shown as a small form under the page; links send them along as the link asks
    (micron.link_request). History is kept here, so Back works like in a web browser.
    """

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.node: str | None = None
        self.path = "/page/index.mu"
        self.history: list[tuple[str, str]] = []
        self.inputs: list[micron.Input] = []
        self.transfer: str | None = None       # id of the fetch that is running now (API 1.1.0 progress / abort)
        self.what = ""                          # what that fetch is, for the status line

    def compose(self) -> ComposeResult:
        with Horizontal(id="browserbar"):
            yield Button("←", id="bback")
            yield Button("↻", id="breload")
            yield Button("✕", id="bstop", disabled=True)     # stops the running fetch (also Esc)
            yield Checkbox("Identify", id="bidentify")      # tell the node who we are (Reticulum link.identify)
            yield Input(placeholder="node hash:/page/index.mu – Enter opens", id="addr")
        yield Static("Open a node from the Network list (Nodes) or enter an address above.", id="bstatus", classes="hint")
        yield VerticalScroll(id="bpage")
        yield Vertical(id="bfields")

    @property
    def api(self) -> Api:
        return self.app.api  # type: ignore[attr-defined]

    @property
    def identify(self) -> bool:
        return self.query_one("#bidentify", Checkbox).value

    def begin_transfer(self, what: str) -> str:
        """Start tracking one fetch: our own id lets the core send progress events and lets ✕ / Esc abort it."""
        self.transfer = "tui-" + uuid.uuid4().hex[:16]          # only A-Za-z0-9_- , at most 64 characters
        self.what = what
        self.query_one("#bstop", Button).disabled = False
        return self.transfer

    def end_transfer(self) -> None:
        self.transfer = None
        self.query_one("#bstop", Button).disabled = True

    def on_progress(self, data: dict) -> None:
        """`transfer.progress` event from the core (0..1); other fetches (other front ends) are ignored."""
        if self.transfer and data.get("transfer") == self.transfer:
            pct = int(max(0.0, min(1.0, float(data.get("progress") or 0))) * 100)
            bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
            self.query_one("#bstatus", Static).update(f"{self.what}  {bar} {pct} %   (✕ or Esc stops)")

    async def stop_transfer(self) -> None:
        """Abort the running fetch; the pending request then ends with `cancelled` and says so itself."""
        if self.transfer:
            await self.api.abort(self.transfer)

    async def download(self, node: str, path: str) -> None:
        """Fetch a file of a node and save it under ~/Downloads (or the current folder); never overwrites."""
        status = self.query_one("#bstatus", Static)
        status.update(f"Downloading {path.rsplit('/', 1)[-1]} … (can take a while; ✕ or Esc stops)")
        transfer = self.begin_transfer(f"Downloading {path.rsplit('/', 1)[-1]}")
        try:
            name, data = await self.api.download(node, path, self.identify, transfer=transfer)
        except ApiError as exc:
            status.update(f"{node}:{self.path}")
            self.app.notify(
                "Download cancelled." if exc.code == "cancelled" else
                "This node has not been announced to us yet – try again in a moment." if exc.code == "unknown_destination"
                else f"Download failed: {exc.detail or exc.code}", severity="warning" if exc.code == "cancelled" else "error")
            return
        finally:
            self.end_transfer()
        target = save_download(name, data)
        status.update(f"{node}:{self.path}")
        self.app.notify(f"Saved {target} ({len(data)} B)")

    def values(self) -> dict[str, str]:
        """Current values of the page's input fields (checked checkboxes/radios give their value)."""
        out: dict[str, str] = {}
        for i, inp in enumerate(self.inputs):
            w = self.query_one(f"#bf{i}")
            if isinstance(w, Checkbox):
                if w.value:
                    out[inp.name] = inp.value
                else:
                    out.setdefault(inp.name, "")
            else:
                out[inp.name] = w.value
        return out

    async def open(self, node: str, path: str, fields: dict | None = None, variables: dict | None = None,
                   remember: bool = True, refresh: bool = False) -> None:
        """Load a page. `refresh` (the ↻ button) makes the core ask the node again instead of using its page cache."""
        if remember and self.node and (self.node, self.path) != (node, path):
            self.history.append((self.node, self.path))
        self.node, self.path = node, path
        self.query_one("#addr", Input).value = f"{node}:{path}"
        status = self.query_one("#bstatus", Static)
        status.update("Opening a link to the node … (can take up to a minute; ✕ or Esc stops)")
        transfer = self.begin_transfer("Loading page")
        try:
            page = await self.api.browse(node, path, fields, variables, self.identify, refresh=refresh, transfer=transfer)
        except ApiError as exc:
            status.update(
                "Cancelled." if exc.code == "cancelled" else
                "This node has not been announced to us yet. A path request was sent – press ↻ in a moment."
                if exc.code == "unknown_destination" else
                f"The node is not reachable right now ({exc.code})." if exc.code in ("no_path", "no_link") else
                f"Could not load the page: {exc.detail or exc.code}")
            return
        finally:
            self.end_transfer()
        # API 1.1.0: a page the core already had is marked; ↻ fetches it fresh
        note = f"   (cached, {int(page.get('age') or 0)} s old – ↻ loads it again)" if page.get("cached") else ""
        status.update(f"{node}:{path}{note}")
        await self.show(page.get("content", ""))

    async def show(self, content: str) -> None:
        box, form = self.query_one("#bpage", VerticalScroll), self.query_one("#bfields", Vertical)
        await box.remove_children()
        await form.remove_children()
        await box.mount(MicronView(content))
        # one form entry per input field of the page (radio groups: one checkbox per option)
        self.inputs = [s.input for line in micron.parse(content) for s in line.segs if s.input]
        widgets: list = []
        for i, inp in enumerate(self.inputs):
            if inp.kind in ("checkbox", "radio"):
                widgets.append(Checkbox(f"{inp.name}: {inp.label or inp.value}", value=inp.checked, id=f"bf{i}"))
            else:
                widgets.append(Input(value=inp.value, placeholder=inp.name, password=inp.kind == "password", id=f"bf{i}"))
        if widgets:
            await form.mount(Label("Fields on this page (sent by links that ask for them)", classes="panel-title"), *widgets)
        box.scroll_home(animate=False)

    @on(Input.Submitted, "#addr")
    async def _addr(self, event: Input.Submitted) -> None:
        kind, a, b = micron.resolve_link(event.value, self.node)
        if kind == "page":
            await self.open(a, b)
        elif kind == "file":
            await self.download(a, b)
        else:
            self.app.notify("Address must look like <32 hex>:/page/index.mu", severity="error")

    @on(Button.Pressed, "#bback")
    async def back(self) -> None:
        if self.history:
            node, path = self.history.pop()
            await self.open(node, path, remember=False)

    @on(Button.Pressed, "#breload")
    async def reload_page(self) -> None:
        if self.node:
            await self.open(self.node, self.path, remember=False, refresh=True)

    @on(Button.Pressed, "#bstop")
    async def stop_button(self) -> None:
        await self.stop_transfer()


class PluginPage(VerticalScroll):
    def __init__(self, plugin: str, path: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.plugin, self.path = plugin, path
        self._timer: Any = None

    async def load(self, page: dict | None = None) -> None:
        api: Api = self.app.api  # type: ignore[attr-defined]
        try:
            page = page or await api.plugin_page(self.plugin, self.path)
        except ApiError as exc:
            page = {"children": [{"type": "text", "text": f"Cannot load page: {exc.detail or exc.code}"}]}
        await self.remove_children()
        await self.mount(*build_page(page))
        if self._timer:
            self._timer.stop()
            self._timer = None
        if (seconds := page.get("refresh_seconds") or 0) > 0:      # live values: the core asks for a reload
            self._timer = self.set_timer(max(1, seconds), self._tick)

    async def _tick(self) -> None:
        """Timed reload; skipped (and retried) while the person is typing into a field of the page."""
        focused = self.app.focused
        if focused is not None and self in focused.ancestors:
            self._timer = self.set_timer(2, self._tick)
            return
        await self.load()

    @on(Button.Pressed, ".pg-button")
    async def _button(self, event: Button.Pressed) -> None:
        event.stop()
        if isinstance(event.button, ActionButton):
            await self._run(event.button.node.get("action", ""), dict(event.button.node.get("values") or {}))

    @on(FormView.Submitted)
    async def _submit(self, event: FormView.Submitted) -> None:
        event.stop()
        await self._run(event.action, event.values)

    async def _run(self, action: str, values: dict) -> None:
        api: Api = self.app.api  # type: ignore[attr-defined]
        try:
            result = await api.plugin_action(self.plugin, action, values)
        except ApiError as exc:
            self.app.notify(exc.detail or exc.code, title="Plugin", severity="error")
            return
        await self.load(result.get("page"))


class ConfigView(VerticalScroll):
    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self._building = False

    def compose(self) -> ComposeResult:
        yield Label("Identity", classes="panel-title")
        yield Static("", id="idinfo")
        yield Label("Display name")
        yield Input(id="name")
        yield Label("Announce interval in minutes (0 = only manually)")
        yield Input(id="interval", type="integer")
        with Horizontal(classes="btnrow"):
            yield Button("Save", id="save", variant="primary")
            yield Button("Announce now", id="announce")
        yield Label("Your node (second name)", classes="panel-title")
        yield Static("A NomadNet node that serves the pages below to anyone who opens a link to it.", classes="hint")
        with Horizontal(classes="pluginrow"):
            yield Switch(id="nodeswitch")
            yield Static("", id="nodeinfo")
        yield Label("Node name")
        yield Input(id="nodename")
        yield Button("Save node name", id="savenode")
        yield Label("Pages")
        yield DataTable(id="pagetable", cursor_type="row")
        with Horizontal(classes="btnrow"):
            yield Button("Edit", id="editpage")
            yield Button("Delete", id="delpage")
            yield Input(placeholder="new page, e.g. about.mu", id="newpage")
            yield Button("New page", id="newpagebtn")
        yield Label("Files (offered for download at /file/<name>, max 500 kB each)")
        yield DataTable(id="filetable", cursor_type="row")
        with Horizontal(classes="btnrow"):
            yield Input(placeholder="path of a local file to offer", id="newfile")
            yield Button("Add file", id="addfile")
            yield Button("Delete file", id="delfile")
        yield Label("Propagation node", classes="panel-title")
        yield Static("", id="propinfo")
        yield Button("Sync messages", id="sync")
        yield Label("Plugins", classes="panel-title")
        yield Static("Plugins run with the rights of samvada. Enable only ones you trust. Changes apply at once.", classes="hint")
        yield Vertical(id="pluginlist")

    @property
    def api(self) -> Api:
        return self.app.api  # type: ignore[attr-defined]

    async def reload(self) -> None:
        st, se, pr = await self.api.status(), await self.api.settings(), await self.api.propagation()
        self.query_one("#idinfo", Static).update(
            f"LXMF address: {st['address']}\nIdentity:     {st['identity_hash']}\n"
            f"Announce:     {'ready' if st['announce_ready'] else 'computing proof-of-work, first announce follows'}")
        for wid, val in (("#name", se["display_name"]), ("#interval", str(se["announce_interval_minutes"]))):
            w = self.query_one(wid, Input)
            if not w.has_focus:
                w.value = val
        self.query_one("#propinfo", Static).update(f"Preferred node: {pr.get('node') or 'none'}")
        await self.reload_node()
        await self.reload_plugins()

    async def reload_node(self) -> None:
        node, pages = await self.api.node(), await self.api.node_pages()
        self._building = True                              # setting the switch must not switch the node again
        self.query_one("#nodeswitch", Switch).value = bool(node["enabled"])
        self._building = False
        self.query_one("#nodeinfo", Static).update(
            f"Host a node – {'on, address ' + node['address'] if node['enabled'] and node.get('address') else 'off'}")
        name = self.query_one("#nodename", Input)
        if not name.has_focus:
            name.value = node["name"]
        table = self.query_one("#pagetable", DataTable)
        table.clear(columns=not table.columns)
        if not table.columns:
            table.add_columns("Page", "Size")
        for p in pages:
            table.add_row(p["name"], f"{p['size']} B", key=p["name"])
        table.styles.height = min(len(pages), 8) + 2
        try:
            files = await self.api.node_files()
        except ApiError:                                   # core older than the file API: keep the rest working
            files = []
        ftable = self.query_one("#filetable", DataTable)
        ftable.clear(columns=not ftable.columns)
        if not ftable.columns:
            ftable.add_columns("File", "Size")
        for f in files:
            ftable.add_row(f["name"], f"{f['size']} B", key=f["name"])
        ftable.styles.height = min(len(files), 8) + 2

    def selected_file(self) -> str | None:
        table = self.query_one("#filetable", DataTable)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def selected_page(self) -> str | None:
        table = self.query_one("#pagetable", DataTable)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def edit_page(self, name: str, content: str) -> None:
        async def done(text: str | None) -> None:
            if text is None:
                return
            try:
                await self.api.put_node_page(name, text)
                self.app.notify(f"Saved {name}")
            except ApiError as exc:
                self.app.notify(exc.detail or exc.code, severity="error")
            await self.reload_node()
        self.app.push_screen(EditorScreen(name, content), done)

    async def reload_plugins(self) -> None:
        data = await self.api.plugins()
        box = self.query_one("#pluginlist", Vertical)
        self._building = True
        await box.remove_children()
        rows = []
        for p in data["plugins"]:
            sw = Switch(value=p["enabled"])
            sw.plugin_name = p["name"]  # type: ignore[attr-defined]
            desc = f"{p['title']} {p['version']}"
            if p.get("description"):
                desc += f"\n{p['description']}"
            if p.get("permissions"):
                desc += f"\nasks for: {', '.join(p['permissions'])}"
            rows.append(Horizontal(sw, Static(desc), classes="pluginrow"))
        if not rows:
            rows.append(Static("No plugins found."))
        await box.mount(*rows)
        self._building = False
        for e in data.get("errors", []):
            self.app.notify(e, title="Plugin error", severity="warning")

    @on(Button.Pressed)
    async def _button(self, event: Button.Pressed) -> None:
        bid = event.button.id
        try:
            if bid == "save":
                await self.api.patch_settings(display_name=self.query_one("#name", Input).value.strip(),
                                              announce_interval_minutes=int(self.query_one("#interval", Input).value or 0))
                self.app.notify("Saved")
            elif bid == "announce":
                await self.api.announce(); self.app.notify("Announce sent")
            elif bid == "sync":
                await self.api.sync_propagation(); self.app.notify("Sync started")
            elif bid == "savenode":
                await self.api.patch_node(name=self.query_one("#nodename", Input).value.strip())
                self.app.notify("Node name saved")
                await self.app.refresh_topbar()  # type: ignore[attr-defined]
            elif bid == "editpage" and (page := self.selected_page()):
                self.edit_page(page, (await self.api.node_page(page))["content"])
                return
            elif bid == "delpage" and (page := self.selected_page()):
                await self.api.delete_node_page(page); self.app.notify(f"Deleted {page}")
            elif bid == "addfile":
                box = self.query_one("#newfile", Input)
                src = Path(box.value.strip()).expanduser()
                if not src.is_file():
                    self.app.notify("No such file", severity="error")
                    return
                if src.stat().st_size > 500_000:
                    self.app.notify("File too large (max 500 kB)", severity="error")
                    return
                await self.api.put_node_file(src.name, src.read_bytes())
                box.value = ""
                self.app.notify(f"Offering {src.name}")
            elif bid == "delfile" and (fname := self.selected_file()):
                await self.api.delete_node_file(fname); self.app.notify(f"Deleted {fname}")
            elif bid == "newpagebtn":
                name = self.query_one("#newpage", Input).value.strip()
                if name:
                    name = name if name.endswith(".mu") else name + ".mu"
                    self.query_one("#newpage", Input).value = ""
                    self.edit_page(name, ">" + name[:-3] + "\n\n")
                return
        except (ApiError, ValueError, OSError) as exc:
            self.app.notify(getattr(exc, "detail", "") or str(exc), severity="error")
        await self.reload()

    @on(Switch.Changed)
    async def _switch(self, event: Switch.Changed) -> None:
        if self._building:
            return
        if event.switch.id == "nodeswitch":
            try:
                await self.api.patch_node(enabled=event.value)
            except ApiError as exc:
                self.app.notify(exc.detail or exc.code, severity="error")
            await self.reload_node()
            await self.app.refresh_topbar()  # type: ignore[attr-defined]
            return
        name = getattr(event.switch, "plugin_name", None)
        if not name:
            return
        try:
            await self.api.set_plugin(name, event.value)
        except ApiError as exc:
            self.app.notify(exc.detail or exc.code, severity="error")
        await self.app.refresh_plugin_tabs()  # type: ignore[attr-defined]


class SamvadaTui(App):
    CSS_PATH = "samvada.tcss"
    TITLE = "samvada"
    BINDINGS = [
        Binding("f1", "tab('conv')", "Conversations"),
        Binding("f2", "tab('net')", "Network"),
        Binding("f3", "tab('cfg')", "Settings"),
        Binding("f4", "tab('web')", "Pages"),
        # Actions sit on F-keys because a focused text field (almost always the case in a chat) owns Ctrl+A/E/X/K/U
        # for editing (home, end, cut, ...) and would swallow them. Ctrl+N and Ctrl+S are not used by text fields,
        # so they stay as hidden aliases.
        Binding("f5", "new_conversation", "New"),
        Binding("ctrl+n", "new_conversation", "New", show=False),
        Binding("f6", "rename", "Rename"),
        Binding("f7", "delete_conversation", "Delete"),
        Binding("f8", "announce", "Announce"),
        Binding("f9", "save_node", "Save node"),
        Binding("ctrl+s", "save_node", "Save node", show=False),
        Binding("escape", "stop_transfer", "Stop load", show=False),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self, base_url: str = "http://127.0.0.1:8000", token: str | None = None) -> None:
        super().__init__()
        self.api = Api(base_url, token)
        self.plugin_tabs: dict[str, tuple[str, str]] = {}
        self._net_pending = False
        self.connected = False
        self.links: list[micron.Link] = []     # links of rendered Micron pages; a click calls follow_link(index)

    # -- layout -----------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static("samvada", id="topbar")
        with TabbedContent(initial="conv", id="tabs"):
            with TabPane("Conversations", id="conv"):
                yield ConversationsView(id="convview")
            with TabPane("Network", id="net"):
                yield NetworkView(id="netview")
            with TabPane("Pages", id="web"):
                yield BrowserView(id="webview")
            with TabPane("Settings", id="cfg"):
                yield ConfigView(id="cfgview")
        yield Footer()

    async def on_mount(self) -> None:
        self.run_worker(self._listen(), exclusive=True, name="events")

    async def on_unmount(self) -> None:
        await self.api.close()

    # -- live data ------------------------------------------------------------------
    async def _listen(self) -> None:
        while True:
            try:
                async for name, data in self.api.events():
                    if not self.connected:
                        self.connected = True
                    await self._on_event(name, data)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            self.connected = False
            self._set_topbar(None)
            await asyncio.sleep(3)

    async def _on_event(self, name: str, data: dict) -> None:
        if name == "hello":
            await self.refresh_all()
        elif name in ("lxmf.received", "lxmf.state"):
            conv = self.query_one(ConversationsView)
            await conv.reload()
            if name == "lxmf.received" and data.get("peer") != conv.peer:
                who = conv.names.get(data.get("peer", "")) or short(data.get("peer", "?" * 12))
                self.notify(f"New message from {who}")
        elif name == "transfer.progress":
            self.query_one(BrowserView).on_progress(data)
        elif name == "announce.sent":
            await self.refresh_topbar()          # the core announced itself: readiness / node info may have changed
        elif name == "announce.received" and not self._net_pending:
            self._net_pending = True
            self.set_timer(2.0, self._net_refresh)

    async def _net_refresh(self) -> None:
        self._net_pending = False
        try:
            await self.query_one(NetworkView).reload()
        except Exception:
            pass

    async def refresh_all(self) -> None:
        try:
            st = await self.api.status()
        except ApiError:
            self._set_topbar(None)
            return
        self._set_topbar(st)
        await self.query_one(ConversationsView).reload()
        await self.query_one(NetworkView).reload()
        await self.query_one(ConfigView).reload()
        await self.refresh_plugin_tabs()

    def _set_topbar(self, st: dict | None) -> None:
        bar = self.query_one("#topbar", Static)
        if st is None:
            bar.update(Text(" samvada – not connected, retrying …", style="bold red"))
            return
        t = Text(" samvada ", style="bold")
        t.append(f" {st.get('display_name') or '?'} ", style="reverse")
        node = st.get("node") or {}
        if node.get("enabled"):
            t.append(f"  node: {node.get('name')}", style="bold")
        t.append(f"  {st['address']}")
        if not st.get("announce_ready"):
            t.append("   (announce: computing proof-of-work)", style="yellow")
        bar.update(t)

    async def refresh_topbar(self) -> None:
        try:
            self._set_topbar(await self.api.status())
        except ApiError:
            self._set_topbar(None)

    async def refresh_plugin_tabs(self) -> None:
        try:
            side = (await self.api.plugins())["sidebar"]
        except ApiError:
            return
        tabs = self.query_one("#tabs", TabbedContent)
        want: dict[str, tuple[str, str, str]] = {}
        for s in side:
            tid = "pl-" + re.sub(r"[^a-zA-Z0-9_-]", "_", f"{s['plugin']}-{s['path'].strip('/') or 'index'}")
            want[tid] = (s["plugin"], s["path"], s["title"])
        for tid in list(self.plugin_tabs):
            if tid not in want:
                await tabs.remove_pane(tid)
                del self.plugin_tabs[tid]
        for tid, (plugin, path, title) in want.items():
            if tid not in self.plugin_tabs:
                self.plugin_tabs[tid] = (plugin, path)
                await tabs.add_pane(TabPane(title, PluginPage(plugin, path), id=tid))

    @on(TabbedContent.TabActivated)
    async def _tab(self, event: TabbedContent.TabActivated) -> None:
        pane_id = event.pane.id or ""
        if pane_id in self.plugin_tabs:
            page = event.pane.query_one(PluginPage)
            await page.load()

    # -- actions ----------------------------------------------------------------------
    def action_tab(self, tab: str) -> None:
        # A focused widget in the old tab would pull the view back to that tab, so drop focus first.
        self.set_focus(None)
        self.query_one("#tabs", TabbedContent).active = tab

    async def open_conversation(self, peer: str) -> None:
        self.action_tab("conv")
        await self.query_one(ConversationsView).select_peer(peer)

    def action_new_conversation(self) -> None:
        async def done(value: str | None) -> None:
            if not value:
                return
            h = value.lower().replace("<", "").replace(">", "")
            if not HASH_RE.match(h):
                self.notify("An address has 32 hexadecimal characters.", severity="error")
                return
            await self.open_conversation(h)
        self.push_screen(PromptScreen("Address of the peer (32 hex characters)", placeholder="e.g. 1a2b…"), done)

    def action_rename(self) -> None:
        conv = self.query_one(ConversationsView)
        if not conv.peer:
            return

        async def done(value: str | None) -> None:
            if value is None:
                return
            await self.api.put_contact(conv.peer, value or None, False)
            await conv.reload()
        self.push_screen(PromptScreen("Name for this peer", value=conv.names.get(conv.peer, "")), done)

    async def action_delete_conversation(self) -> None:
        conv = self.query_one(ConversationsView)
        if conv.peer:
            await self.api.delete_conversation(conv.peer)
            conv.peer = None
            self.query_one("#msgs", RichLog).clear()
            self.query_one("#compose", Input).disabled = True
            await conv.reload()

    async def action_stop_transfer(self) -> None:
        await self.query_one(BrowserView).stop_transfer()

    async def action_announce(self) -> None:
        try:
            await self.api.announce()
            self.notify("Announce sent")
        except ApiError as exc:
            self.notify(exc.detail or exc.code, severity="error")

    async def action_save_node(self) -> None:
        await self.query_one(NetworkView).save_selected()

    # -- links ---------------------------------------------------------------------------
    def register_link(self, link: micron.Link) -> int:
        """Called while Micron is rendered: remembers the link and returns the id its click action carries."""
        if len(self.links) > 5000:     # keep memory bounded; old pages are long gone by then
            self.links.clear()
        self.links.append(link)
        return len(self.links) - 1

    async def action_follow_link(self, index: int) -> None:
        if not 0 <= index < len(self.links):
            return
        browser = self.query_one(BrowserView)
        link = self.links[index]
        kind, a, b = micron.resolve_link(link.target, browser.node)
        if kind == "page":
            fields, variables = micron.link_request(link, browser.values())
            self.action_tab("web")
            await browser.open(a, b, fields, variables)
        elif kind == "file":
            await browser.download(a, b)
        elif kind == "lxmf":
            await self.open_conversation(a)
        else:
            self.notify(f"Not supported yet: {link.target}", severity="warning")

    async def action_open_link(self, target: str) -> None:
        kind, a, b = micron.resolve_link(target, None)
        if kind == "page":
            self.action_tab("web")
            await self.query_one(BrowserView).open(a, b)
        elif kind == "file":
            self.action_tab("web")
            await self.query_one(BrowserView).download(a, b)
        elif kind == "lxmf":
            await self.open_conversation(a)
        else:
            self.notify(f"Not supported yet: {target}", severity="warning")
