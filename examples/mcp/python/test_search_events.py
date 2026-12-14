"""Offline test: runs a local MCP server that mimics VenuNite's search_events
over Streamable HTTP and drives search_events.py against it.

Run: python3 -m unittest -v (in this folder, after pip install -r requirements.txt uvicorn)
"""
import asyncio
import contextlib
import io
import json
import socket
import threading
import time
import unittest
from typing import Any, Optional

import uvicorn
from mcp.server.mcpserver import MCPServer

import search_events as example

SEEN = {"auth": [], "args": []}


def sample_event(event_id: int, title: str) -> dict:
    return {
        "event_id": event_id,
        "event_url": f"https://venunite.com/events/{event_id}?utm_source=mcp",
        "source_url": "https://example.org/event",
        "ticket_link_status": "available",
        "title": title,
        "slug": f"event-{event_id}",
        "description": None,
        "start": "2026-12-19T02:00:00Z",
        "end": None,
        "cost_text": None,
        "is_free": True,
        "cost_numeric": 0,
        "age": None,
        "category": "music",
        "url": "https://example.org/event",
        "image_url": None,
        "venue": {"name": "The Parish", "city": "Austin", "state": "TX"},
    }


mock = MCPServer("venunite-mock")


@mock.tool(name="search_events", structured_output=True)
def search_events_tool(
    query_text: Optional[str] = None,
    place_name: Optional[str] = None,
    date_start: Optional[str] = None,
    categories: Optional[list[str]] = None,
    vibe_tags: Optional[list[str]] = None,
    max_cost: Optional[float] = None,
    limit: int = 20,
) -> dict[str, Any]:
    SEEN["args"].append({k: v for k, v in locals().items() if v is not None})
    if place_name == "Nowhere":
        return {"results": [], "applied_filters": {}, "validation_errors": ["place_name not found"], "error": None}
    return {"results": [sample_event(1, "Jazz night"), sample_event(2, "Songwriter round")][:limit],
            "applied_filters": {"place_name": place_name}, "validation_errors": [], "error": None}


class RecordAuth:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            SEEN["auth"].append(headers.get(b"authorization", b"").decode())
        await self.app(scope, receive, send)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SearchEventsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = free_port()
        app = RecordAuth(mock.streamable_http_app(streamable_http_path="/v1/mcp/"))
        cls.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.time() + 10
        while not cls.server.started and time.time() < deadline:
            time.sleep(0.05)
        cls.url = f"http://127.0.0.1:{port}/v1/mcp/"

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=5)

    def setUp(self):
        SEEN["auth"].clear()
        SEEN["args"].clear()

    def test_keyless_search_prints_events(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = example.main(["live music", "--place", "Austin, TX", "--dates", "this weekend",
                                 "--max-cost", "0", "--limit", "2", "--url", self.url])
        self.assertEqual(code, 0)
        self.assertIn("Jazz night", out.getvalue())
        self.assertIn("The Parish, Austin, TX | Free", out.getvalue())
        self.assertEqual(SEEN["args"][-1], {"query_text": "live music", "place_name": "Austin, TX",
                                            "date_start": "this weekend", "max_cost": 0.0, "limit": 2})
        self.assertTrue(all(value == "" for value in SEEN["auth"]))

    def test_api_key_is_sent_as_bearer(self):
        async def call():
            async with example.connect(self.url, api_key="vn_live_test") as client:
                return await example.search_events(client, place_name="Austin, TX", vibe_tags=["family-friendly"])

        results = asyncio.run(call())
        self.assertEqual(len(results), 2)
        self.assertIn("Bearer vn_live_test", SEEN["auth"])
        self.assertEqual(SEEN["args"][-1]["vibe_tags"], ["family-friendly"])

    def test_validation_errors_raise(self):
        with self.assertRaises(RuntimeError) as caught:
            example.main(["--place", "Nowhere", "--url", self.url])
        self.assertIn("place_name not found", str(caught.exception))

    def test_json_output(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            example.main(["jazz", "--json", "--limit", "1", "--url", self.url])
        self.assertEqual(json.loads(out.getvalue())[0]["event_id"], 1)


if __name__ == "__main__":
    unittest.main()
