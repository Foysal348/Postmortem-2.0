"""Regression tests for the judges' quick fixes (docs/reviews/summary.md, item 2)."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from app.cache import Cache
from app.graph import build_declared_graph
from app.main import MAX_OPERATIONS_BODY_BYTES, THEATRE_BUSY, RateLimiter, create_app
from app.metadata import recover_metadata
from app.models import Evidence, EvidenceSource, MetadataResult, Operation, ParsedRequirement, ResolutionResult
from app.osv import query_vulnerabilities
from app.surgery.operations import build_edited_manifest
from app.validate import validate_manifest
from tests.unit.test_api import make_handler

STATIC = Path(__file__).resolve().parents[2] / "app" / "static"


# --- P7 CRLF -------------------------------------------------------------------


def test_crlf_survives_a_step_that_empties_the_manifest():
    """The counterexample Hypothesis found for Property 7."""
    edited = build_edited_manifest("Flask\r\n", [
        Operation(kind="remove_pin", package="Flask"),
        Operation(kind="set_pin", package="flask", new_spec="==1.0"),
    ])
    assert edited.text == "flask==1.0\r\n"


def test_removing_the_last_line_keeps_the_line_before_it_intact():
    """Second counterexample Hypothesis found for Property 7 (seed 2026)."""
    edited = build_edited_manifest("\nrequests", [Operation(kind="remove_pin", package="requests")])
    assert edited.text == "\n"
    edited = build_edited_manifest("a==1\r\nb==2", [Operation(kind="remove_pin", package="b")])
    assert edited.text == "a==1\r\n"


# --- line numbers ----------------------------------------------------------------


def test_line_numbers_are_one_based_and_not_repeated_in_the_message():
    result = validate_manifest("click==6.7\n-r other.txt\nclick==7.0\n")
    by_reason = {e.reason: e for e in result.errors}
    assert by_reason["pip_option"].line_number == 2
    assert by_reason["duplicate"].line_number == 3
    assert by_reason["duplicate"].message == "duplicate of line 1: click"
    assert all(not e.message.startswith("Line ") for e in result.errors)
    assert result.requirements[0].line_number == 1


# --- root markers ---------------------------------------------------------------


def _req(name, spec, marker=None):
    return ParsedRequirement(canonical_name=name, specifier=spec, marker=marker, pinned=spec.startswith("=="),
                             raw_line=f"{name}{spec}", line_number=1)


def test_a_manifest_line_whose_marker_does_not_apply_is_not_in_the_graph():
    asked = []

    def lookup(req):
        asked.append(req.canonical_name)
        return MetadataResult(package_name=req.canonical_name, version="1", dependencies=[],
                              evidence=Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/x", fetched_at=datetime.now(timezone.utc)))

    roots = [_req("click", "==6.7"), _req("pywin32", "==306", 'sys_platform == "win32"'),
             _req("uvloop", "==0.19.0", 'sys_platform == "linux"')]
    graph = build_declared_graph(roots, lookup)
    assert set(graph.graph.nodes) == {"click", "uvloop"}
    assert asked == ["click", "uvloop"]
    assert [n["id"] for n in graph.not_applicable] == ["pywin32"]
    assert "does not apply" in graph.not_applicable[0]["reason"]


async def test_api_reports_not_applicable_lines_and_never_fetches_them():
    calls = []
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler(calls=calls)))
    app = create_app(cache=Cache(":memory:"), http_client=outbound)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post("/api/patients", json={"text": "click==6.7\npywin32==306; sys_platform == 'win32'\n"})
        graph = (await client.get(f"/api/patients/{created.json()['patient_id']}")).json()
    await outbound.aclose()
    assert [n["id"] for n in graph["nodes"]] == ["click"]
    assert graph["not_applicable"][0]["id"] == "pywin32"
    assert graph["not_applicable"][0]["line_number"] == 2
    assert not any("pywin32" in c for c in calls)


# --- real fetched_at -----------------------------------------------------------


async def test_cached_metadata_keeps_the_time_it_was_really_fetched():
    cache = Cache(":memory:")
    async with httpx.AsyncClient(transport=httpx.MockTransport(make_handler())) as client:
        first = await recover_metadata(_req("requests", "==2.19.0"), cache, client)
        await asyncio.sleep(0.02)
        second = await recover_metadata(_req("requests", "==2.19.0"), cache, client)
        flask1 = await recover_metadata(_req("flask", "==0.12.2"), cache, client)
        await asyncio.sleep(0.02)
        flask2 = await recover_metadata(_req("flask", "==0.12.2"), cache, client)
    assert second.evidence.fetched_at == first.evidence.fetched_at
    assert {e.evidence.fetched_at for e in second.dependencies} == {first.evidence.fetched_at}
    assert flask2.evidence.source == EvidenceSource.WHEEL_METADATA
    assert flask2.evidence.fetched_at == flask1.evidence.fetched_at


async def test_cached_osv_records_keep_the_time_they_were_really_fetched():
    cache = Cache(":memory:")
    async with httpx.AsyncClient(transport=httpx.MockTransport(make_handler())) as client:
        first = await query_vulnerabilities([("requests", "2.19.0")], cache, client)
        await asyncio.sleep(0.02)
        second = await query_vulnerabilities([("requests", "2.19.0")], cache, client)
    a, b = first.per_package[("requests", "2.19.0")], second.per_package[("requests", "2.19.0")]
    assert b.evidence.fetched_at == a.evidence.fetched_at
    assert [x.evidence.fetched_at for x in b.advisories] == [x.evidence.fetched_at for x in a.advisories]


# --- /operations limits -------------------------------------------------------------


class SlowResolver:
    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, requirements):
        self.entered.set()
        await self.release.wait()
        return ResolutionResult(ok=True, resolved={"click": "6.7"}, environment={}, label="Constraints satisfied - runtime not tested")


async def _app(**kwargs):
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, **kwargs)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    return client, outbound, pid


async def test_operations_are_rate_limited_per_address_with_a_friendly_429():
    async def instant(requirements):
        return ResolutionResult(ok=True, resolved={"click": "6.7"}, environment={}, label="x")

    client, outbound, pid = await _app(resolver=instant, operations_per_minute=2)
    codes = [(await client.post(f"/api/patients/{pid}/operations", json={"operations": []})) for _ in range(3)]
    await client.aclose(); await outbound.aclose()
    assert [r.status_code for r in codes] == [200, 200, 429]
    assert int(codes[2].headers["retry-after"]) >= 1
    assert codes[2].json()["detail"].startswith("Easy, doctor")


async def test_one_resolver_at_a_time_second_request_gets_429():
    resolver = SlowResolver()
    client, outbound, pid = await _app(resolver=resolver)
    first = asyncio.create_task(client.post(f"/api/patients/{pid}/operations", json={"operations": []}))
    await asyncio.wait_for(resolver.entered.wait(), 5)
    second = await client.post(f"/api/patients/{pid}/operations", json={"operations": []})
    resolver.release.set()
    done = await first
    await client.aclose(); await outbound.aclose()
    assert second.status_code == 429 and second.json()["detail"] == THEATRE_BUSY
    assert second.headers["retry-after"] == "5"
    assert done.status_code == 200


async def test_operations_body_is_capped():
    async def never(requirements):
        raise AssertionError("must not run")

    client, outbound, pid = await _app(resolver=never)
    big = b'{"operations": [], "pad": "' + b"x" * MAX_OPERATIONS_BODY_BYTES + b'"}'
    res = await client.post(f"/api/patients/{pid}/operations", content=big, headers={"content-type": "application/json"})
    await client.aclose(); await outbound.aclose()
    assert res.status_code == 413


def test_rate_limiter_window_slides():
    now = [0.0]
    limiter = RateLimiter(2, window=60, clock=lambda: now[0])
    assert limiter.retry_after("a") is None and limiter.retry_after("a") is None
    assert limiter.retry_after("a") == pytest.approx(60)
    assert limiter.retry_after("b") is None
    now[0] = 61
    assert limiter.retry_after("a") is None


# --- front-end fixes (source checks; behaviour is in test_drawer_race.py) ---------------


def test_skip_link_to_the_organ_list_is_hidden_before_a_patient():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert 'body.no-patient .skip-link[href="#organ-list-title"] { display: none; }' in css
    assert "[hidden] { display: none !important; }" in css


def test_errors_are_announced_once():
    source = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for fn in ("function showLandingMessage(", "function failLoading("):
        body = source[source.index(fn):]
        body = body[:body.index("\n  }\n")]
        assert "announce(" not in body, fn


def test_motion_never_touches_dimmed_or_removed_elements():
    source = (STATIC / "js" / "graph.js").read_text(encoding="utf-8")
    frame = source[source.index("function frame("):source.index("function stopMotion(")]
    assert frame.count("if (stilled(") == 3
    assert "var DIMMED_CLASS = VL.surgery.bystander.classes[0];" in source
    assert 'cy.nodes().filter(stilled).removeStyle(' in source


def test_torn_artery_tap_opens_the_requirer_with_the_conflict_section():
    source = (STATIC / "js" / "graph.js").read_text(encoding="utf-8")
    assert re.search(r'cy\.on\("tap", "edge".*?openOrgan\(evt\.target\.data\("source"\), "conflict"\)', source, re.S)