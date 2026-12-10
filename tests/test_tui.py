"""Text UI against the real API (fake engine, so no Reticulum needed)."""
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
    assert resolve_link(f"{b}:/file/a.zip", a)[0] == "unsupported"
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
        e.fetch_page = lambda n, p, f=None, v=None: (calls.append((p, f, v)), orig(n, p, f, v))[1]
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
