# VenuNite code examples

Small, copy-and-run programs for the two ways to get VenuNite events into your
own code. Each one has offline tests, so you can change it with confidence.

| Example | What you get | Needs |
| --- | --- | --- |
| [MCP from Python](mcp/python/search_events.py) | Search events from a script or agent with the official MCP SDK | Python 3.11+, no key |
| [MCP from Node](mcp/typescript/search-events.mjs) | The same with the official MCP TypeScript SDK | Node 18+, no key |
| [REST from Python](rest/python/venunite_rest.py) | Every event near a point as JSON, or a family-events calendar (.ics) for a city | Python 3.9+, standard library only, a REST key |
| [Postman collection](postman/venunite-events-api.postman_collection.json) | Nearby, city calendar, family and local-music requests, ready to send | Postman, a REST key |

The VenuNite site has two more REST examples: a [nearby events feed and an HTML
city calendar in Node](https://venunite.com/developers/guides/nearby-events-api).

## Which one should I use?

- **MCP** (`https://mcp.venunite.com/v1/mcp/`) is for AI agents and chat
  clients. One `search_events` tool understands places ("Austin, TX"), dates
  ("this weekend") and interests. Search needs no signup or key; an optional
  free account key raises the daily limit. See [MCP limits](https://venunite.com/developers/mcp).
- **REST** (`GET https://venunite.com/v1/events`) is for apps, feeds and data
  pipelines: exact filters, cursor paging and up to 100 events a page. It needs
  a key with a paid plan or the 7-day REST trial. See the
  [API reference](https://venunite.com/developers/data-api/reference).

## Quick start

MCP from Python:

```sh
cd examples/mcp/python
python3 -m pip install -r requirements.txt
python3 search_events.py "live music" --place "Austin, TX" --dates "this weekend"
python3 search_events.py --place "Oakland, CA" --vibe family-friendly --max-cost 0
```

MCP from Node:

```sh
cd examples/mcp/typescript
npm install
node search-events.mjs "comedy" --place "Chicago, IL" --dates tonight
```

REST from Python (create a key at https://venunite.com/developers/keys):

```sh
cd examples/rest/python
export VENUNITE_API_KEY=vn_live_...   # never commit a real key
python3 venunite_rest.py nearby 39.7392 -104.9903 5        # writes nearby-events.json
python3 venunite_rest.py family-calendar Denver CO          # writes family-events.ics
```

`family-calendar` asks for `category=Family&exclude_adult=true` over the next
30 days and writes a standard iCalendar file you can import, or regenerate on a
schedule and host as a subscribable calendar. `nearby` pages through every
result with the cursor and paces itself to the per-minute budget (a radius
search costs 5 of 60 units a minute).

## Using MCP from an agent

`connect()` and `search_events()` in either MCP example are the whole
integration. List the server's tools, hand them to your model, and forward its
tool calls:

```python
async with connect() as client:
    tools = (await client.list_tools()).tools   # give these to your model
    events = await search_events(client, place_name="Denver, CO", date_start="this weekend",
                                 vibe_tags=["family-friendly"], max_cost=0)
```

Show `event_url` when you cite an event. Results are event facts with source
links; tell users to confirm details with the venue or organizer.

## Running the tests

The tests run offline against a local stand-in server, so they need no key and
no network.

```sh
cd examples/rest/python && python3 -m unittest -v
cd examples/mcp/python && python3 -m pip install -r requirements.txt uvicorn && python3 -m unittest -v
cd examples/mcp/typescript && npm install && npm test
```

Use of the API and event data is subject to the
[VenuNite service terms](https://venunite.com/terms).
