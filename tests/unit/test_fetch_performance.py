"""
Fetch performance: concurrency, overlap, caching and the small-metadata path.

No live network: httpx.MockTransport with async handlers that sleep, so requests that
run together overlap in time. The tests check behaviour (requests in flight, order of
events, request counts), not wall-clock speed, so they are stable on slow machines.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import time
import zipfile

import httpx
import pytest

from app.cache import Cache
from app.graph import FETCH_CONCURRENCY, build_declared_graph_async
from app.main import analyse
from app.metadata import _pick_wheel, recover_metadata
from app.models import EvidenceSource, ParsedRequirement
from app.osv import DETAIL_CONCURRENCY, query_vulnerabilities
from app.validate import validate_manifest
from tests.unit.test_api import make_handler
from app.main import SAMPLE_PATH

FILES = "https://files.pythonhosted.org/packages"


class Flight:
    """Counts requests in flight per host and records when each started and ended."""

    def __init__(self):
        self.now = {}
        self.peak = {}
        self.events = []

    async def run(self, request, delay, respond):
        host = request.url.host
        self.now[host] = self.now.get(host, 0) + 1
        self.peak[host] = max(self.peak.get(host, 0), self.now[host])
        start = time.perf_counter()
        try:
            await asyncio.sleep(delay)
            return respond()
        finally:
            self.now[host] -= 1
            self.events.append((host, request.url.path, start, time.perf_counter()))


def _req(name, version):
    return ParsedRequirement(canonical_name=name, extras=[], specifier=f"=={version}", marker=None,
                             pinned=True, raw_line=f"{name}=={version}", line_number=0)


def _release(name, version, requires=("six>=1.0",)):
    return {"info": {"name": name, "version": version, "requires_dist": list(requires)}, "urls": []}


def _wheel(name, version, lines):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{name}-{version}.dist-info/METADATA",
                    "\n".join(["Metadata-Version: 2.1", f"Name: {name}"] + [f"Requires-Dist: {x}" for x in lines]) + "\n")
    return buf.getvalue()


# --- concurrency ---------------------------------------------------------------


async def test_metadata_for_pinned_packages_is_fetched_concurrently_within_the_limit():
    flight = Flight()
    names = [f"pkg{i}" for i in range(FETCH_CONCURRENCY + 6)]

    async def handler(request):
        name = request.url.path.split("/")[2]
        return await flight.run(request, 0.05, lambda: httpx.Response(200, json=_release(name, "1.0")))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        graph = await build_declared_graph_async([_req(n, "1.0") for n in names], Cache(":memory:"), client)

    assert all(graph.graph.nodes[n]["node"].status.value == "healthy" for n in names)
    assert flight.peak["pypi.org"] > 1, "PyPI requests ran one at a time"
    assert flight.peak["pypi.org"] <= FETCH_CONCURRENCY
    assert FETCH_CONCURRENCY == 10


async def test_osv_details_are_fetched_concurrently_within_the_limit():
    flight = Flight()
    ids = [f"GHSA-test-{i:04d}" for i in range(DETAIL_CONCURRENCY + 10)]

    async def handler(request):
        if request.url.path == "/v1/querybatch":
            body = {"results": [{"vulns": [{"id": i, "modified": "2024-01-01T00:00:00Z"} for i in ids]}]}
            return await flight.run(request, 0.01, lambda: httpx.Response(200, json=body))
        osv_id = request.url.path.rsplit("/", 1)[1]
        return await flight.run(request, 0.05, lambda: httpx.Response(200, json={"id": osv_id, "aliases": []}))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await query_vulnerabilities([("requests", "2.19.0")], Cache(":memory:"), client)

    pv = result.per_package[("requests", "2.19.0")]
    assert not pv.is_unknown and pv.raw_count == len(ids)
    detail_calls = [e for e in flight.events if e[1].startswith("/v1/vulns/")]
    assert len(detail_calls) == len(ids)
    assert 1 < flight.peak["api.osv.dev"] <= DETAIL_CONCURRENCY


async def test_osv_lookup_overlaps_metadata_recovery():
    """analyse() starts OSV while PyPI is still answering, instead of after it."""
    flight = Flight()
    handler_sync = make_handler()

    async def handler(request):
        delay = 0.15 if request.url.host == "pypi.org" else 0.01
        return await flight.run(request, delay, lambda: handler_sync(request))

    validation = validate_manifest(SAMPLE_PATH.read_text(encoding="utf-8"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        analysis = await analyse(validation, Cache(":memory:"), client)

    assert len(analysis.conflicts) == 1
    osv_start = min(s for host, path, s, _ in flight.events if path == "/v1/querybatch")
    pypi_end = max(e for host, _, _, e in flight.events if host == "pypi.org")
    assert osv_start < pypi_end, "OSV waited for metadata recovery to finish"


async def test_one_querybatch_call_for_the_whole_manifest():
    calls = []
    validation = validate_manifest(SAMPLE_PATH.read_text(encoding="utf-8"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(make_handler(calls=calls))) as client:
        await analyse(validation, Cache(":memory:"), client)
    assert sum("/v1/querybatch" in c for c in calls) == 1


# --- caching ---------------------------------------------------------------------


async def test_warm_cache_makes_no_network_request_at_all():
    """PyPI JSON, wheel METADATA (flask needs it) and OSV are all served from the cache."""
    cache = Cache(":memory:")
    validation = validate_manifest(SAMPLE_PATH.read_text(encoding="utf-8"))
    first, second = [], []
    async with httpx.AsyncClient(transport=httpx.MockTransport(make_handler(calls=first))) as client:
        cold = await analyse(validation, cache, client)
    assert any(".whl" in c for c in first), "fixture should exercise the wheel METADATA path"
    async with httpx.AsyncClient(transport=httpx.MockTransport(make_handler(calls=second))) as client:
        warm = await analyse(validation, cache, client)
    assert second == []
    assert {n.id: n.status for n in warm.graph.nodes()} == {n.id: n.status for n in cold.graph.nodes()}
    flask = warm.graph.graph.nodes["flask"]["node"]
    assert flask.evidence.source == EvidenceSource.WHEEL_METADATA


async def test_wheel_path_does_not_refetch_the_release_json():
    calls = []
    release = {"info": {"name": "flask", "version": "0.12.2", "requires_dist": []},
               "urls": [{"filename": "flask-0.12.2-py2.py3-none-any.whl", "packagetype": "bdist_wheel",
                         "url": f"{FILES}/flask-0.12.2-py2.py3-none-any.whl", "size": 80000}]}

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=release)
        return httpx.Response(200, content=_wheel("flask", "0.12.2", ["Werkzeug>=0.7"]))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await recover_metadata(_req("flask", "0.12.2"), Cache(":memory:"), client)
    assert [d.target for d in result.dependencies] == ["werkzeug"]
    assert sum(p.endswith("/json") for p in calls) == 1


async def test_file_cache_kept_open_persists_across_instances(tmp_path):
    db = tmp_path / "cache.db"
    first = Cache(str(db), keep_open=True)
    first.set_osv_details("GHSA-a", {"id": "GHSA-a"})
    first.close()
    second = Cache(str(db), keep_open=True)
    assert second.get_osv_details("GHSA-a") == {"id": "GHSA-a"}
    second.close()


# --- small metadata file (PEP 658) instead of the wheel ----------------------------


def _release_with_core_metadata(metadata: bytes, sha=None):
    return {"info": {"name": "numpy", "version": "1.14.0", "requires_dist": None},
            "urls": [{"filename": "numpy-1.14.0-cp36-cp36m-manylinux1_x86_64.whl", "packagetype": "bdist_wheel",
                      "url": f"{FILES}/numpy-1.14.0-cp36-cp36m-manylinux1_x86_64.whl", "size": 12_000_000,
                      "core-metadata": {"sha256": sha or hashlib.sha256(metadata).hexdigest()}}]}


async def test_core_metadata_file_is_used_instead_of_downloading_the_wheel():
    metadata = b"Metadata-Version: 2.1\nName: numpy\nRequires-Dist: six>=1.0\n"
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release_with_core_metadata(metadata))
        if request.url.path.endswith(".whl.metadata"):
            return httpx.Response(200, content=metadata)
        raise AssertionError("the 12 MB wheel must not be downloaded")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await recover_metadata(_req("numpy", "1.14.0"), Cache(":memory:"), client)
    assert result.evidence.source == EvidenceSource.WHEEL_METADATA
    assert result.evidence.url.endswith(".whl.metadata")
    assert [d.target for d in result.dependencies] == ["six"]


async def test_core_metadata_with_wrong_hash_falls_back_to_the_wheel():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release_with_core_metadata(b"x", sha="0" * 64))
        if request.url.path.endswith(".whl.metadata"):
            return httpx.Response(200, content=b"Metadata-Version: 2.1\nRequires-Dist: evil\n")
        return httpx.Response(200, content=_wheel("numpy", "1.14.0", ["six>=1.0"]))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await recover_metadata(_req("numpy", "1.14.0"), Cache(":memory:"), client)
    assert result.evidence.url.endswith(".whl")
    assert [d.target for d in result.dependencies] == ["six"]


def test_pick_wheel_prefers_pure_then_smallest_and_only_listed_https_urls():
    urls = [
        {"packagetype": "sdist", "filename": "p-1.0.tar.gz", "url": "https://f/p-1.0.tar.gz", "size": 10},
        {"packagetype": "bdist_wheel", "filename": "p-1.0-cp36-cp36m-win32.whl", "url": "https://f/a.whl", "size": 900},
        {"packagetype": "bdist_wheel", "filename": "p-1.0-cp36-cp36m-manylinux1_x86_64.whl", "url": "https://f/b.whl", "size": 500},
        {"packagetype": "bdist_wheel", "filename": "p-1.0-py3-none-any.whl", "url": "http://f/c.whl", "size": 1},
    ]
    assert _pick_wheel(urls)["url"] == "https://f/b.whl"
    urls.append({"packagetype": "bdist_wheel", "filename": "p-1.0-py2.py3-none-any.whl", "url": "https://f/d.whl", "size": 5000})
    assert _pick_wheel(urls)["url"] == "https://f/d.whl"
    assert _pick_wheel([urls[0]]) is None