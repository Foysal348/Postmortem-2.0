"""
API tests for app/main.py (task 12.1): upload, declared graph JSON, force remove.

No live network: PyPI and OSV are served by an httpx.MockTransport with recorded-shape
fixtures for the demo patient (samples/legacy_flask_requests.txt). The app runs in the
test's event loop through httpx.ASGITransport, so the in-memory SQLite cache stays on
one thread.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Callable, Optional

import httpx
import pytest

from app.cache import Cache
from app.main import MAX_MULTIPART_BODY_BYTES, create_app

FILES = "https://files.pythonhosted.org/packages"

# (name, version) -> (requires_dist in PyPI JSON, wheel Requires-Dist lines or None if sdist-only)
PYPI_FIXTURES: dict[tuple[str, str], tuple[Optional[list[str]], Optional[list[str]]]] = {
    # flask 0.12.2: empty requires_dist in PyPI JSON, deps only in wheel METADATA
    ("flask", "0.12.2"): ([], ["Werkzeug>=0.7", "Jinja2>=2.4", "itsdangerous>=0.21", "click>=2.0"]),
    ("werkzeug", "0.14.1"): (["coverage; extra == 'dev'", "watchdog; extra == 'watchdog'"], []),
    ("jinja2", "2.10"): (["MarkupSafe>=0.23", "Babel>=0.8; extra == 'i18n'"], []),
    ("markupsafe", "1.0"): (None, None),  # sdist-only -> Unknown
    ("itsdangerous", "0.24"): (None, None),  # sdist-only -> Unknown
    ("click", "6.7"): (None, []),
    ("requests", "2.19.0"): (
        [
            "chardet (<3.1.0,>=3.0.2)",
            "idna (<2.8,>=2.5)",
            "urllib3 (<1.24,>=1.21.1)",
            "certifi (>=2017.4.17)",
            "PySocks (!=1.5.7,>=1.5.6); extra == 'socks'",
        ],
        [],
    ),
    ("urllib3", "1.24.1"): (["pyOpenSSL>=0.14; extra == 'secure'"], []),
    ("certifi", "2018.4.16"): (None, []),
    ("chardet", "3.0.4"): (None, []),
    ("idna", "2.6"): (None, []),
}

OSV_BATCH: dict[tuple[str, str], list[str]] = {
    ("requests", "2.19.0"): ["GHSA-x84v-xcm2-53pg", "PYSEC-2018-28"],
    ("urllib3", "1.24.1"): ["PYSEC-2019-132"],
    ("jinja2", "2.10"): ["GHSA-462w-v97r-4m45"],
}

OSV_DETAILS: dict[str, dict] = {
    "GHSA-x84v-xcm2-53pg": {
        "id": "GHSA-x84v-xcm2-53pg",
        "modified": "2024-02-20T14:30:00Z",
        "aliases": ["CVE-2018-18074", "PYSEC-2018-28"],
        "database_specific": {"severity": "HIGH", "github_reviewed": True},
    },
    "PYSEC-2018-28": {
        "id": "PYSEC-2018-28",
        "modified": "2021-06-10T06:51:00.123456789Z",
        "aliases": ["CVE-2018-18074", "GHSA-x84v-xcm2-53pg"],
        "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"}],
    },
    "PYSEC-2019-132": {
        "id": "PYSEC-2019-132",
        "modified": "2021-07-05T00:00:00Z",
        "aliases": ["CVE-2019-11324", "GHSA-mh33-7rrq-662w"],
    },
    "GHSA-462w-v97r-4m45": {
        "id": "GHSA-462w-v97r-4m45",
        "modified": "2023-01-01T00:00:00Z",
        "aliases": ["CVE-2019-10906"],
        "database_specific": {"severity": "HIGH"},
    },
}


def _wheel_name(name: str, version: str) -> str:
    return f"{name}-{version}-py2.py3-none-any.whl"


def _pypi_json(name: str, version: str) -> dict:
    requires_dist, wheel = PYPI_FIXTURES[(name, version)]
    urls = [
        {"filename": f"{name}-{version}.tar.gz", "url": f"{FILES}/{name}-{version}.tar.gz", "packagetype": "sdist"}
    ]
    if wheel is not None:
        urls.append(
            {
                "filename": _wheel_name(name, version),
                "url": f"{FILES}/{_wheel_name(name, version)}",
                "packagetype": "bdist_wheel",
            }
        )
    return {"info": {"name": name, "version": version, "requires_dist": requires_dist}, "urls": urls}


def _wheel_bytes(name: str, version: str, requires: list[str]) -> bytes:
    meta = [f"Metadata-Version: 2.0", f"Name: {name}", f"Version: {version}"]
    meta += [f"Requires-Dist: {r}" for r in requires]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{name.replace('-', '_')}-{version}.dist-info/METADATA", "\n".join(meta) + "\n")
    return buf.getvalue()


_PYPI_RE = re.compile(r"^/pypi/([^/]+)/([^/]+)/json$")
_WHEEL_RE = re.compile(r"^/packages/(.+)-([^-]+)-py2\.py3-none-any\.whl$")


def make_handler(osv_status: int = 200, calls: Optional[list[str]] = None) -> Callable:
    """MockTransport handler serving the fixtures; osv_status != 200 makes OSV fail."""

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(f"{request.method} {request.url}")
        host, path = request.url.host, request.url.path
        if host == "pypi.org":
            m = _PYPI_RE.match(path)
            if m and (m.group(1), m.group(2)) in PYPI_FIXTURES:
                return httpx.Response(200, json=_pypi_json(m.group(1), m.group(2)))
            return httpx.Response(404, json={"message": "Not Found"})
        if host == "files.pythonhosted.org":
            m = _WHEEL_RE.match(path)
            if m:
                key = (m.group(1), m.group(2))
                wheel = PYPI_FIXTURES.get(key, (None, None))[1]
                if wheel is not None:
                    return httpx.Response(200, content=_wheel_bytes(key[0], key[1], wheel))
            return httpx.Response(404)
        if host == "api.osv.dev":
            if osv_status != 200:
                return httpx.Response(osv_status)
            if path == "/v1/querybatch":
                queries = json.loads(request.content)["queries"]
                results = []
                for q in queries:
                    ids = OSV_BATCH.get((q["package"]["name"], q["version"]), [])
                    results.append({"vulns": [{"id": i, "modified": "2024-01-01T00:00:00Z"} for i in ids]} if ids else {})
                return httpx.Response(200, json={"results": results})
            if path.startswith("/v1/vulns/"):
                record = OSV_DETAILS.get(path.removeprefix("/v1/vulns/"))
                return httpx.Response(200, json=record) if record else httpx.Response(404)
        return httpx.Response(404)

    return handler


@pytest.fixture
async def api_factory():
    """Build (api client, app) pairs over a MockTransport; closes every client afterwards."""
    opened: list[httpx.AsyncClient] = []

    def _make(handler: Callable):
        outbound = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        app = create_app(cache=Cache(":memory:"), http_client=outbound)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        opened.extend([client, outbound])
        return client, app

    yield _make
    for c in opened:
        await c.aclose()


@pytest.fixture
async def api(api_factory):
    client, app = api_factory(make_handler())
    async with client:
        yield client, app


def _node(graph: dict, name: str) -> dict:
    return next(n for n in graph["nodes"] if n["id"] == name)


async def _sample_graph(client: httpx.AsyncClient) -> tuple[str, dict]:
    created = await client.post("/api/patients/sample")
    assert created.status_code == 200
    pid = created.json()["patient_id"]
    res = await client.get(f"/api/patients/{pid}")
    assert res.status_code == 200
    return pid, res.json()


# --- POST /api/patients ---------------------------------------------------------


async def test_upload_json_text_creates_patient(api):
    client, app = api
    res = await client.post("/api/patients", json={"text": "Flask==0.12.2\nrequests>=2\n"})
    assert res.status_code == 200
    body = res.json()
    assert re.fullmatch(r"[0-9a-f]{32}", body["patient_id"])
    assert [r["canonical_name"] for r in body["requirements"]] == ["flask", "requests"]
    assert body["rejected"] is False
    assert body["errors"] == []
    assert body["summary"] == {"requirement_count": 2, "pinned_count": 1, "unpinned_count": 1, "error_count": 0}
    assert len(app.state.patients) == 1


async def test_upload_multipart_file(api):
    client, _ = api
    files = {"file": ("requirements.txt", b"\xef\xbb\xbfClick==6.7\n", "text/plain")}
    res = await client.post("/api/patients", files=files)
    assert res.status_code == 200
    body = res.json()
    assert body["requirements"][0]["canonical_name"] == "click"
    assert body["requirements"][0]["pinned"] is True


async def test_upload_with_line_errors_still_creates_patient(api):
    client, _ = api
    text = "click==6.7\n-r other.txt\nfoo @ https://example.com/foo.whl\n"
    res = await client.post("/api/patients", json={"text": text})
    assert res.status_code == 200
    body = res.json()
    assert body["patient_id"]
    assert {e["reason"] for e in body["errors"]} == {"pip_option", "url_not_allowed"}


async def test_oversized_manifest_rejected_without_patient(api):
    client, app = api
    res = await client.post("/api/patients", json={"text": "#" * (64 * 1024 + 1)})
    assert res.status_code == 400
    body = res.json()
    assert body["rejected"] is True and body["patient_id"] is None
    assert body["errors"][0]["reason"] == "byte_size_exceeded"
    assert len(app.state.patients) == 0


async def test_too_many_lines_rejected(api):
    client, app = api
    text = "\n".join(f"pkg{i}==1.0" for i in range(201))
    res = await client.post("/api/patients", json={"text": text})
    assert res.status_code == 400
    assert res.json()["errors"][0]["reason"] == "line_count_exceeded"
    assert len(app.state.patients) == 0


async def test_manifest_with_no_valid_lines_is_422(api):
    client, app = api
    res = await client.post("/api/patients", json={"text": "-r other.txt\n--index-url https://evil\n"})
    assert res.status_code == 422
    body = res.json()
    assert body["patient_id"] is None and body["rejected"] is True
    assert "no_valid_requirements" in {e["reason"] for e in body["errors"]}
    assert len(app.state.patients) == 0


async def test_body_over_cap_is_413_before_parsing(api):
    client, app = api
    files = {"file": ("requirements.txt", b"#" * (MAX_MULTIPART_BODY_BYTES + 1), "text/plain")}
    res = await client.post("/api/patients", files=files)
    assert res.status_code == 413
    assert res.json()["rejected"] is True
    assert len(app.state.patients) == 0


async def test_malformed_upload_requests(api):
    client, _ = api
    assert (await client.post("/api/patients", json={"nope": 1})).status_code == 400
    assert (await client.post("/api/patients", content=b"{", headers={"content-type": "application/json"})).status_code == 400
    assert (await client.post("/api/patients", content=b"click==6.7", headers={"content-type": "text/plain"})).status_code == 415
    no_file = await client.post("/api/patients", data={"text": "click==6.7"}, files={"other": ("x", b"y")})
    assert no_file.status_code == 400


# --- GET /api/patients/{id} -------------------------------------------------------


async def test_sample_graph_shape(api):
    client, _ = api
    pid, graph = await _sample_graph(client)

    assert graph["patient_id"] == pid
    assert graph["graph_kind"] == "declared"
    env = graph["target_environment"]
    assert (env["python_version"], env["platform_system"], env["platform_machine"]) == ("3.12", "Linux", "x86_64")
    assert graph["target_environment_label"] == "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"

    # R4.1 demo conflict: requests==2.19.0 requires urllib3<1.24,>=1.21.1; manifest pins 1.24.1
    assert graph["conflicts"] == [
        {
            "requirer": "requests",
            "required": "urllib3",
            "specifier": "<1.24,>=1.21.1",
            "pinned_version": "1.24.1",
            "evidence": graph["conflicts"][0]["evidence"],
            "assumed": False,  # R10.3: urllib3 is pinned in the manifest, not Assumed
            "assumed_side": None,  # R4.3: requests is pinned too
            "requirer_version": "2.19.0",
        }
    ]
    assert graph["conflicts"][0]["evidence"]["source"] == "pypi-json"
    conflict_edge = next(e for e in graph["edges"] if (e["source"], e["target"]) == ("requests", "urllib3"))
    assert conflict_edge["conflict"] is True and conflict_edge["marker_applies"] is True

    # R2.2 fallback: flask edges come from wheel METADATA
    flask_edges = {e["target"]: e for e in graph["edges"] if e["source"] == "flask"}
    assert set(flask_edges) == {"werkzeug", "jinja2", "itsdangerous", "click"}
    assert all(e["evidence"]["source"] == "wheel-metadata" for e in flask_edges.values())
    # R3.2: extras-guarded edges dropped
    assert not any(e["target"] in {"pysocks", "babel", "coverage", "pyopenssl"} for e in graph["edges"])

    # R2.3 / R2.11: sdist-only packages are Unknown, never healthy
    unknowns = {u["id"]: u["reason"] for u in graph["unknowns"]}
    assert {"markupsafe", "itsdangerous"} <= set(unknowns)
    assert unknowns["markupsafe"] == "No wheel found on PyPI"
    markupsafe = _node(graph, "markupsafe")
    assert markupsafe["status"] == "unknown"
    assert markupsafe["metadata"]["status"] == "unknown"
    assert markupsafe["osv"]["status"] == "checked"  # version known, so OSV ran; status stays unknown

    statuses = {n["id"]: n["status"] for n in graph["nodes"]}
    assert statuses["requests"] == "conflict" and statuses["urllib3"] == "conflict"
    assert statuses["jinja2"] == "vulnerable"
    assert statuses["click"] == "healthy" and statuses["flask"] == "healthy"
    assert _node(graph, "flask")["evidence"]["source"] == "wheel-metadata"
    assert _node(graph, "click")["version"] == "6.7"

    # CONFLICT keeps precedence, the vulnerability is still exposed on the node
    requests_node = _node(graph, "requests")
    assert requests_node["vulnerable"] is True and requests_node["finding_count"] == 1
    assert requests_node["in_conflict"] is True

    vulns = graph["vulnerabilities"]
    assert set(vulns) == set(statuses)
    req_v = vulns["requests"]
    assert (req_v["version"], req_v["raw_count"], req_v["dedup_count"], req_v["is_unknown"]) == ("2.19.0", 2, 1, False)
    finding = req_v["findings"][0]
    assert {"GHSA-x84v-xcm2-53pg", "PYSEC-2018-28", "CVE-2018-18074"} <= set(finding["ids"])
    assert (finding["severity_label"], finding["severity_source"]) == ("HIGH", "database_specific.severity")
    adv = finding["advisories"][0]
    assert adv["url"].startswith("https://osv.dev/vulnerability/")
    assert adv["evidence"]["source"] == "osv"
    urllib3_finding = vulns["urllib3"]["findings"][0]
    assert (urllib3_finding["severity_label"], urllib3_finding["severity_source"]) == ("severity unknown", "none")
    # R5.4: no OSV record is never "safe"
    assert vulns["click"]["raw_count"] == 0
    assert vulns["click"]["label"].startswith("No known OSV records found")
    assert "safe" not in vulns["click"]["label"].replace("does not mean safe", "")

    assert graph["summary"]["conflict_count"] == 1
    assert sum(graph["summary"]["status_counts"].values()) == len(graph["nodes"])


async def test_graph_is_built_once_per_patient(api_factory):
    calls: list[str] = []
    client, _ = api_factory(make_handler(calls=calls))
    async with client:
        pid, _ = await _sample_graph(client)
        after_first = len(calls)
        assert after_first > 0
        assert (await client.get(f"/api/patients/{pid}")).status_code == 200
        assert (await client.post(f"/api/patients/{pid}/force-remove", json={"package": "urllib3"})).status_code == 200
        assert len(calls) == after_first


async def test_osv_unreachable_node_is_not_healthy(api_factory):
    client, _ = api_factory(make_handler(osv_status=503))
    async with client:
        created = await client.post("/api/patients", json={"text": "click==6.7\nsix\n"})
        graph = (await client.get(f"/api/patients/{created.json()['patient_id']}")).json()

    click = _node(graph, "click")
    assert click["metadata"]["status"] == "recovered"
    assert click["osv"]["status"] == "unknown"
    assert "OSV unreachable" in click["osv"]["reason"]
    assert click["status"] == "unknown"
    assert click["unknown_reason"].startswith("Vulnerability status unknown")
    assert graph["vulnerabilities"]["click"]["is_unknown"] is True
    # unpinned: OSV never queried, also unknown
    assert _node(graph, "six")["osv"]["status"] == "unknown"
    assert graph["vulnerabilities"]["six"]["version"] is None
    assert all(n["status"] != "healthy" for n in graph["nodes"])
    assert {u["id"] for u in graph["unknowns"]} == {"click", "six"}


# --- POST /api/patients/{id}/force-remove -----------------------------------------


async def test_force_remove_urllib3_impacts_requests(api):
    client, _ = api
    created = await client.post("/api/patients/sample")
    pid = created.json()["patient_id"]
    # no prior GET: the graph is built on demand; name is canonicalized
    res = await client.post(f"/api/patients/{pid}/force-remove", json={"package": "URLLIB3"})
    assert res.status_code == 200
    body = res.json()
    assert body["package"] == "urllib3"
    assert [i["package"] for i in body["impacted"]] == ["requests"]
    assert body["impacted"][0]["specifier"] == "<1.24,>=1.21.1"
    assert body["impacted"][0]["evidence"]["source"] == "pypi-json"
    assert body["incomplete"] is False and body["unknown_involved"] == []
    assert body["retained_shared"] == [] and body["orphaned"] == []
    assert "not a resolver run" in body["label"]


async def test_force_remove_marks_incomplete_with_unknowns(api):
    client, _ = api
    pid, _ = await _sample_graph(client)
    body = (await client.post(f"/api/patients/{pid}/force-remove", json={"package": "jinja2"})).json()
    assert [i["package"] for i in body["impacted"]] == ["flask"]
    assert body["incomplete"] is True
    assert body["unknown_involved"] == ["markupsafe"]
    assert body["retained_shared"] == ["markupsafe"]  # still a root of its own


# --- 404s ---------------------------------------------------------------------------


async def test_not_found_routes(api):
    client, _ = api
    assert (await client.get("/api/patients/doesnotexist")).status_code == 404
    assert (await client.post("/api/patients/doesnotexist/force-remove", json={"package": "x"})).status_code == 404
    pid, _ = await _sample_graph(client)
    res = await client.post(f"/api/patients/{pid}/force-remove", json={"package": "django"})
    assert res.status_code == 404
    assert (await client.post(f"/api/patients/{pid}/force-remove", json={"package": ""})).status_code == 422


async def test_api_index(api):
    client, _ = api
    res = await client.get("/api")
    assert res.status_code == 200
    body = res.json()
    assert body["name"] == "PostMortem 2.0"
    assert body["target_environment"] == "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"
    assert "GET /api/patients/{id}" in body["endpoints"]


async def test_index_serves_the_page(api):
    client, _ = api
    res = await client.get("/")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    # The h1 starts with the decorative coffin logo (task 19.1); its text stays the name.
    assert re.search(r"<h1><img [^>]*>PostMortem 2\.0</h1>", res.text)
    assert "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)" in res.text
    assert 'href="/api"' in res.text
