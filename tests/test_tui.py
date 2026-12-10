"""Text UI against the real API (fake engine, so no Reticulum needed)."""
import time

import pytest

pytest.importorskip("textual")

from aiohttp.test_utils import TestServer
from textual.widgets import DataTable, Input, RichLog, Switch, TabbedContent

from samvada.testing import KNOWN_PEER, build_app, run
from samvada.api import create_app
from samvada_tui.micron import parse, plain
from samvada_tui.app import ConversationsView, NetworkView, PluginPage, SamvadaTui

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
        switch = app.query(Switch).first()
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
