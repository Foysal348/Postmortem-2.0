"""
Server robustness and limits (task 19.2).

- R11.8 malformed or deeply nested bodies answer 4xx; every 500 carries the security
  headers and no traceback.
- R11.7 per-address limits on /suggest and /versions; at most WHEEL_DOWNLOAD_CONCURRENCY
  full wheel downloads at once; pip child resource limits where the OS has them.
- R2.14 one retry after a timeout, connection error or HTTP 5xx (PyPI JSON, wheels and
  .metadata files, the Simple API, OSV batch and detail); never after a 4xx or a cap
  refusal, and a failure is never cached.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import zipfile

import httpx
import pytest

import app.metadata as metadata
from app.cache import Cache
from app.main import CONTENT_SECURITY_POLICY, INTERNAL_ERROR, create_app
from app.metadata import recover_metadata, retry_once
from app.models import EvidenceSource, ParsedRequirement
from app.osv import query_vulnerabilities
from app.surgery import worker
from app.surgery.versions import VersionsUnavailable, fetch_versions
from tests.unit.test_theatre_api import handler_with_simple, simple_body

FILES = "https://files.pythonhosted.org/packages"
WHEEL_URL = f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"


async def _app(**kwargs):
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(handler_with_simple()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, **kwargs)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return app, client, outbound


def _assert_headers(response):
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"


# --- R11.8 malformed bodies ---------------------------------------------------------------


async def test_deeply_nested_bodies_answer_4xx_with_headers():
    app, client, outbound = await _app()
    upload = await client.post("/api/patients", content=b"[" * 100_000,
                               headers={"Content-Type": "application/json"})
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    operate = await client.post(f"/api/patients/{pid}/operations", content=b"[" * 8000,
                                headers={"Content-Type": "application/json"})
    balanced = await client.post(f"/api/patients/{pid}/operations",
                                 content=b"[" * 3000 + b"]" * 3000, headers={"Content-Type": "application/json"})
    force = await client.post(f"/api/patients/{pid}/force-remove", content=b"[" * 8000,
                              headers={"Content-Type": "application/json"})
    await client.aclose(); await outbound.aclose()

    assert upload.status_code == 400
    assert upload.json()["errors"] == [{"line_number": None, "message": "Body is not valid JSON",
                                        "reason": "bad_request"}]
    assert operate.status_code == 422 and operate.json()["detail"] == "The body must be JSON"
    assert balanced.status_code == 422 and balanced.json()["detail"] == "The body must be JSON"
    assert 400 <= force.status_code < 500
    for r in (upload, operate, balanced, force):
        _assert_headers(r)


async def test_malformed_multipart_answers_400_in_the_upload_shape():
    app, client, outbound = await _app()
    broken = await client.post("/api/patients", content=b"--xyz\r\nContent-Disposition: form-data\r\n\r\nx",
                               headers={"Content-Type": "multipart/form-data; boundary=xyz"})
    no_boundary = await client.post("/api/patients", content=b"anything",
                                    headers={"Content-Type": "multipart/form-data"})
    await client.aclose(); await outbound.aclose()
    for r in (broken, no_boundary):
        assert r.status_code == 400, r.text
        body = r.json()
        assert body["patient_id"] is None and body["errors"][0]["reason"] == "bad_request"
        _assert_headers(r)


# --- R11.8 security headers on a 500 -------------------------------------------------------


async def test_an_unhandled_error_gives_a_json_500_with_headers_and_no_traceback():
    app, client, outbound = await _app()

    async def boom():
        raise RuntimeError("secret detail /etc/passwd")

    app.add_api_route("/boom", boom)
    response = await client.get("/boom")
    await client.aclose(); await outbound.aclose()
    assert response.status_code == 500
    assert response.json() == {"detail": INTERNAL_ERROR}
    assert "secret" not in response.text and "Traceback" not in response.text
    _assert_headers(response)


# --- R11.7 per-address limits on /versions and /suggest --------------------------------------


async def test_versions_and_suggest_are_limited_per_address():
    app, client, outbound = await _app(versions_per_minute=2, suggest_per_minute=1)
    pid = (await client.post("/api/patients/sample")).json()["patient_id"]
    a, b = {"X-Forwarded-For": "203.0.113.9"}, {"X-Forwarded-For": "203.0.113.10"}
    versions = [await client.get(f"/api/patients/{pid}/versions/urllib3", headers=a) for _ in range(3)]
    versions_other = await client.get(f"/api/patients/{pid}/versions/urllib3", headers=b)
    suggest = [await client.post(f"/api/patients/{pid}/suggest", headers=a) for _ in range(2)]
    suggest_other = await client.post(f"/api/patients/{pid}/suggest", headers=b)
    await client.aclose(); await outbound.aclose()

    assert [r.status_code for r in versions] == [200, 200, 429]
    assert int(versions[2].headers["retry-after"]) >= 1
    assert versions[2].json()["detail"].startswith("Easy, doctor: 2 version lists from your address")
    assert versions_other.status_code == 200
    assert [r.status_code for r in suggest] == [200, 429]
    assert suggest[1].json()["detail"].startswith("Easy, doctor: 1 cure suggestions from your address")
    assert int(suggest[1].headers["retry-after"]) >= 1
    assert suggest_other.status_code == 200
    _assert_headers(versions[2])


# --- helpers for metadata / OSV / versions ------------------------------------------------------


def _req(name="flask", version="0.12.2"):
    return ParsedRequirement(canonical_name=name, extras=[], specifier=f"=={version}", marker=None,
                             pinned=True, raw_line=f"{name}=={version}", line_number=0)


def _release(url=WHEEL_URL, requires=(), **extra):
    item = {"filename": url.rsplit("/", 1)[1], "packagetype": "bdist_wheel", "url": url, **extra}
    return {"info": {"name": "flask", "version": "0.12.2", "requires_dist": list(requires)}, "urls": [item]}


def _wheel(metadata_text="Metadata-Version: 2.0\nRequires-Dist: click>=2.0\n") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("flask-0.12.2.dist-info/METADATA", metadata_text)
    return buf.getvalue()


def _fail_first(n, failure, then):
    """Handler: the first n calls fail with `failure` (a status code or an exception class)."""
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if len(calls) <= n:
            if isinstance(failure, int):
                return httpx.Response(failure)
            raise failure("injected", request=request)
        return then(request)

    return handler, calls


async def _recover(handler, cache=None):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await recover_metadata(_req(), cache or Cache(":memory:"), client)


# --- R2.14 one retry ---------------------------------------------------------------------------


async def test_retry_once_retries_only_transient_failures():
    attempts = []

    async def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise httpx.ConnectError("down")
        return "ok"

    assert await retry_once(flaky) == "ok" and len(attempts) == 2

    attempts.clear()

    async def broken():
        attempts.append(1)
        raise RuntimeError("not transient")

    with pytest.raises(RuntimeError):
        await retry_once(broken)
    assert len(attempts) == 1
    assert metadata.is_transient(httpx.HTTPStatusError("x", request=httpx.Request("GET", "https://a"),
                                                       response=httpx.Response(503)))
    assert not metadata.is_transient(httpx.HTTPStatusError("x", request=httpx.Request("GET", "https://a"),
                                                           response=httpx.Response(404)))


@pytest.mark.parametrize("failure", [503, httpx.ConnectError, httpx.ReadTimeout])
async def test_pypi_json_is_retried_once_after_a_transient_failure(failure):
    handler, calls = _fail_first(1, failure, lambda r: httpx.Response(200, json=_release(requires=["click>=2.0"])))
    result = await _recover(handler)
    assert result.error is None and result.evidence.source == EvidenceSource.PYPI_JSON
    assert len(calls) == 2


async def test_pypi_json_gives_up_after_the_second_failure_and_caches_nothing():
    cache = Cache(":memory:")
    handler, calls = _fail_first(2, httpx.ReadTimeout, lambda r: httpx.Response(200, json=_release(requires=["six"])))
    first = await _recover(handler, cache)
    second = await _recover(handler, cache)  # the transport now answers
    assert first.unknown_reason == "PyPI timeout" and len(calls) == 3
    assert second.error is None and [d.target for d in second.dependencies] == ["six"]


@pytest.mark.parametrize("status", [404, 400, 429])
async def test_a_4xx_is_not_retried(status):
    handler, calls = _fail_first(5, status, lambda r: httpx.Response(200))
    await _recover(handler)
    assert len(calls) == 1


async def test_wheel_download_is_retried_once_after_a_5xx():
    wheel_calls = []

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release())
        wheel_calls.append(1)
        return httpx.Response(502) if len(wheel_calls) == 1 else httpx.Response(200, content=_wheel())

    result = await _recover(handler)
    assert result.error is None and result.evidence.source == EvidenceSource.WHEEL_METADATA
    assert len(wheel_calls) == 2


async def test_a_cap_refusal_is_not_retried(monkeypatch):
    monkeypatch.setattr(metadata, "MAX_WHEEL_BYTES", 100)
    wheel_calls = []

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release())
        wheel_calls.append(1)
        return httpx.Response(200, content=b"\0" * 500)

    result = await _recover(handler)
    assert result.error == "Refused wheel download over 100 bytes"
    assert len(wheel_calls) == 1


async def test_metadata_file_failing_twice_falls_back_to_the_wheel():
    body = b"Metadata-Version: 2.1\nRequires-Dist: click\n"
    seen = []

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(**{"core-metadata": {"sha256": hashlib.sha256(body).hexdigest()}}))
        seen.append(request.url.path.rsplit(".", 1)[1])
        if request.url.path.endswith(".metadata"):
            return httpx.Response(503)
        return httpx.Response(200, content=_wheel())

    result = await _recover(handler)
    assert result.error is None and result.evidence.url == WHEEL_URL
    assert seen == ["metadata", "metadata", "whl"]


async def test_simple_api_is_retried_once_after_a_502():
    # judge-A N4: GET /versions/click answered 502 once and 200 a minute later.
    handler, calls = _fail_first(1, 502, lambda r: httpx.Response(200, json=simple_body("click")))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        index = await fetch_versions("click", Cache(":memory:"), client)
    assert [str(r.version) for r in index.newest_first()] == ["6.7"] and len(calls) == 2


async def test_simple_api_reports_after_two_failures_and_does_not_cache():
    cache = Cache(":memory:")
    handler, calls = _fail_first(2, 503, lambda r: httpx.Response(200, json=simple_body("click")))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(VersionsUnavailable, match="HTTP 503"):
            await fetch_versions("click", cache, client)
        index = await fetch_versions("click", cache, client)
    assert len(calls) == 3 and index.releases


async def test_osv_batch_and_detail_are_retried_once():
    counts = {"batch": 0, "detail": 0}

    def handler(request):
        if request.url.path == "/v1/querybatch":
            counts["batch"] += 1
            if counts["batch"] == 1:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(200, json={"results": [{"vulns": [{"id": "GHSA-aaaa-bbbb-cccc",
                                                                        "modified": "2024-01-01T00:00:00Z"}]}]})
        counts["detail"] += 1
        if counts["detail"] == 1:
            return httpx.Response(500)
        return httpx.Response(200, json={"id": "GHSA-aaaa-bbbb-cccc", "aliases": [],
                                         "database_specific": {"severity": "HIGH"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await query_vulnerabilities([("requests", "2.19.0")], Cache(":memory:"), client)
    pv = result.per_package[("requests", "2.19.0")]
    assert not pv.is_unknown and pv.dedup_count == 1
    assert counts == {"batch": 2, "detail": 2}


def test_default_retry_pause_is_short():
    # tests/conftest.py sets the live value to 0; the shipped default is in the source.
    import inspect

    assert "RETRY_PAUSE_SECONDS = 0.5" in inspect.getsource(metadata)


# --- R11.7 wheel download semaphore ---------------------------------------------------------


async def test_full_wheel_downloads_are_capped_but_metadata_files_are_not():
    in_flight = {"whl": 0, "metadata": 0}
    peak = {"whl": 0, "metadata": 0}
    body = b"Metadata-Version: 2.1\nRequires-Dist: click\n"
    digest = hashlib.sha256(body).hexdigest()

    async def handler(request):
        if request.url.host == "pypi.org":
            name, version = request.url.path.split("/")[2:4]
            url = f"{FILES}/{name}-{version}-py3-none-any.whl"
            extra = {"core-metadata": {"sha256": digest}} if name.startswith("meta") else {}
            return httpx.Response(200, json={"info": {"requires_dist": []},
                                             "urls": [{"filename": url.rsplit("/", 1)[1], "url": url,
                                                       "packagetype": "bdist_wheel", **extra}]})
        kind = "metadata" if request.url.path.endswith(".metadata") else "whl"
        in_flight[kind] += 1
        peak[kind] = max(peak[kind], in_flight[kind])
        await asyncio.sleep(0.02)
        in_flight[kind] -= 1
        return httpx.Response(200, content=body if kind == "metadata" else _wheel())

    reqs = [_req(f"wheel{i}", "1.0") for i in range(8)] + [_req(f"meta{i}", "1.0") for i in range(8)]
    cache = Cache(":memory:")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await asyncio.gather(*(recover_metadata(r, cache, client) for r in reqs))
    assert all(r.error is None for r in results)
    assert peak["whl"] == metadata.WHEEL_DOWNLOAD_CONCURRENCY == 3
    assert peak["metadata"] > metadata.WHEEL_DOWNLOAD_CONCURRENCY


# --- R11.7 pip child resource limits -----------------------------------------------------------


class _FakeResource:
    RLIMIT_AS, RLIMIT_CPU, RLIM_INFINITY = 9, 0, -1

    def __init__(self, hard=-1, fail=False):
        self.hard, self.fail, self.set = hard, fail, []

    def prlimit(self, pid, rid, limits=None):
        if self.fail:
            raise ProcessLookupError("gone")
        if limits is None:
            return (self.RLIM_INFINITY, self.hard)
        self.set.append((pid, rid, limits))
        return (self.RLIM_INFINITY, self.hard)


def test_child_limits_are_built_from_constants_where_the_os_has_them():
    fake = _FakeResource()
    assert worker.child_limits(fake) == [(9, worker.CHILD_MEMORY_LIMIT_BYTES), (0, worker.CHILD_CPU_LIMIT_SECONDS)]
    assert worker.CHILD_MEMORY_LIMIT_BYTES == 1024 ** 3 and worker.CHILD_CPU_LIMIT_SECONDS == 60
    assert worker.child_limits(None) == []  # Windows: no resource module

    class NoPrlimit:  # macOS: resource without prlimit
        RLIMIT_AS, RLIMIT_CPU = 9, 0

    assert worker.child_limits(NoPrlimit()) == []


def test_limit_child_sets_the_limits_and_never_exceeds_the_hard_limit():
    fake = _FakeResource()
    assert worker.limit_child(42, fake) == [(9, 1024 ** 3), (0, 60)]
    assert fake.set == [(42, 9, (1024 ** 3, 1024 ** 3)), (42, 0, (60, 60))]

    low = _FakeResource(hard=30)
    worker.limit_child(7, low)
    assert low.set == [(7, 9, (30, 30)), (7, 0, (30, 30))]

    assert worker.limit_child(1, _FakeResource(fail=True)) == []  # child already gone: skipped
    assert worker.limit_child(1, None) == []


def test_run_pip_runs_a_child_and_stops_it_at_the_timeout(tmp_path):
    import subprocess
    import sys

    env = worker.clean_environment()
    done = worker._run_pip([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr)"],
                           env, str(tmp_path), 30)
    assert done.returncode == 0 and done.stdout.strip() == "out" and done.stderr.strip() == "err"
    with pytest.raises(subprocess.TimeoutExpired):
        worker._run_pip([sys.executable, "-c", "import time; time.sleep(30)"], env, str(tmp_path), 1)


def test_this_platform_uses_resource_only_on_posix():
    import os

    if os.name == "nt":
        assert worker._resource is None
    else:
        assert worker._resource is not None
