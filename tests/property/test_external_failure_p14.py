"""
Property test P14: any external-service failure yields a result without raising.

Feature: postmortem, Property 14: Any external-service failure yields a result without raising.

Random failure modes are injected through an httpx.MockTransport (no live network):
PyPI or OSV unreachable (connection errors), timeouts, HTTP 4xx/5xx, PyPI "not found",
malformed or wrongly shaped JSON, a transport that raises an unexpected exception, and
on the wheel path (Stage 2, read with `client.stream`) an unreadable zip, a wheel without
METADATA, oversized downloads (wheel, PEP 658 .metadata file, METADATA zip entry; the
caps are lowered for the test) and a wheel URL on a foreign host.

The real code runs under each failure: `recover_metadata`, `query_vulnerabilities`,
`build_declared_graph_async` (recover_metadata + fetch_versions on one client) and
`app.main.analyse` end to end. Each must return a result whose affected entries are
Unknown with a recorded reason, and must not raise. Transient failures are retried once
first (R2.14); the failure modes above fail on every call, so the retry fails too. The
last property makes only the first call fail and expects a valid result.

**Validates: Requirements 2.7, 2.8, 2.9, 2.10, 2.14**
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from contextlib import contextmanager
from typing import Callable

import httpx
from hypothesis import event, given, settings, strategies as st

import app.metadata as metadata_mod
from app.cache import Cache
from app.graph import DeclaredGraph, build_declared_graph_async
from app.main import Analysis, Patient, analyse, graph_json
from app.metadata import recover_metadata
from app.models import EvidenceSource, NodeStatus, OSVResult, ParsedRequirement
from app.osv import query_vulnerabilities
from app.validate import validate_manifest

FILES = "https://files.pythonhosted.org/packages/xx/yy"
FOREIGN_HOST = "evil.example"
WHEEL_CAP, FILE_CAP, ENTRY_CAP = 4096, 1000, 1000  # lowered caps (R11.4) for the test

NAMES = ["alpha", "beta-pkg", "gamma_x", "Delta"]
VERSIONS = ["1.0", "2.3.4", "0.9rc1"]
UNPINNED_SPECS = ["", ">=1.0", "~=2.0", "<3"]

# --- failure modes -------------------------------------------------------------------
# A mode is a (kind, param) tuple; _respond() turns it into a response or an exception.

_transport = st.one_of(
    st.tuples(st.just("connect"), st.sampled_from(["ConnectError", "ReadError", "RemoteProtocolError"])),
    st.tuples(st.just("timeout"), st.sampled_from(["ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"])),
    st.tuples(st.just("crash"), st.just(None)),  # not an httpx error at all
)
_http_4xx = st.tuples(st.just("http"), st.sampled_from([400, 401, 403, 410, 418, 429, 451]))
_http_5xx = st.tuples(st.just("http"), st.sampled_from([500, 502, 503, 504]))
_not_json = st.tuples(st.just("garbage"), st.binary(max_size=40).map(lambda b: b"<html>" + b))

_PYPI_WRONG_SHAPES = [
    b"[]", b'"x"', b"1", b"null", b'{"info": "x"}',
    b'{"info": {"requires_dist": "oops"}}',
    b'{"info": {"requires_dist": [1, 2]}, "urls": "x"}',
    b'{"info": {"requires_dist": null}, "urls": [{"packagetype": "bdist_wheel", "filename": 5}]}',
    b'{"info": {"requires_dist": []}, "urls": [{"packagetype": "sdist", "filename": "p-1.0.tar.gz",'
    b' "url": "https://files.pythonhosted.org/p-1.0.tar.gz"}]}',
]
_SIMPLE_WRONG_SHAPES = [b"[]", b"null", b'{"files": 5}', b'{"name": "x"}', b'{"files": "x"}']
_OSV_DETAIL_WRONG_SHAPES = [b"[]", b'"x"', b"5", b"null"]
_OSV_BATCH_SHAPES = ["not_dict", "results_not_list", "short", "long", "item_not_dict",
                     "vulns_not_list", "vuln_not_dict", "bad_id"]

def _evenly(*branches):
    """Pick a branch uniformly first, so rare kinds are drawn as often as common ones."""
    return st.sampled_from(range(len(branches))).flatmap(lambda i: branches[i])


def _just(kind):
    return st.tuples(st.just(kind), st.just(None))


_wheel_branches = [
    _transport, _http_4xx, _http_5xx, st.tuples(st.just("http"), st.just(404)),
    st.tuples(st.just("bad_zip"), st.binary(max_size=40)),
    _just("no_metadata"), _just("oversized_wheel"), _just("oversized_entry"),
    _just("oversized_core_metadata"), _just("foreign_host"),
]
pypi_json_modes = _evenly(
    _transport, _http_4xx, _http_5xx, _just("not_found"), _not_json,
    st.tuples(st.just("garbage"), st.sampled_from(_PYPI_WRONG_SHAPES)),
    # The JSON is fine but has no requires_dist, so Stage 2 (the wheel) runs and fails.
    *(st.tuples(st.just("wheel"), branch) for branch in _wheel_branches),
)
simple_modes = _evenly(
    _transport, _http_4xx, _http_5xx, _just("not_found"), _not_json,
    st.tuples(st.just("garbage"), st.sampled_from(_SIMPLE_WRONG_SHAPES)),
)
_osv_call_branches = [_transport, _http_4xx, _http_5xx, _not_json]
osv_modes = _evenly(
    *(st.tuples(st.just("batch"), b) for b in _osv_call_branches),
    st.tuples(st.just("batch"), st.tuples(st.just("shape"), st.sampled_from(_OSV_BATCH_SHAPES))),
    *(st.tuples(st.just("detail"), b) for b in _osv_call_branches),
    st.tuples(st.just("detail"), st.tuples(st.just("garbage"), st.sampled_from(_OSV_DETAIL_WRONG_SHAPES))),
)


def _respond(mode: tuple, request: httpx.Request) -> httpx.Response:
    kind, param = mode
    if kind in ("connect", "timeout"):
        raise getattr(httpx, param)(f"injected {param}", request=request)
    if kind == "crash":
        raise RuntimeError("injected transport crash")
    if kind == "http":
        return httpx.Response(param)
    if kind == "not_found":
        return httpx.Response(404)
    if kind == "garbage":
        return httpx.Response(200, content=param)
    raise AssertionError(f"unhandled mode {mode}")


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _good_wheel(dep: str) -> bytes:
    """A readable wheel: if the code ever downloads it, the result is not Unknown."""
    return _zip({"p-1.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: p\nRequires-Dist: {dep}\n".encode()})


def _release(name: str, version: str, wheel_mode: tuple) -> dict:
    filename = f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    host = FOREIGN_HOST if wheel_mode[0] == "foreign_host" else "files.pythonhosted.org"
    item = {"filename": filename, "url": f"https://{host}/packages/xx/yy/{filename}",
            "packagetype": "bdist_wheel", "size": 100}
    if wheel_mode[0] == "oversized_core_metadata":
        item["core-metadata"] = {"sha256": "0" * 64}
    return {"info": {"name": name, "version": version, "requires_dist": []}, "urls": [item]}


def _wheel_response(mode: tuple, request: httpx.Request) -> httpx.Response:
    kind, param = mode
    if kind == "bad_zip":
        return httpx.Response(200, content=b"not a zip" + param)
    if kind == "no_metadata":
        return httpx.Response(200, content=_zip({"p-1.0.dist-info/WHEEL": b"Wheel-Version: 1.0\n"}))
    if kind == "oversized_wheel":
        return httpx.Response(200, content=b"\0" * (WHEEL_CAP + 1))
    if kind == "oversized_entry":
        big = b"Metadata-Version: 2.1\nRequires-Dist: six\n" + b"#" * (ENTRY_CAP * 5) + b"\n"
        return httpx.Response(200, content=_zip({"p-1.0.dist-info/METADATA": big}))
    if kind == "oversized_core_metadata":
        if request.url.path.endswith(".metadata"):
            return httpx.Response(200, content=b"#" * (FILE_CAP + 1))
        return httpx.Response(200, content=_good_wheel("six"))  # must not be reached
    if kind == "foreign_host":
        return httpx.Response(200, content=_good_wheel("evil"))  # must not be reached
    return _respond(mode, request)


def _osv_batch_body(shape: str, n: int) -> bytes:
    results = {
        "not_dict": None, "results_not_list": 5,
        "short": [{}] * (n - 1), "long": [{}] * (n + 1), "item_not_dict": [5] * n,
        "vulns_not_list": [{"vulns": "x"}] * n, "vuln_not_dict": [{"vulns": [5]}] * n,
        "bad_id": [{"vulns": [{"id": "bad id!", "modified": "2024-01-01T00:00:00Z"}]}] * n,
    }[shape]
    return b"[]" if shape == "not_dict" else json.dumps({"results": results}).encode()


def make_handler(json_mode=None, simple_mode=None, osv_mode=None, calls: list | None = None):
    """One transport for PyPI JSON, the PyPI Simple API, wheel files and OSV."""
    calls = calls if calls is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        host, path = request.url.host, request.url.path
        if host == "api.osv.dev":
            stage, mode = osv_mode
            if path == "/v1/querybatch":
                queries = json.loads(request.content)["queries"]
                if stage == "batch":
                    if mode[0] == "shape":
                        return httpx.Response(200, content=_osv_batch_body(mode[1], len(queries)))
                    return _respond(mode, request)
                results = [{"vulns": [{"id": f"GHSA-p14-{i}", "modified": "2024-01-01T00:00:00Z"}]}
                           for i in range(len(queries))]
                return httpx.Response(200, json={"results": results})
            return _respond(mode, request)  # GET /v1/vulns/{id}
        if host == "pypi.org" and path.startswith("/simple/"):
            return _respond(simple_mode, request)
        if host == "pypi.org" and path.startswith("/pypi/"):
            name, version = path.split("/")[2:4]
            if json_mode[0] == "wheel":
                return httpx.Response(200, json=_release(name, version, json_mode[1]))
            return _respond(json_mode, request)
        return _wheel_response(json_mode[1], request)  # files host (or a foreign host)

    return handler


@contextmanager
def _small_caps():
    from unittest.mock import patch

    with patch.object(metadata_mod, "MAX_WHEEL_BYTES", WHEEL_CAP), \
            patch.object(metadata_mod, "MAX_METADATA_FILE_BYTES", FILE_CAP), \
            patch.object(metadata_mod, "MAX_METADATA_ENTRY_BYTES", ENTRY_CAP):
        yield


def _run(coro_factory: Callable[[httpx.AsyncClient, Cache], object], handler):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await coro_factory(client, Cache(":memory:"))

    with _small_caps():
        return asyncio.run(main())


# --- expected reasons ------------------------------------------------------------------


def _wheel_reason_ok(mode: tuple, reason: str) -> bool:
    kind = mode[0]
    return reason == {
        "connect": "PyPI unreachable", "http": "PyPI unreachable", "timeout": "PyPI timeout",
        "crash": "invalid response from PyPI",
        "bad_zip": "wheel METADATA unreadable", "no_metadata": "wheel METADATA unreadable",
        "oversized_wheel": f"Refused wheel download over {WHEEL_CAP} bytes",
        "oversized_core_metadata": f"Refused METADATA file over {FILE_CAP} bytes",
        "oversized_entry": f"Refused METADATA entry over {ENTRY_CAP} bytes",
        "foreign_host": f"Refused download from {FOREIGN_HOST}",
    }[kind]


def _pypi_reason_ok(mode: tuple, reason: str) -> bool:
    kind, param = mode
    if kind == "wheel":
        return _wheel_reason_ok(param, reason)
    if kind == "crash":
        return reason.startswith("Metadata recovery failed: ")
    if kind == "garbage":
        return reason in ("invalid response from PyPI", "No wheel found on PyPI")
    return reason == {"connect": "PyPI unreachable", "http": "PyPI unreachable",
                      "timeout": "PyPI timeout", "not_found": "not found on PyPI"}[kind]


def _osv_reason(mode: tuple) -> str:
    kind, param = mode[1]
    if kind == "connect":
        reason = "OSV unreachable"
    elif kind == "timeout":
        reason = "OSV timeout"
    elif kind == "http":
        reason = f"OSV unreachable (HTTP {param})"
    elif kind == "crash":
        reason = "OSV lookup failed"
    else:  # garbage / shape
        reason = "invalid response from OSV"
    return reason


def _check_no_forbidden_download(json_mode: tuple, calls: list[str]) -> None:
    if json_mode[0] != "wheel":
        return
    kind = json_mode[1][0]
    if kind == "foreign_host":
        assert not any(FOREIGN_HOST in c for c in calls), calls
    if kind == "oversized_core_metadata":
        assert not any(c.endswith(".whl") for c in calls), calls  # refused file: no wheel either


def _mode_label(mode: tuple) -> str:
    kind, param = mode
    return f"{kind}:{param[0]}" if isinstance(param, tuple) else kind


# --- properties --------------------------------------------------------------------------


@settings(max_examples=200, deadline=None)
@given(st.sampled_from(NAMES), st.sampled_from(VERSIONS), pypi_json_modes)
def test_no_crash_on_external_failure(name, version, json_mode):
    """Feature: postmortem, Property 14: recover_metadata returns Unknown with a reason, never raises.

    **Validates: Requirements 2.7, 2.9, 2.10**
    """
    event(f"pypi mode: {_mode_label(json_mode)}")
    [req] = validate_manifest(f"{name}=={version}\n").requirements
    calls: list[str] = []
    result = _run(lambda c, cache: recover_metadata(req, cache, c), make_handler(json_mode=json_mode, calls=calls))

    assert result.is_unknown
    assert isinstance(result.unknown_reason, str) and result.unknown_reason
    assert _pypi_reason_ok(json_mode, result.unknown_reason), (json_mode, result.unknown_reason)
    assert result.dependencies == []
    assert result.evidence.source == EvidenceSource.UNKNOWN
    assert result.package_name == req.canonical_name and result.version == version
    _check_no_forbidden_download(json_mode, calls)


@settings(max_examples=200, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(NAMES), st.sampled_from(VERSIONS)), min_size=1, max_size=4, unique=True),
       osv_modes)
def test_no_crash_on_external_failure_osv(packages, osv_mode):
    """Feature: postmortem, Property 14: query_vulnerabilities marks every package Unknown
    with a reason when OSV fails, and never raises.

    **Validates: Requirements 2.8, 2.10**
    """
    event(f"osv mode: {osv_mode[0]}/{_mode_label(osv_mode[1])}")
    result = _run(lambda c, cache: query_vulnerabilities(packages, cache, c), make_handler(osv_mode=osv_mode))

    assert isinstance(result, OSVResult)
    assert list(result.per_package) == packages
    expected = _osv_reason(osv_mode)
    for key, pv in result.per_package.items():
        assert pv.is_unknown, (key, pv)
        assert pv.unknown_reason and pv.label.startswith("Vulnerability status unknown: ")
        assert pv.findings == [] and pv.advisories == []
        assert pv.evidence.source == EvidenceSource.UNKNOWN
        if osv_mode[0] == "batch":
            assert pv.unknown_reason == expected, (osv_mode, pv.unknown_reason)
        else:
            assert pv.unknown_reason.startswith(f"{expected} while fetching OSV record(s) GHSA-p14-"), pv.unknown_reason


@st.composite
def manifests(draw):
    names = draw(st.lists(st.sampled_from(NAMES), min_size=1, max_size=4, unique=True))
    lines = []
    for name in names:
        if draw(st.booleans()):
            lines.append(f"{name}=={draw(st.sampled_from(VERSIONS))}")
        else:
            lines.append(f"{name}{draw(st.sampled_from(UNPINNED_SPECS))}")
    return "\n".join(lines) + "\n"


def _assert_all_roots_unknown(graph: DeclaredGraph, roots: list[ParsedRequirement]) -> None:
    assert {n.id for n in graph.nodes()} == {r.canonical_name for r in roots}
    for node in graph.nodes():
        assert node.status == NodeStatus.UNKNOWN, node
        assert isinstance(node.unknown_reason, str) and node.unknown_reason, node


@settings(max_examples=100, deadline=None)
@given(manifests(), pypi_json_modes, simple_modes)
def test_no_crash_on_external_failure_graph_build(text, json_mode, simple_mode):
    """Feature: postmortem, Property 14: the async graph build (metadata and release lists
    on one client) returns a graph whose failed nodes are Unknown with a reason.

    **Validates: Requirements 2.7, 2.9, 2.10**
    """
    event(f"pypi mode: {_mode_label(json_mode)}")
    roots = validate_manifest(text).requirements
    calls: list[str] = []
    graph = _run(lambda c, cache: build_declared_graph_async(roots, cache, c),
                 make_handler(json_mode=json_mode, simple_mode=simple_mode, calls=calls))

    assert isinstance(graph, DeclaredGraph)
    _assert_all_roots_unknown(graph, roots)
    for root in roots:
        node = graph.node(root.canonical_name)
        if root.pinned:
            assert _pypi_reason_ok(json_mode, node.unknown_reason), (json_mode, node.unknown_reason)
        else:
            assert node.unknown_reason.startswith("Versions unavailable: "), node.unknown_reason
    _check_no_forbidden_download(json_mode, calls)


@settings(max_examples=100, deadline=None)
@given(manifests(), pypi_json_modes, simple_modes, osv_modes)
def test_no_crash_on_external_failure_analyse(text, json_mode, simple_mode, osv_mode):
    """Feature: postmortem, Property 14: app.main.analyse returns an Analysis when PyPI and
    OSV fail; every organ is Unknown with a reason, none is healthy, and pinned organs
    carry an Unknown OSV outcome.

    **Validates: Requirements 2.7, 2.8, 2.9, 2.10**
    """
    validation = validate_manifest(text)
    analysis = _run(lambda c, cache: analyse(validation, cache, c),
                    make_handler(json_mode=json_mode, simple_mode=simple_mode, osv_mode=osv_mode))

    assert isinstance(analysis, Analysis)
    _assert_all_roots_unknown(analysis.graph, validation.requirements)
    assert analysis.conflicts == []
    for root in validation.requirements:
        pv = analysis.osv[root.canonical_name]
        if root.pinned:
            assert pv is not None and pv.is_unknown and pv.unknown_reason, (root, pv)
        else:
            assert pv is None  # no Assumed version could be chosen: OSV not queried (R2.6)

    payload = graph_json(Patient(id="p14", validation=validation, analysis=analysis))
    assert payload["nodes"] and all(n["status"] == "unknown" for n in payload["nodes"])


# --- one retry (R2.14) ---------------------------------------------------------------------

_transient_once = _evenly(
    st.tuples(st.just("connect"), st.sampled_from(["ConnectError", "ReadError", "RemoteProtocolError"])),
    st.tuples(st.just("timeout"), st.sampled_from(["ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"])),
    _http_5xx,
)
SERVICES = ["pypi-json", "wheel", "simple", "osv-batch", "osv-detail"]


def _service_of(request: httpx.Request) -> str:
    host, path = request.url.host, request.url.path
    if host == "api.osv.dev":
        return "osv-batch" if path == "/v1/querybatch" else "osv-detail"
    if host == "pypi.org":
        return "simple" if path.startswith("/simple/") else "pypi-json"
    return "wheel"


def _healthy_handler(service: str, mode: tuple, calls: list[str]):
    """Every service answers well, except the first call to `service`, which fails with `mode`."""

    def handler(request: httpx.Request) -> httpx.Response:
        hit = _service_of(request)
        calls.append(hit)
        if hit == service and calls.count(hit) == 1:
            return _respond(mode, request)
        if hit == "osv-batch":
            n = len(json.loads(request.content)["queries"])
            return httpx.Response(200, json={"results": [{"vulns": [{"id": "GHSA-p14-0", "modified":
                                                                     "2024-01-01T00:00:00Z"}]}] * n})
        if hit == "osv-detail":
            return httpx.Response(200, json={"id": "GHSA-p14-0", "database_specific": {"severity": "LOW"}})
        if hit == "simple":
            return httpx.Response(200, json={"files": [{"filename": "alpha-1.0-py3-none-any.whl"}]})
        if hit == "pypi-json":
            name, version = request.url.path.split("/")[2:4]
            release = _release(name, version, ("ok", None))
            if service != "wheel":
                release["info"]["requires_dist"] = ["six"]
            return httpx.Response(200, json=release)
        return httpx.Response(200, content=_good_wheel("six"))

    return handler


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(SERVICES), _transient_once)
def test_one_transient_failure_is_retried(service, mode):
    """Feature: postmortem, Property 14 (R2.14 extension): a timeout, connection error or
    HTTP 5xx followed by a good answer is retried once and gives a valid result, not Unknown.

    **Validates: Requirements 2.14, 2.10**
    """
    from app.surgery.versions import fetch_versions

    event(f"{service}: {mode[0]}")
    calls: list[str] = []
    handler = _healthy_handler(service, mode, calls)
    if service in ("pypi-json", "wheel"):
        [req] = validate_manifest("alpha==1.0\n").requirements
        result = _run(lambda c, cache: recover_metadata(req, cache, c), handler)
        assert not result.is_unknown, result.unknown_reason
        assert [d.target for d in result.dependencies] == ["six"]
        expected = EvidenceSource.WHEEL_METADATA if service == "wheel" else EvidenceSource.PYPI_JSON
        assert result.evidence.source == expected
    elif service == "simple":
        index = _run(lambda c, cache: fetch_versions("alpha", cache, c), handler)
        assert [str(v) for v in index.releases] == ["1.0"]
    else:
        result = _run(lambda c, cache: query_vulnerabilities([("alpha", "1.0")], cache, c), handler)
        pv = result.per_package[("alpha", "1.0")]
        assert not pv.is_unknown and pv.dedup_count == 1, pv.unknown_reason
    assert calls.count(service) == 2
