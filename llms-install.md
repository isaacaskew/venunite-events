# Installing the VenuNite Events MCP server

VenuNite Events is a hosted remote MCP server. There is nothing to download,
build or run locally, and event search needs no account or API key.

## Connection

- Transport: Streamable HTTP
- URL: `https://mcp.venunite.com/v1/mcp/`
- Authentication: none for search

Add it to the client's MCP settings. For clients that use an `mcpServers`
object (Cline, Cursor, Claude Desktop-style configs):

```json
{
  "mcpServers": {
    "venunite-events": {
      "type": "streamableHttp",
      "url": "https://mcp.venunite.com/v1/mcp/"
    }
  }
}
```

If the client names the transport differently, use its Streamable HTTP or
"http" option with the same URL. Keep any existing server entries.

## Optional key

Search works without a key. A user who wants higher daily limits, or the
`create_ticket_handoff` tool, can create a key at
https://venunite.com/developers/keys and add the header
`Authorization: Bearer <their key>` through the client's header or secret
setting. Ask the user for the key; never invent one or put it in a URL.

## Check it works

List the server's tools; `search_events` should appear. Then try:
"Find live music in Denver this weekend under $30." Results include dates,
venues and VenuNite event links. An empty result means no matching events in
that place and date range, not a connection error.
