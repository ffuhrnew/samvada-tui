import asyncio
import time
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parent / "plugins"   # copy of the core example plugin, used as fixture


class FakeEngine:
    """Stands in for the real Engine so API and plugin tests need no Reticulum."""
    address = "a" * 32
    identity_hash = "b" * 32
    announce_ready = True

    def __init__(self, store):
        self.store = store
        self.sent, self.watched, self.name = [], {}, "Tester"
        self.known = {"c" * 32}

    display_name = property(lambda self: self.name)

    def start(self, loop): self.loop = loop
    def stop(self): pass
    def set_display_name(self, name): self.name = name
    def announce(self): self.announced = True
    def watch_aspect(self, a): self.watched[a] = self.watched.get(a, 0) + 1
    def unwatch_aspect(self, a): self.watched[a] = self.watched.get(a, 1) - 1
    def has_path(self, h): return h in self.known
    def request_path(self, h): self.requested = h
    def hops_to(self, h): return 2 if h in self.known else None
    def set_propagation_node(self, h): self.store.set_setting("propagation_node", h)
    def sync_propagation(self): self.synced = True
    def propagation_status(self): return {"node": self.store.get_setting("propagation_node"), "state": 0, "progress": 0.0}

    def send(self, destination_hash, content, title="", method="direct"):
        from samvada.errors import UnknownDestination
        if destination_hash not in self.known:
            raise UnknownDestination(destination_hash)
        msg = {"hash": f"{len(self.sent):064x}", "peer": destination_hash, "direction": "out", "source": self.address,
               "destination": destination_hash, "title": title, "content": content, "state": "outbound",
               "method": method, "timestamp": time.time()}
        self.store.add_message(msg)
        self.sent.append(msg)
        return msg


def build_app(tmp_path, **kw):
    """App wired to a FakeEngine that shares the app's own store."""
    from samvada.app import App
    app = App(tmp_path / "storage", [PLUGINS], **kw, engine=object())
    app.engine = FakeEngine(app.store)
    app.host.backend = app.engine
    return app


def run(coro):
    return asyncio.run(coro)
