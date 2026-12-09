"""Small async client for the samvada API (HTTP + WebSocket)."""
from __future__ import annotations
import asyncio
from typing import Any, AsyncIterator

import aiohttp


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.status, self.code, self.detail = status, code, detail


class Api:
    def __init__(self, base_url: str, token: str | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.token = token
        self._session: aiohttp.ClientSession | None = None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def request(self, method: str, url_path: str, json: Any = None, **query: Any) -> Any:
        params = {k: v for k, v in query.items() if v is not None}
        try:
            async with self.session().request(method, self.base + url_path, json=json, params=params) as r:
                try:
                    data = await r.json()
                except (aiohttp.ContentTypeError, ValueError):
                    data = {}
                if r.status >= 400:
                    raise ApiError(r.status, str(data.get("error", r.reason)), str(data.get("detail", "")))
                return data
        except aiohttp.ClientError as exc:
            raise ApiError(0, "unreachable", str(exc)) from exc

    # -- convenience ----------------------------------------------------------
    async def status(self): return await self.request("GET", "/api/v1/status")
    async def settings(self): return await self.request("GET", "/api/v1/settings")
    async def patch_settings(self, **kw): return await self.request("PATCH", "/api/v1/settings", kw)
    async def announce(self): return await self.request("POST", "/api/v1/announce", {})
    async def conversations(self): return await self.request("GET", "/api/v1/conversations")
    async def messages(self, peer: str, limit: int = 100): return await self.request("GET", f"/api/v1/conversations/{peer}/messages", limit=limit)
    async def send(self, peer: str, content: str, method: str = "direct"):
        return await self.request("POST", f"/api/v1/conversations/{peer}/messages", {"content": content, "method": method})
    async def mark_read(self, peer: str): return await self.request("POST", f"/api/v1/conversations/{peer}/read", {})
    async def delete_conversation(self, peer: str): return await self.request("DELETE", f"/api/v1/conversations/{peer}")
    async def announces(self, aspect: str | None = None, q: str | None = None, limit: int = 300):
        return await self.request("GET", "/api/v1/announces", aspect=aspect, q=q or None, limit=limit)
    async def directory(self): return await self.request("GET", "/api/v1/directory")
    async def put_contact(self, peer: str, name: str | None, favourite: bool = False):
        return await self.request("PUT", f"/api/v1/directory/{peer}", {"name": name, "favourite": favourite})
    async def propagation(self): return await self.request("GET", "/api/v1/propagation")
    async def set_propagation(self, node: str | None): return await self.request("PUT", "/api/v1/propagation", {"node": node})
    async def sync_propagation(self): return await self.request("POST", "/api/v1/propagation/sync", {})
    async def plugins(self): return await self.request("GET", "/api/v1/plugins")
    async def set_plugin(self, name: str, enabled: bool):
        return await self.request("POST", f"/api/v1/plugins/{name}/{'enable' if enabled else 'disable'}", {})
    async def plugin_page(self, name: str, path: str = "/"): return await self.request("GET", f"/api/v1/plugins/{name}/page", path=path)
    async def plugin_action(self, name: str, action: str, values: dict):
        return await self.request("POST", f"/api/v1/plugins/{name}/actions/{action}", values)

    async def events(self) -> AsyncIterator[tuple[str, dict]]:
        """Yields (event, data) until the connection ends."""
        async with self.session().ws_connect(self.base.replace("http", "ws", 1) + "/ws", heartbeat=30) as ws:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        body = msg.json()
                    except ValueError:
                        continue
                    yield str(body.get("event", "")), body.get("data") or {}

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
