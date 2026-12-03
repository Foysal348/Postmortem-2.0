"""
Public deployment hardening (R11.1-R11.5, task 18.1).

- R11.1 per-address limits key on the right-most X-Forwarded-For hop (the one the proxy
  appended), so a spoofed leftmost entry cannot reset them.
- R11.2 a global cap on resolver runs, independent of the client address.
- R11.3 an analysis semaphore and a per-address upload limit, both 429 + Retry-After.
- R11.4 wheel / .metadata downloads: one host, streamed byte caps, METADATA entry cap.
- R11.5 security headers on every response.
"""

import hashlib
import io
import re
import zipfile

import httpx
from starlette.requests import Request

import app.metadata as metadata
from app.cache import Cache
from app.main import ANALYSIS_BUSY, CONTENT_SECURITY_POLICY, client_address, create_app
from app.metadata import recover_metadata
from app.models import EvidenceSource, ParsedRequirement, ResolutionResult
from tests.unit.test_api import make_handler

FILES = "https://files.pythonhosted.org/packages"


async def _instant(requirements):
    return ResolutionResult(ok=True, resolved={"click": "6.7"}, environment={}, label="x")


async def _app(**kwargs):
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, **kwargs)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return app, client, outbound


async def _operate(client, pid, xff):
    return await client.post(f"/api/patients/{pid}/operations", json={"operations": []},
                             headers={"X-Forwarded-For": xff})


# --- R11.1 client address -------------------------------------------------------------


def _request(headers=(), client=("10.1.1.1", 5000)):
    scope = {"type": "http", "method": "GET", "path": "/", "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers], "client": client}
    return Request(scope)


def test_client_address_is_the_right_most_forwarded_hop():
    assert client_address(_request([("X-Forwarded-For", "6.6.6.6, 203.0.113.9")])) == "203.0.113.9"
    assert client_address(_request([("X-Forwarded-For", "6.6.6.6,, 203.0.113.9 , ")])) == "203.0.113.9"
    # Two header lines: the proxy's is the last one.
    assert client_address(_request([("X-Forwarded-For", "6.6.6.6"),
                                    ("X-Forwarded-For", "203.0.113.9")])) == "203.0.113.9"


def test_client_address_falls_back_to_the_socket_peer_then_unknown():
    assert client_address(_request()) == "10.1.1.1"
    assert client_address(_request([("X-Forwarded-For", " , ")])) == "10.1.1.1"
    assert client_address(_request(client=None)) == "unknown"


async def test_spoofed_leftmost_forwarded_for_cannot_reset_the_operations_limit():
    app, client, outbound = await _app(resolver=_instant, operations_per_minute=2)
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    codes = [(await _operate(client, pid, f"198.51.100.{i}, 203.0.113.9")).status_code for i in range(3)]
    other = await _operate(client, pid, "198.51.100.1, 203.0.113.10")
    await client.aclose(); await outbound.aclose()
    assert codes == [200, 200, 429]
    assert other.status_code == 200  # a different proxy-appended hop is a different client


# --- R11.2 global resolver cap ------------------------------------------------------------


async def test_global_resolver_cap_applies_across_addresses():
    app, client, outbound = await _app(resolver=_instant, operations_per_minute=100, resolver_runs_per_minute=2)
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    responses = [await _operate(client, pid, f"203.0.113.{i}") for i in range(3)]
    await client.aclose(); await outbound.aclose()
    assert [r.status_code for r in responses] == [200, 200, 429]
    assert int(responses[2].headers["retry-after"]) >= 1
    assert responses[2].json()["detail"].startswith("The theatre is exhausted: 2 surgeries from all visitors")


# --- R11.3 uploads and analysis -------------------------------------------------------------


async def test_uploads_are_limited_per_address_with_429():
    app, client, outbound = await _app(uploads_per_minute=2)
    a = {"X-Forwarded-For": "203.0.113.9"}
    first = await client.post("/api/patients/sample", headers=a)
    second = await client.post("/api/patients", json={"text": "click==6.7\n"}, headers=a)
    third = await client.post("/api/patients", json={"text": "click==6.7\n"}, headers=a)
    sample = await client.post("/api/patients/sample", headers=a)
    other = await client.post("/api/patients", json={"text": "click==6.7\n"},
                              headers={"X-Forwarded-For": "203.0.113.10"})
    await client.aclose(); await outbound.aclose()
    assert [r.status_code for r in (first, second, third, sample, other)] == [200, 200, 429, 429, 200]
    assert int(third.headers["retry-after"]) >= 1
    assert third.json()["detail"].startswith("Easy, doctor: 2 patients from your address")


async def test_cold_analysis_gets_429_while_all_slots_are_held_and_memoized_never_waits():
    app, client, outbound = await _app(analysis_concurrency=1, analysis_wait_seconds=0.05)
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    gate = app.state.analysis_gate
    await gate.acquire()  # another autopsy holds the only slot
    busy = await client.get(f"/api/patients/{pid}")
    gate.release()
    done = await client.get(f"/api/patients/{pid}")
    await gate.acquire()
    memoized = await client.get(f"/api/patients/{pid}")
    gate.release()
    await client.aclose(); await outbound.aclose()
    assert busy.status_code == 429
    assert busy.json()["detail"] == ANALYSIS_BUSY
    assert busy.headers["retry-after"] == "5"
    assert done.status_code == 200 and memoized.status_code == 200


# --- R11.5 security headers ---------------------------------------------------------------------


async def test_security_headers_on_page_api_static_and_errors():
    app, client, outbound = await _app()
    responses = [await client.get(p) for p in ("/", "/api", "/static/css/app.css", "/api/patients/nope")]
    page = responses[0].text
    await client.aclose(); await outbound.aclose()
    assert [r.status_code for r in responses] == [200, 200, 200, 404]
    for r in responses:
        assert r.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
    for directive in ("default-src 'self'", "script-src 'self'", "style-src 'self' https://fonts.googleapis.com",
                      "font-src https://fonts.gstatic.com", "img-src 'self' data:", "connect-src 'self'",
                      "frame-ancestors 'none'", "base-uri 'none'", "form-action 'self'"):
        assert directive in CONTENT_SECURITY_POLICY
    assert "unsafe-inline" not in CONTENT_SECURITY_POLICY and "unsafe-eval" not in CONTENT_SECURITY_POLICY
    # Nothing on the page needs 'unsafe-inline': no style attributes, no inline handlers,
    # and every <script> is external or a JSON data block.
    assert not re.search(r"\sstyle\s*=", page, re.I)
    assert not re.search(r"\son[a-z]+\s*=", page, re.I)
    for tag in re.findall(r"<script\b[^>]*>", page, re.I):
        assert " src=" in tag or 'type="application/json"' in tag, tag


def test_csp_style_hash_matches_the_stylesheet_cytoscape_inserts():
    import base64
    from app.main import STATIC_DIR

    style = ".__________cytoscape_container { position: relative; }"
    vendor = (STATIC_DIR / "vendor" / "cytoscape.min.js").read_text(encoding="utf-8")
    assert '"."+s+" { position: relative; }"' in vendor and 's="__________cytoscape_container"' in vendor
    digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in CONTENT_SECURITY_POLICY


# --- R11.4 wheel downloads ------------------------------------------------------------------------


def _req(name="flask", version="0.12.2"):
    return ParsedRequirement(canonical_name=name, extras=[], specifier=f"=={version}", marker=None,
                             pinned=True, raw_line=f"{name}=={version}", line_number=0)


def _release(url, **extra):
    item = {"filename": "flask-0.12.2-py2.py3-none-any.whl", "packagetype": "bdist_wheel", "url": url, **extra}
    return {"info": {"name": "flask", "version": "0.12.2", "requires_dist": []}, "urls": [item]}


def _wheel(metadata_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("flask-0.12.2.dist-info/METADATA", metadata_text)
    return buf.getvalue()


async def _recover(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await recover_metadata(_req(), Cache(":memory:"), client)


async def test_wheel_from_another_host_is_refused_without_a_request():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release("https://evil.example/flask-0.12.2-py2.py3-none-any.whl"))
        return httpx.Response(200, content=_wheel("Requires-Dist: evil\n"))

    result = await _recover(handler)
    assert result.error == "Refused download from evil.example"
    assert result.evidence.source == EvidenceSource.UNKNOWN and result.dependencies == []
    assert result.evidence.url == "https://pypi.org/pypi/flask/0.12.2/json"
    assert calls == ["pypi.org"]


async def test_oversize_wheel_stream_is_stopped_at_the_cap(monkeypatch):
    monkeypatch.setattr(metadata, "MAX_WHEEL_BYTES", 4096)
    sent = []

    async def endless():  # no Content-Length: only the streamed count can stop it
        for _ in range(1000):
            sent.append(1024)
            yield b"\0" * 1024

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"))
        return httpx.Response(200, content=endless())

    result = await _recover(handler)
    assert result.error == "Refused wheel download over 4096 bytes"
    assert result.evidence.source == EvidenceSource.UNKNOWN
    assert sum(sent) <= 4096 + 2 * 1024  # stopped right after the cap, not after 1 MB


async def test_declared_oversize_wheel_is_refused_from_content_length(monkeypatch):
    monkeypatch.setattr(metadata, "MAX_WHEEL_BYTES", 4096)

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"))
        return httpx.Response(200, content=b"\0" * 5000)  # Content-Length: 5000

    result = await _recover(handler)
    assert result.error == "Refused wheel download over 4096 bytes"


async def test_oversize_core_metadata_file_is_refused(monkeypatch):
    monkeypatch.setattr(metadata, "MAX_METADATA_FILE_BYTES", 1000)
    body = b"Requires-Dist: six\n" + b"#" * 2000
    url = f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(url, **{"core-metadata": {"sha256": hashlib.sha256(body).hexdigest()}}))
        if request.url.path.endswith(".metadata"):
            return httpx.Response(200, content=body)
        raise AssertionError("no wheel download after a refused .metadata file")

    result = await _recover(handler)
    assert result.error == "Refused METADATA file over 1000 bytes"


async def test_oversize_metadata_zip_entry_is_refused(monkeypatch):
    monkeypatch.setattr(metadata, "MAX_METADATA_ENTRY_BYTES", 1000)
    wheel = _wheel("Metadata-Version: 2.0\nRequires-Dist: six\n" + "#" * 5000 + "\n")  # compresses well

    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"))
        return httpx.Response(200, content=wheel)

    assert len(wheel) < 1000  # the download itself is small; only the entry is large
    result = await _recover(handler)
    assert result.error == "Refused METADATA entry over 1000 bytes"
    assert result.evidence.source == EvidenceSource.UNKNOWN and result.dependencies == []


async def test_wheel_within_the_caps_is_still_read():
    def handler(request):
        if request.url.host == "pypi.org":
            return httpx.Response(200, json=_release(f"{FILES}/flask-0.12.2-py2.py3-none-any.whl"))
        return httpx.Response(200, content=_wheel("Metadata-Version: 2.0\nRequires-Dist: click>=2.0\n"))

    result = await _recover(handler)
    assert result.error is None and result.evidence.source == EvidenceSource.WHEEL_METADATA
    assert [d.target for d in result.dependencies] == ["click"]
