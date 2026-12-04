"""
Readable UTC times in the evidence drawer (task 19.1, R2.12; tech.md: label shown times
as UTC). drawer.js runs under Node on the harness of test_assumed_ui_js.py.

Every fetched_at and OSV modified_at with a zone reads "2026-12-03 07:15 UTC" (UTC,
minutes) inside a <time> element whose datetime is a valid UTC value and whose title
keeps the exact string the server sent. A value without a zone is shown as sent and
never called UTC. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_assumed_ui_js import JS_DIR, NODE, RUNNER, _node
from tests.unit.test_banner_state import _elements

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

MICRO = "2026-12-03T07:15:02.032422Z"          # PyPI evidence as the API sends it
OFFSET = "2024-10-21T21:42:55.896669+00:00"     # an OSV record's modified time
PLUS_TWO = "2026-12-03T09:15:59+02:00"          # 07:15 UTC: shown in UTC, not local
NAIVE = "2026-12-03T07:15:00"                    # no zone: never guessed to be UTC


def _with_time(node, fetched_at):
    node["evidence"]["fetched_at"] = fetched_at
    return node


PAYLOAD = {
    "nodes": [
        _with_time(_node("certifi", "vulnerable", "2018.4.16"), MICRO),
        _with_time(_node("click", "healthy", "6.7"), PLUS_TWO),
        _with_time(_node("chardet", "healthy", "3.0.4"), NAIVE),
    ],
    "edges": [], "conflicts": [],
    "vulnerabilities": {
        "certifi": {"is_unknown": False, "raw_count": 1, "dedup_count": 1, "findings": [{
            "ids": ["GHSA-xqr8-7jwr-rhp7"], "severity_label": "HIGH", "severity_source": "cvss",
            "advisories": [{"id": "GHSA-xqr8-7jwr-rhp7", "modified_at": OFFSET,
                            "evidence": {"source": "osv", "url": "https://api.osv.dev/v1/vulns/GHSA-xqr8-7jwr-rhp7",
                                         "fetched_at": MICRO}}]}]},
        "click": {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []},
        "chardet": {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []},
    },
}


@pytest.fixture(scope="module")
def drawers():
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(JS_DIR)],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "table": VISUAL_LANGUAGE,
                          "open": ["certifi", "click", "chardet"]}),
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["drawers"]


def test_fetched_at_reads_as_utc_minutes_and_keeps_the_exact_value(drawers):
    certifi = drawers["certifi"]
    assert "Fetched at2026-12-03 07:15 UTC" in certifi["body"]
    assert ["2026-12-03 07:15 UTC", "2026-12-03T07:15:02.032Z", MICRO] in certifi["times"]
    assert MICRO not in certifi["body"]


def test_osv_record_times_are_readable_too(drawers):
    body = drawers["certifi"]["body"]
    assert ", modified 2024-10-21 21:42 UTC. Fetched from the OSV API at 2026-12-03 07:15 UTC." in body
    assert ["2024-10-21 21:42 UTC", "2024-10-21T21:42:55.896Z", OFFSET] in drawers["certifi"]["times"]


def test_an_offset_is_converted_to_utc(drawers):
    assert drawers["click"]["times"] == [["2026-12-03 07:15 UTC", "2026-12-03T07:15:59.000Z", PLUS_TWO]]


def test_a_time_without_a_zone_is_shown_as_sent_and_never_called_utc(drawers):
    chardet = drawers["chardet"]
    assert chardet["times"] == []
    assert "Fetched at" + NAIVE in chardet["body"]
    assert "UTC" not in chardet["body"]
