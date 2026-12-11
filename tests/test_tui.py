"""Text UI against the real API (fake engine, so no Reticulum needed)."""
import asyncio
import time

import pytest

pytest.importorskip("textual")

from aiohttp.test_utils import TestServer
from textual.widgets import DataTable, Input, RichLog, Switch, TabbedContent

from samvada.testing import KNOWN_PEER, build_app, run
from samvada.api import create_app
from samvada_tui.micron import parse, plain
from samvada_tui.app import BrowserView, ConversationsView, NetworkView, PluginPage, SamvadaTui

PEER = KNOWN_PEER


def with_tui(tmp_path, fn):
    async def go():
        core = build_app(tmp_path)
        core.host.start()
        server = TestServer(create_app(core))
        await server.start_server()
        try:
            app = SamvadaTui(str(server.make_url("/")).rstrip("/"))
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause(0.5)
                return await fn(app, pilot, core)
        finally:
            await server.close()
    return run(go())


def test_micron_parser():
    src = "# c\n>Head\n`!bold`! `F0f0green`f `[Label`abc:/p.mu]\n-\n`=\n`!raw`!\n`="
    lines = parse(src)
    assert lines[0].kind == "heading" and lines[0].segs[0].text == "Head"
    assert lines[1].segs[0].style.bold and lines[1].segs[2].style.fg == "#00ff00"
    assert lines[1].segs[-1].link.target == "abc:/p.mu"
    assert lines[2].kind == "divider"
    assert lines[3].segs[0].text == "`!raw`!"
    assert plain("`!a`!b") == "ab"


def test_status_bar_and_conversation(tmp_path):
    async def t(app, pilot, core):
        bar = str(app.query_one("#topbar").render())
        assert "Tester" in bar and "a" * 32 in bar
        core.store.add_message({"hash": "1" * 64, "peer": PEER, "direction": "in", "source": PEER,
                                "destination": "a" * 32, "title": "", "content": "hello there", "state": "delivered",
                                "method": "direct", "timestamp": time.time()})
        await app.query_one(ConversationsView).reload()
        await app.query_one(ConversationsView).select_peer(PEER)
        await pilot.pause(0.3)
        log = app.query_one("#msgs", RichLog)
        assert any("hello there" in line.text for line in log.lines)
        box = app.query_one("#compose", Input)
        box.value = "answer"
        await pilot.press("enter")
        await pilot.pause(0.5)
        assert core.engine.sent and core.engine.sent[-1]["content"] == "answer"
        assert any("answer" in line.text for line in app.query_one("#msgs", RichLog).lines)
    with_tui(tmp_path, t)


def test_network_list_and_open(tmp_path):
    async def t(app, pilot, core):
        core.store.upsert_announce("e" * 32, "lxmf.delivery", None, "Erika", 2)
        await app.query_one(NetworkView).reload()
        table = app.query_one("#ann", DataTable)
        assert table.row_count == 1 and table.get_row_at(0)[0] == "Erika"
        await app.open_conversation("e" * 32)
        await pilot.pause(0.3)
        assert app.query_one("#tabs", TabbedContent).active == "conv"
        assert app.query_one(ConversationsView).peer == "e" * 32
    with_tui(tmp_path, t)


def test_plugin_tab_and_form(tmp_path):
    async def t(app, pilot, core):
        assert not app.plugin_tabs
        await app.query_one("ConfigView").reload()
        switch = next(s for s in app.query(Switch) if getattr(s, "plugin_name", None))
        assert switch.plugin_name == "ping" and switch.value is False
        switch.value = True
        await pilot.pause(0.8)
        assert "ping" in core.host.active and len(app.plugin_tabs) == 1
        app.action_tab(next(iter(app.plugin_tabs)))
        await pilot.pause(0.8)
        page = app.query_one(PluginPage)
        field = page.query("Input").first()
        field.value = "c" * 32
        await pilot.click("#submit")
        await pilot.pause(0.8)
        assert any("path known" in str(w.render()) for w in page.query("Static"))
        switch.value = False
        await pilot.pause(0.8)
        assert not app.plugin_tabs
    with_tui(tmp_path, t)


def test_switch_tab_with_focus_in_conversation(tmp_path):
    async def t(app, pilot, core):
        await app.query_one(ConversationsView).select_peer(PEER)
        await pilot.press("f2")
        await pilot.pause(0.3)
        assert app.query_one("#tabs", TabbedContent).active == "net"
        await pilot.press("f3")
        await pilot.pause(0.3)
        assert app.query_one("#tabs", TabbedContent).active == "cfg"
    with_tui(tmp_path, t)


def test_micron_links():
    from samvada_tui.micron import Link, link_request, resolve_link
    a, b = "a" * 32, "b" * 32
    assert resolve_link(f"{b}:/page/x.mu", a) == ("page", b, "/page/x.mu")
    assert resolve_link(":/page/y.mu", a) == ("page", a, "/page/y.mu")
    assert resolve_link(b.upper(), a) == ("page", b, "/page/index.mu")
    assert resolve_link(f"lxmf@{b}", a) == ("lxmf", b, "")
    assert resolve_link(f"{b}:/file/a.zip", a) == ("file", b, "/file/a.zip")    # download since core API 1.0.0
    assert resolve_link(f"{b}:/other/x", a)[0] == "unsupported"
    values = {"name": "Erika", "agree": "1"}
    assert link_request(Link("x", "t", ["name", "x=1"]), values) == ({"name": "Erika"}, {"x": "1"})
    assert link_request(Link("x", "t", ["*"]), values) == (values, {})


NODE = "d" * 32


def test_page_browser_follows_links_with_fields(tmp_path):
    async def t(app, pilot, core):
        e = core.engine
        e.remote_pages[(NODE, "/page/index.mu")] = b">Welcome\n`<20|name`>  `[Send`:/page/hi.mu`name|x=7]"
        e.remote_pages[(NODE, "/page/hi.mu")] = b">Hi page\nYou were greeted."
        calls = []
        orig = e.fetch_page
        e.fetch_page = lambda n, p, f=None, v=None, *rest, **kw: (calls.append((p, f, v)), orig(n, p, f, v, *rest, **kw))[1]
        await app.action_open_link(f"{NODE}:/page/index.mu")
        await pilot.pause(0.5)
        browser = app.query_one(BrowserView)
        assert app.query_one("#tabs", TabbedContent).active == "web"
        assert any("Welcome" in str(w.render()) for w in browser.query(".mc-line"))
        browser.query_one("#bf0", Input).value = "Erika"
        send = next(i for i, l in enumerate(app.links) if l.target == ":/page/hi.mu")
        await app.action_follow_link(send)
        await pilot.pause(0.5)
        assert calls[-1] == ("/page/hi.mu", {"name": "Erika"}, {"x": "7"})
        assert any("greeted" in str(w.render()) for w in browser.query(".mc-line"))
        await browser.back()
        await pilot.pause(0.5)
        assert browser.path == "/page/index.mu"
        await app.action_open_link(f"{'e' * 32}:/page/index.mu")      # never announced
        await pilot.pause(0.5)
        assert "not been announced" in str(browser.query_one("#bstatus").render())
    with_tui(tmp_path, t)


def test_own_node_settings(tmp_path):
    async def t(app, pilot, core):
        app.action_tab("cfg")
        await pilot.pause(0.3)
        cfg = app.query_one("ConfigView")
        app.query_one("#nodeswitch", Switch).value = True
        await pilot.pause(0.5)
        assert core.engine.node_enabled is True
        assert "node: Test Node" in str(app.query_one("#topbar").render())
        app.query_one("#nodename", Input).value = "My Node"
        await pilot.click("#savenode")
        await pilot.pause(0.5)
        assert core.engine.node_name == "My Node"
        cfg.edit_page("about.mu", ">About\n")                          # opens the editor screen
        await pilot.pause(0.3)
        app.screen.query_one("#editarea").text = ">About\nThis is me."
        await pilot.press("ctrl+s")
        await pilot.pause(0.5)
        assert core.pages.read("about.mu").decode() == ">About\nThis is me."
        assert cfg.query_one("#pagetable").row_count >= 1
    with_tui(tmp_path, t)


def test_new_ui_nodes_render():
    """Core API 1.0.0 nodes (keyvalue, bullets, progress, divider, button, select/multiline/password fields)."""
    from samvada_tui.render import ActionButton, FormView, build_page, progress_text
    assert progress_text(0.5, "Sync", width=10).plain == "Sync [█████░░░░░] 50 %"
    assert progress_text(None, "Wait", width=4).plain == "Wait [░░░░] …"
    page = {"title": "t", "refresh_seconds": 5, "children": [
        {"type": "keyvalue", "items": [{"key": "Hops", "value": 2}]}, {"type": "bullets", "items": ["a", "b"]},
        {"type": "progress", "value": 0.2, "label": "x"}, {"type": "divider"},
        {"type": "button", "label": "Go", "action": "act", "values": {"k": 1}},
        {"type": "form", "action": "f", "submit": "Send", "fields": [
            {"type": "field", "name": "s", "label": "S", "kind": "select", "default": "b", "help": "h",
             "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}]}]},
        {"type": "future-node"}]}
    widgets = build_page(page)
    assert len(widgets) == 7
    assert isinstance(widgets[4], ActionButton) and isinstance(widgets[5], FormView)


def test_file_download_is_saved_safely(tmp_path, monkeypatch):
    from samvada_tui.app import save_download
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    first = save_download("../../evil name.txt", b"1")          # path parts of a remote name must not escape
    second = save_download("../../evil name.txt", b"2")         # an existing file is not overwritten
    assert first.parent == second.parent == tmp_path and first != second
    assert first.read_bytes() == b"1" and second.read_bytes() == b"2"


def test_browser_identify_and_file_download(tmp_path, monkeypatch):
    """Identify checkbox reaches the core; a /file/ link downloads through GET /api/v1/files/{node}."""
    from samvada.nomadnet import Fetched
    from textual.widgets import Checkbox
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    async def t(app, pilot, core):
        e = core.engine
        e.remote_pages[(NODE, "/page/index.mu")] = b">Files\n`[Get`:/file/doc.txt]"
        e.remote_pages[(NODE, "/file/doc.txt")] = Fetched(b"file bytes", "doc.txt")
        browser = app.query_one(BrowserView)
        browser.query_one("#bidentify", Checkbox).value = True
        await app.action_open_link(f"{NODE}:/page/index.mu")
        await pilot.pause(0.5)
        assert e.identified is True
        link = next(i for i, l in enumerate(app.links) if l.target == ":/file/doc.txt")
        await app.action_follow_link(link)
        await pilot.pause(0.5)
        assert (tmp_path / "doc.txt").read_bytes() == b"file bytes"
    with_tui(tmp_path, t)


def test_own_node_files(tmp_path):
    async def t(app, pilot, core):
        app.action_tab("cfg")
        await pilot.pause(0.3)
        api = app.api
        await api.put_node_file("hello.txt", b"hi")
        assert [f["name"] for f in await api.node_files()] == ["hello.txt"]
        await api.delete_node_file("hello.txt")
        assert await api.node_files() == []
    with_tui(tmp_path, t)


def test_browser_cache_note_and_reload_refreshes(tmp_path):
    """API 1.1.0: a cached page is marked with its age; the reload button fetches it again instead of the cache."""
    async def t(app, pilot, core):
        e = core.engine
        e.remote_pages[(NODE, "/page/index.mu")] = b">Cached page"
        await app.action_open_link(f"{NODE}:/page/index.mu")
        await pilot.pause(0.5)
        browser = app.query_one(BrowserView)
        assert "cached" not in str(browser.query_one("#bstatus").render())
        assert e.fetch_count == 1
        await browser.open(NODE, "/page/index.mu", remember=False)          # same page again: from the core's cache
        status = str(browser.query_one("#bstatus").render())
        assert "cached" in status and e.fetch_count == 1
        await browser.reload_page()                                            # the ↻ button: refresh=1
        assert e.fetch_count == 2
        assert "cached" not in str(browser.query_one("#bstatus").render())
    with_tui(tmp_path, t)


def test_browser_shows_progress_and_stops_a_download(tmp_path, monkeypatch):
    """A running download shows `transfer.progress`; ✕ / Esc aborts it through DELETE /transfers/{id}."""
    import threading
    from samvada.errors import BrowseError
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    async def t(app, pilot, core):
        started = threading.Event()

        def slow(node, path, fields=None, variables=None, identify=False, file=False, on_progress=None, cancel=None):
            if on_progress:
                on_progress(0.5)
            started.set()
            if cancel.wait(10):
                raise BrowseError("cancelled", "The transfer was cancelled.")
            raise BrowseError("request_failed", "timeout")

        core.engine.fetch_page = slow
        browser = app.query_one(BrowserView)
        task = asyncio.ensure_future(browser.download(NODE, "/file/big.bin"))
        await asyncio.get_running_loop().run_in_executor(None, started.wait, 5)
        await pilot.pause(0.5)
        assert "50 %" in str(browser.query_one("#bstatus").render())
        assert browser.query_one("#bstop").disabled is False
        await pilot.press("escape")                                           # app-level binding
        await asyncio.wait_for(task, 5)
        assert browser.transfer is None and browser.query_one("#bstop").disabled is True
        assert not list(tmp_path.glob("big.bin*"))                            # nothing was saved
    with_tui(tmp_path, t)


def test_action_keys_work_while_a_text_field_has_focus(tmp_path):
    """Text fields own Ctrl+A/E/X (home, end, cut); the app's actions must still be reachable from them."""
    async def t(app, pilot, core):
        app.action_tab("net")
        await pilot.pause(0.3)
        app.query_one("#q", Input).focus()
        await pilot.pause(0.2)
        bound = {b.key for b in SamvadaTui.BINDINGS}
        assert {"f5", "f6", "f7", "f8", "f9"} <= bound
        assert not ({"ctrl+a", "ctrl+e", "ctrl+x"} & bound)          # a focused Input would swallow them
        assert not getattr(core.engine, "announced", False)
        await pilot.press("f8")                                         # announce, while a text field has focus
        await pilot.pause(0.5)
        assert core.engine.announced is True
    with_tui(tmp_path, t)
