#!/usr/bin/env node
// Call the VenuNite MCP server from Node (18+) with the official MCP TypeScript SDK.
//
//   npm install
//   node search-events.mjs "live music" --place "Austin, TX" --dates "this weekend"
//   node search-events.mjs --place "Oakland, CA" --vibe family-friendly --max-cost 0
//
// Searching needs no key. If you set VENUNITE_API_KEY (a free account key or a
// paid one), it is sent as a Bearer token and your calls use that account's limits. VENUNITE_MCP_URL overrides the server
// address (used by the tests). In an agent, connect() plus searchEvents() is
// the whole integration: give your model the list from client.listTools() and
// forward its tool calls to client.callTool().

import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

export const DEFAULT_URL = "https://mcp.venunite.com/v1/mcp/";
const USER_AGENT = "venunite-examples/1.0 (+https://github.com/isaacaskew/venunite-events)";

export async function connect({ url, apiKey } = {}) {
  const target = new URL(url ?? process.env.VENUNITE_MCP_URL ?? DEFAULT_URL);
  const key = apiKey ?? process.env.VENUNITE_API_KEY;
  const headers = { "User-Agent": USER_AGENT };
  if (key) headers.Authorization = `Bearer ${key.trim()}`;
  const client = new Client({ name: "venunite-example", version: "1.0.0" });
  await client.connect(new StreamableHTTPClientTransport(target, { requestInit: { headers } }));
  return client;
}

export function toolPayload(result) {
  let payload = result?.structuredContent;
  if (!payload) {
    for (const block of result?.content ?? []) {
      if (block.type !== "text") continue;
      try {
        payload = JSON.parse(block.text);
        break;
      } catch {
        // not JSON; keep looking
      }
    }
  }
  if (!payload || typeof payload !== "object") throw new Error("search_events returned no structured result.");
  const problem = payload.error || (payload.validation_errors?.length ? payload.validation_errors : null);
  if (result.isError || problem) throw new Error(`search_events failed: ${JSON.stringify(problem ?? payload)}`);
  return payload;
}

export async function searchEvents(client, args) {
  const clean = Object.fromEntries(Object.entries(args).filter(([, value]) => value !== undefined && value !== null));
  const result = await client.callTool({ name: "search_events", arguments: clean });
  return toolPayload(result).results ?? [];
}

export function formatEvent(event) {
  const venue = event.venue ?? {};
  const where = [venue.name, venue.city, venue.state].filter(Boolean).join(", ");
  const cost = event.is_free ? "Free" : event.cost_text || "Price not listed";
  const link = event.event_url || event.source_url || "";
  return `${event.start ?? "Date TBA"}  ${event.title}\n    ${where} | ${cost}\n    ${link}`.trimEnd();
}

export async function main(argv = process.argv.slice(2), out = console.log) {
  const { values, positionals } = parseArgs({
    args: argv,
    allowPositionals: true,
    options: {
      place: { type: "string" },
      dates: { type: "string" },
      category: { type: "string", multiple: true },
      vibe: { type: "string", multiple: true },
      "max-cost": { type: "string" },
      limit: { type: "string", default: "10" },
      json: { type: "boolean", default: false },
      url: { type: "string" },
    },
  });
  const query = positionals.join(" ") || undefined;
  if (!query && !values.place) throw new Error('Give a query, a --place, or both, e.g. "jazz" --place "Denver, CO".');
  const client = await connect({ url: values.url });
  try {
    const events = await searchEvents(client, {
      query_text: query,
      place_name: values.place,
      date_start: values.dates,
      categories: values.category,
      vibe_tags: values.vibe,
      max_cost: values["max-cost"] === undefined ? undefined : Number(values["max-cost"]),
      limit: Number(values.limit),
    });
    if (values.json) out(JSON.stringify(events, null, 2));
    else if (events.length === 0) out("No events matched. Try a wider date range or a nearby city.");
    else out(events.map(formatEvent).join("\n"));
    return events;
  } finally {
    await client.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error.message);
    process.exit(1);
  });
}
