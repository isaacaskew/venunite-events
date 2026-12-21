#!/usr/bin/env python3
"""Call the VenuNite MCP server from your own code or agent.

Needs Python 3.11+ and the official MCP Python SDK 2.x:

    python3 -m pip install -r requirements.txt
    python3 search_events.py "live music" --place "Austin, TX" --dates "this weekend"
    python3 search_events.py --place "Oakland, CA" --vibe family-friendly --max-cost 0

Searching needs no key. If you set VENUNITE_API_KEY (a free account key or a
paid one), it is sent as a Bearer token and your calls use that account's
limits instead of the anonymous ones. VENUNITE_MCP_URL overrides the server address (used
by the tests).

In an agent, `search_events_tool()` below is the whole integration: hand the
tool list from `client.list_tools()` to your model and forward its tool calls.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional

from mcp import Client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

DEFAULT_URL = "https://mcp.venunite.com/v1/mcp/"
USER_AGENT = "venunite-examples/1.0 (+https://github.com/isaacaskew/venunite-events)"


@asynccontextmanager
async def connect(url: Optional[str] = None, api_key: Optional[str] = None) -> AsyncIterator[Client]:
    """Open an MCP session over Streamable HTTP, with a Bearer key if one is given."""
    url = url or os.environ.get("VENUNITE_MCP_URL") or DEFAULT_URL
    api_key = api_key if api_key is not None else os.environ.get("VENUNITE_API_KEY")
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    try:
        async with create_mcp_http_client(headers=headers) as http_client:
            async with Client(streamable_http_client(url, http_client=http_client), raise_exceptions=True) as client:
                yield client
    except BaseExceptionGroup as group:
        # The SDK runs the session in task groups; surface a lone error as itself.
        inner: BaseException = group
        while isinstance(inner, BaseExceptionGroup) and len(inner.exceptions) == 1:
            inner = inner.exceptions[0]
        if isinstance(inner, Exception) and not isinstance(inner, BaseExceptionGroup):
            raise inner from None
        raise


def tool_payload(result: Any) -> Dict[str, Any]:
    """Prefer structured content; fall back to the JSON text block."""
    payload = getattr(result, "structured_content", None)
    if payload is None:
        for block in getattr(result, "content", None) or []:
            text = getattr(block, "text", None)
            if text:
                try:
                    payload = json.loads(text)
                    break
                except ValueError:
                    continue
    if not isinstance(payload, dict):
        raise RuntimeError("search_events returned no structured result.")
    if getattr(result, "is_error", False) or payload.get("error") or payload.get("validation_errors"):
        detail = payload.get("error") or payload.get("validation_errors")
        raise RuntimeError(f"search_events failed: {detail}")
    return payload


async def search_events(client: Client, **arguments: Any) -> List[Dict[str, Any]]:
    """Call search_events, dropping arguments that are None."""
    clean = {name: value for name, value in arguments.items() if value is not None}
    result = await client.call_tool("search_events", clean)
    return tool_payload(result).get("results", [])


def format_event(event: Dict[str, Any]) -> str:
    venue = event.get("venue") or {}
    where = ", ".join(str(p) for p in (venue.get("name"), venue.get("city"), venue.get("state")) if p)
    cost = "Free" if event.get("is_free") else (event.get("cost_text") or "Price not listed")
    link = event.get("event_url") or event.get("source_url") or ""
    return f"{event.get('start') or 'Date TBA'}  {event.get('title')}\n    {where} | {cost}\n    {link}".rstrip()


async def run(args: argparse.Namespace) -> int:
    async with connect(args.url) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        if "search_events" not in tools:
            raise RuntimeError(f"search_events is not offered by this server (found: {sorted(tools)}).")
        events = await search_events(
            client,
            query_text=args.query,
            place_name=args.place,
            date_start=args.dates,
            categories=args.category or None,
            vibe_tags=args.vibe or None,
            max_cost=args.max_cost,
            limit=args.limit,
        )
    if args.json:
        print(json.dumps(events, indent=2))
    elif not events:
        print("No events matched. Try a wider date range or a nearby city.")
    else:
        print("\n".join(format_event(event) for event in events))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Search events with the VenuNite MCP server.")
    parser.add_argument("query", nargs="?", help='free text, e.g. "jazz" or "comedy open mic"')
    parser.add_argument("--place", help='city or place name, e.g. "Denver, CO"')
    parser.add_argument("--dates", help='a date or words like "today", "tonight", "this weekend"')
    parser.add_argument("--category", action="append", help="e.g. music, comedy, food-drink (repeatable)")
    parser.add_argument("--vibe", action="append", help="e.g. family-friendly, all-ages (repeatable)")
    parser.add_argument("--max-cost", type=float, help="0 for free events only")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--json", action="store_true", help="print raw results")
    parser.add_argument("--url", help=f"server URL (default {DEFAULT_URL})")
    args = parser.parse_args(argv)
    if not (args.query or args.place):
        parser.error("give a query, a --place, or both")
    return asyncio.run(run(args))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
