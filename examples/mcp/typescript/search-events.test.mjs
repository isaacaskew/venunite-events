// Offline test: a local MCP server that mimics VenuNite's search_events.
// Run: npm install && npm test
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { after, before, beforeEach, test } from "node:test";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { z } from "zod";
import { connect, main, searchEvents } from "./search-events.mjs";

const seen = { auth: [], args: [] };

const sampleEvent = (id, title) => ({
  event_id: id,
  event_url: `https://venunite.com/events/${id}?utm_source=mcp`,
  source_url: "https://example.org/event",
  ticket_link_status: "available",
  title,
  start: "2026-12-19T02:00:00Z",
  end: null,
  cost_text: null,
  is_free: true,
  category: "music",
  venue: { name: "The Parish", city: "Austin", state: "TX" },
});

function mockServer() {
  const server = new McpServer({ name: "venunite-mock", version: "0.0.0" });
  server.registerTool(
    "search_events",
    {
      description: "mock",
      inputSchema: {
        query_text: z.string().optional(),
        place_name: z.string().optional(),
        date_start: z.string().optional(),
        categories: z.array(z.string()).optional(),
        vibe_tags: z.array(z.string()).optional(),
        max_cost: z.number().optional(),
        limit: z.number().int().optional(),
      },
    },
    async (args) => {
      seen.args.push(args);
      const payload =
        args.place_name === "Nowhere"
          ? { results: [], applied_filters: {}, validation_errors: ["place_name not found"], error: null }
          : {
              results: [sampleEvent(1, "Jazz night"), sampleEvent(2, "Songwriter round")].slice(0, args.limit ?? 20),
              applied_filters: {},
              validation_errors: [],
              error: null,
            };
      return { content: [{ type: "text", text: JSON.stringify(payload) }], structuredContent: payload };
    },
  );
  return server;
}

let http;
let url;

before(async () => {
  http = createServer(async (req, res) => {
    seen.auth.push(req.headers.authorization ?? "");
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString()) : undefined;
    // Stateless: a fresh server and transport per request.
    const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
    const server = mockServer();
    res.on("close", () => {
      transport.close();
      server.close();
    });
    await server.connect(transport);
    await transport.handleRequest(req, res, body);
  });
  await new Promise((resolve) => http.listen(0, "127.0.0.1", resolve));
  url = `http://127.0.0.1:${http.address().port}/v1/mcp/`;
});

after(() => new Promise((resolve) => http.close(resolve)));

beforeEach(() => {
  seen.auth.length = 0;
  seen.args.length = 0;
});

test("keyless search prints events", async () => {
  const lines = [];
  await main(["live", "music", "--place", "Austin, TX", "--dates", "this weekend", "--max-cost", "0", "--limit", "2", "--url", url], (line) => lines.push(line));
  assert.match(lines.join("\n"), /Jazz night/);
  assert.match(lines.join("\n"), /The Parish, Austin, TX \| Free/);
  assert.deepEqual(seen.args.at(-1), { query_text: "live music", place_name: "Austin, TX", date_start: "this weekend", max_cost: 0, limit: 2 });
  assert.ok(seen.auth.every((value) => value === ""));
});

test("API key is sent as a Bearer token", async () => {
  const client = await connect({ url, apiKey: "vn_live_test" });
  try {
    const results = await searchEvents(client, { place_name: "Austin, TX", vibe_tags: ["family-friendly"] });
    assert.equal(results.length, 2);
  } finally {
    await client.close();
  }
  assert.ok(seen.auth.includes("Bearer vn_live_test"));
  assert.deepEqual(seen.args.at(-1).vibe_tags, ["family-friendly"]);
});

test("validation errors are raised", async () => {
  await assert.rejects(main(["--place", "Nowhere", "--url", url], () => {}), /place_name not found/);
});

test("requires a query or place", async () => {
  await assert.rejects(main(["--url", url], () => {}), /Give a query/);
});
