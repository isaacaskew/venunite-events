#!/usr/bin/env python3
"""VenuNite Data API examples. Python 3.9+, standard library only.

Set VENUNITE_API_KEY to a key with REST access (a paid plan or the one-time
REST trial; create one at https://venunite.com/developers/keys). Never put the
key in a browser, a URL or a public repository.

    python3 venunite_rest.py nearby 39.7392 -104.9903 5
    python3 venunite_rest.py family-calendar Denver CO

`nearby` writes nearby-events.json: every event within the radius in the next
14 days. `family-calendar` writes family-events.ics: family events in one city
for the next 30 days with adult events left out, ready to import or host as a
subscribable calendar.

Reference: https://venunite.com/developers/data-api/reference
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

API_URL = "https://venunite.com/v1/events"
USER_AGENT = "venunite-examples/1.0 (+https://github.com/isaacaskew/venunite-events)"
MAX_RADIUS_MILES = 25
# The baseline budget is 60 quota units a minute. A plain query costs 1 unit and
# a geo query (lat/lng/radius) costs 5, so pace pages to stay inside it. Other
# requests on the same account share the budget.
PACE_SECONDS_GEO = 5.0
PACE_SECONDS_PLAIN = 1.0
MAX_RATE_LIMIT_RETRIES = 3


class ApiError(RuntimeError):
    """An HTTP error from the API, with its documented error code if present."""

    def __init__(self, status: int, code: Optional[str], retry_after: Optional[int], message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.retry_after = retry_after


Opener = Callable[[urllib.request.Request, float], Any]


def _default_opener(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)


def _error_from_http(error: urllib.error.HTTPError) -> ApiError:
    code = None
    detail = ""
    try:
        body = json.loads(error.read().decode("utf-8"))
        code = (body.get("error") or {}).get("code")
        detail = (body.get("error") or {}).get("message") or ""
    except (ValueError, AttributeError):
        pass
    retry_header = error.headers.get("Retry-After") if error.headers else None
    retry_after = int(retry_header) if retry_header and retry_header.isdigit() else None
    message = f"API HTTP {error.code}" + (f" {code}" if code else "") + (f": {detail}" if detail else "")
    return ApiError(error.code, code, retry_after, message)


def fetch_page(params: Dict[str, str], key: str, opener: Opener = _default_opener) -> Dict[str, Any]:
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    try:
        with opener(request, 30.0) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise _error_from_http(error) from None


def fetch_all(
    params: Dict[str, str],
    key: str,
    *,
    opener: Opener = _default_opener,
    sleep: Callable[[float], None] = time.sleep,
    max_pages: int = 100,
) -> List[Dict[str, Any]]:
    """Follow page.nextCursor until page.hasMore is false.

    Keeps the filters fixed while paging, retries `rate_limited` after its
    Retry-After, and stops on every other error (for example
    `row_budget_exhausted`, which is a rolling 24-hour budget, not a
    one-minute window). Events are deduplicated by id and sorted by start.
    """
    if not key or not key.strip():
        raise SystemExit("Set VENUNITE_API_KEY to a key with REST access: https://venunite.com/developers/keys")
    base = {k: v for k, v in params.items() if k != "cursor"}
    pace = PACE_SECONDS_GEO if "radius_miles" in base else PACE_SECONDS_PLAIN
    events: Dict[int, Dict[str, Any]] = {}
    seen_cursors = set()
    cursor: Optional[str] = None
    for page_number in range(max_pages):
        query = dict(base)
        if cursor:
            query["cursor"] = cursor
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                body = fetch_page(query, key, opener)
                break
            except ApiError as error:
                if error.code == "rate_limited" and attempt < MAX_RATE_LIMIT_RETRIES:
                    sleep(float(error.retry_after or 60))
                    continue
                raise
        data, page = body.get("data"), body.get("page")
        if not isinstance(data, list) or not isinstance(page, dict) or not isinstance(page.get("hasMore"), bool):
            raise RuntimeError("Unexpected API response shape.")
        for event in data:
            events[int(event["id"])] = event
        if not page["hasMore"]:
            return sorted(events.values(), key=lambda e: (e["startDate"], e["id"]))
        next_cursor = page.get("nextCursor")
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            raise RuntimeError("Pagination did not advance; no output written.")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
        sleep(pace)
    raise RuntimeError("Page safety limit reached; narrow the area or window.")


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def nearby_params(lat: float, lng: float, radius: float, days: int, now: datetime) -> Dict[str, str]:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise SystemExit("Latitude must be -90..90 and longitude -180..180.")
    if not (0 < radius <= MAX_RADIUS_MILES):
        raise SystemExit(f"Radius must be greater than 0 and at most {MAX_RADIUS_MILES} miles.")
    return {
        "lat": str(lat),
        "lng": str(lng),
        "radius_miles": str(radius),
        "starts_after": _iso(now),
        "starts_before": _iso(now + timedelta(days=days)),
        "exclude_sold_out": "true",
        "limit": "25",  # also valid on the REST trial
    }


def family_params(city: str, state: str, days: int, now: datetime) -> Dict[str, str]:
    if not city.strip() or len(state) != 2 or not state.isalpha():
        raise SystemExit('Use family-calendar "CITY" STATE, for example family-calendar Denver CO.')
    return {
        "city": city.strip(),          # exact venue city, case-sensitive
        "state": state.upper(),
        "category": "Family",
        "exclude_adult": "true",       # leaves out 18+/21+ and adult-intent listings
        "starts_after": _iso(now),
        "starts_before": _iso(now + timedelta(days=days)),
        "limit": "25",
    }


# ── iCalendar output (RFC 5545) ────────────────────────────────────────────

def _ics_escape(value: Any) -> str:
    text = "" if value is None else str(value)
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line: str) -> str:
    """Fold content lines at 75 octets without splitting a UTF-8 character."""
    out, current = [], b""
    for char in line:
        encoded = char.encode("utf-8")
        limit = 75 if not out else 74  # continuation lines start with a space
        if len(current) + len(encoded) > limit:
            out.append(current.decode("utf-8"))
            current = b""
        current += encoded
    out.append(current.decode("utf-8"))
    return "\r\n ".join(out)


def _ics_time(value: str) -> str:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def to_ics(events: Iterable[Dict[str, Any]], calendar_name: str, generated_at: datetime) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//VenuNite//Data API example//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
    ]
    stamp = generated_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for event in events:
        venue = event.get("venue") or {}
        link = event.get("eventUrl") or event.get("website")
        notes = []
        if event.get("isPostponed"):
            notes.append("Postponed: check the source before going.")
        if event.get("cost"):
            notes.append(f"Cost: {event['cost']}")
        elif event.get("isFree"):
            notes.append("Free")
        if link:
            notes.append(link)
        notes.append("Event data from VenuNite. Confirm details with the source.")
        lines += [
            "BEGIN:VEVENT",
            f"UID:venunite-{int(event['id'])}@venunite.com",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_ics_time(event['startDate'])}",
        ]
        if event.get("endDate"):
            lines.append(f"DTEND:{_ics_time(event['endDate'])}")
        lines.append(f"SUMMARY:{_ics_escape(event.get('title'))}")
        location = ", ".join(str(part) for part in (venue.get("name"), venue.get("city"), venue.get("state")) if part)
        if location:
            lines.append(f"LOCATION:{_ics_escape(location)}")
        if link:
            lines.append(f"URL:{_ics_escape(link)}")
        lines.append(f"DESCRIPTION:{_ics_escape(chr(10).join(notes))}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def _write_atomically(path: str, text: str) -> None:
    """Write only after every page succeeded, so a failed run keeps the old file."""
    directory = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=directory, prefix=".venunite-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main(argv: Optional[List[str]] = None, *, opener: Opener = _default_opener,
         sleep: Callable[[float], None] = time.sleep, now: Optional[datetime] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    nearby = commands.add_parser("nearby", help="events within a radius of a point")
    nearby.add_argument("lat", type=float)
    nearby.add_argument("lng", type=float)
    nearby.add_argument("radius_miles", type=float)
    nearby.add_argument("--days", type=int, default=14)
    nearby.add_argument("--out", default="nearby-events.json")
    family = commands.add_parser("family-calendar", help="family events in one city as an .ics file")
    family.add_argument("city")
    family.add_argument("state")
    family.add_argument("--days", type=int, default=30)
    family.add_argument("--out", default="family-events.ics")
    args = parser.parse_args(argv)

    key = os.environ.get("VENUNITE_API_KEY", "")
    started = now or datetime.now(timezone.utc)
    if args.command == "nearby":
        params = nearby_params(args.lat, args.lng, args.radius_miles, args.days, started)
        events = fetch_all(params, key, opener=opener, sleep=sleep)
        body = json.dumps({"generatedAt": _iso(started), "query": params, "data": events}, indent=2)
    else:
        params = family_params(args.city, args.state, args.days, started)
        events = fetch_all(params, key, opener=opener, sleep=sleep)
        body = to_ics(events, f"Family events in {args.city.strip()}, {args.state.upper()}", started)
    _write_atomically(args.out, body)
    print(f"Wrote {len(events)} events to {args.out}.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as error:
        hint = {
            401: "Check that VENUNITE_API_KEY is a current key.",
            402: "This key has no active plan or REST trial: https://venunite.com/developers/keys",
            429: "Wait for Retry-After, then rerun.",
        }.get(error.status, "")
        print(f"{error} {hint}".strip(), file=sys.stderr)
        sys.exit(1)
