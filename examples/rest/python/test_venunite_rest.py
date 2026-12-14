"""Offline tests for venunite_rest.py. Run: python3 -m unittest -v (in this folder)."""
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from email.message import Message

import venunite_rest as vr

NOW = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)


def event(event_id, start, **extra):
    base = {
        "id": event_id,
        "title": f"Event {event_id}",
        "startDate": start,
        "endDate": None,
        "eventUrl": f"https://venunite.com/events/{event_id}",
        "cost": None,
        "isFree": True,
        "isPostponed": False,
        "venue": {"name": "Library", "city": "Denver", "state": "CO", "timezone": "America/Denver"},
    }
    base.update(extra)
    return base


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def http_error(status, code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    body = json.dumps({"error": {"code": code, "message": code}}).encode()
    return urllib.error.HTTPError("https://venunite.com/v1/events", status, code, headers, io.BytesIO(body))


class FakeOpener:
    """Returns scripted responses and records each request's query."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.queries = []
        self.headers = []

    def __call__(self, request, timeout):
        self.queries.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.full_url).query)))
        self.headers.append(dict(request.header_items()))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Response(json.dumps(item).encode())


def page(events, next_cursor=None):
    return {"data": events, "page": {"nextCursor": next_cursor, "hasMore": next_cursor is not None, "count": len(events)}}


class FetchAllTests(unittest.TestCase):
    def test_follows_cursor_keeps_filters_and_dedupes(self):
        opener = FakeOpener([
            page([event(2, "2026-12-15T02:00:00.000Z"), event(1, "2026-12-15T01:00:00.000Z")], "c1"),
            page([event(2, "2026-12-15T02:00:00.000Z"), event(3, "2026-12-16T01:00:00.000Z")]),
        ])
        sleeps = []
        params = vr.nearby_params(39.7392, -104.9903, 5, 14, NOW)
        events = vr.fetch_all(params, "vn_live_test", opener=opener, sleep=sleeps.append)
        self.assertEqual([e["id"] for e in events], [1, 2, 3])
        self.assertNotIn("cursor", opener.queries[0])
        self.assertEqual(opener.queries[1]["cursor"], "c1")
        for query in opener.queries:
            self.assertEqual(query["radius_miles"], "5")
            self.assertEqual(query["starts_after"], "2026-12-14T18:00:00Z")
        self.assertEqual(sleeps, [vr.PACE_SECONDS_GEO])
        self.assertEqual(opener.headers[0]["Authorization"], "Bearer vn_live_test")

    def test_retries_rate_limited_after_retry_after(self):
        opener = FakeOpener([http_error(429, "rate_limited", 7), page([event(1, "2026-12-15T01:00:00Z")])])
        sleeps = []
        events = vr.fetch_all({"state": "CO"}, "k", opener=opener, sleep=sleeps.append)
        self.assertEqual(len(events), 1)
        self.assertEqual(sleeps, [7.0])

    def test_row_budget_exhausted_is_not_retried(self):
        opener = FakeOpener([http_error(429, "row_budget_exhausted", 3600)])
        with self.assertRaises(vr.ApiError) as caught:
            vr.fetch_all({"state": "CO"}, "k", opener=opener, sleep=lambda s: None)
        self.assertEqual(caught.exception.code, "row_budget_exhausted")
        self.assertEqual(caught.exception.retry_after, 3600)

    def test_repeated_cursor_stops(self):
        opener = FakeOpener([page([event(1, "2026-12-15T01:00:00Z")], "same"),
                             page([event(2, "2026-12-15T02:00:00Z")], "same")])
        with self.assertRaises(RuntimeError):
            vr.fetch_all({"state": "CO"}, "k", opener=opener, sleep=lambda s: None)

    def test_missing_key_exits(self):
        with self.assertRaises(SystemExit):
            vr.fetch_all({"state": "CO"}, "", opener=FakeOpener([]), sleep=lambda s: None)


class ParamTests(unittest.TestCase):
    def test_radius_limit(self):
        with self.assertRaises(SystemExit):
            vr.nearby_params(39.7, -104.9, 26, 14, NOW)

    def test_family_params(self):
        params = vr.family_params(" Denver ", "co", 30, NOW)
        self.assertEqual(params["city"], "Denver")
        self.assertEqual(params["state"], "CO")
        self.assertEqual(params["category"], "Family")
        self.assertEqual(params["exclude_adult"], "true")
        self.assertEqual(params["starts_before"], "2027-01-13T18:00:00Z")


class IcsTests(unittest.TestCase):
    def test_escapes_folds_and_converts_to_utc(self):
        long_title = "Storytime, songs; and crafts \\ for kids " + "é" * 60
        ics = vr.to_ics([event(9, "2026-12-15T10:30:00-07:00", title=long_title, cost="$5, kids free",
                               endDate="2026-12-15T11:30:00-07:00")], "Family events", NOW)
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))
        self.assertIn("UID:venunite-9@venunite.com", ics)
        self.assertIn("DTSTART:20261215T173000Z", ics)
        self.assertIn("DTEND:20261215T183000Z", ics)
        for line in ics.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)
        unfolded = ics.replace("\r\n ", "")
        self.assertIn("SUMMARY:Storytime\\, songs\\; and crafts \\\\ for kids ", unfolded)
        self.assertIn("Cost: $5\\, kids free", unfolded)

    def test_postponed_note(self):
        ics = vr.to_ics([event(1, "2026-12-15T01:00:00Z", isPostponed=True)], "x", NOW)
        self.assertIn("Postponed", ics)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        os.environ["VENUNITE_API_KEY"] = "vn_live_test"

    def tearDown(self):
        os.environ.pop("VENUNITE_API_KEY", None)

    def test_family_calendar_writes_ics(self):
        out = os.path.join(self.directory, "family.ics")
        opener = FakeOpener([page([event(1, "2026-12-20T17:00:00Z")])])
        vr.main(["family-calendar", "Denver", "CO", "--out", out], opener=opener, sleep=lambda s: None, now=NOW)
        with open(out, encoding="utf-8", newline="") as stream:
            text = stream.read()
        self.assertIn("X-WR-CALNAME:Family events in Denver\\, CO", text)
        self.assertEqual(opener.queries[0]["category"], "Family")

    def test_failed_run_keeps_old_file(self):
        out = os.path.join(self.directory, "nearby.json")
        with open(out, "w") as stream:
            stream.write("old")
        opener = FakeOpener([page([event(1, "2026-12-15T01:00:00Z")], "c1"), http_error(402, "trial_exhausted")])
        with self.assertRaises(vr.ApiError):
            vr.main(["nearby", "39.7", "-104.9", "5", "--out", out], opener=opener, sleep=lambda s: None, now=NOW)
        with open(out) as stream:
            self.assertEqual(stream.read(), "old")
        self.assertEqual([n for n in os.listdir(self.directory) if n.startswith(".venunite-")], [])

    def test_nearby_writes_json(self):
        out = os.path.join(self.directory, "nearby.json")
        opener = FakeOpener([page([event(1, "2026-12-15T01:00:00Z")])])
        vr.main(["nearby", "39.7", "-104.9", "5", "--out", out], opener=opener, sleep=lambda s: None, now=NOW)
        with open(out) as stream:
            body = json.load(stream)
        self.assertEqual(body["data"][0]["id"], 1)
        self.assertEqual(body["query"]["exclude_sold_out"], "true")


if __name__ == "__main__":
    unittest.main()
