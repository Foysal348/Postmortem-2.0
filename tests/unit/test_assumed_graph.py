"""
Assumed-latest expansion of the declared graph (task 17.4; R1.6, R2.6, R10.1, R10.3-R10.5).

No live network. Graph tests inject fake release lists and fake metadata into
app.graph.expand_declared_graph; requirement strings are parsed by the real
app.metadata._parse_requires_dist. The analyse() tests serve PyPI's Simple API,
the versioned release JSON and OSV through an httpx.MockTransport.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest
from packaging.version import Version

from app.assumed import MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES, reason_no_choice
from app.cache import Cache
from app.graph import (
    COUNT_CAP_REASON,
    DEPTH_CAP_REASON,
    detect_conflicts,
    expand_declared_graph,
    force_remove,
)
from app.main import Patient, analyse, graph_json
from app.metadata import _parse_requires_dist
from app.models import Evidence, EvidenceSource, MetadataResult, NodeStatus, PackageNode, ParsedRequirement
from app.surgery.versions import ReleaseInfo, VersionIndex, VersionsUnavailable
from app.validate import validate_manifest

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def req(name: str, spec: str = "") -> ParsedRequirement:
    pinned = spec.startswith("==")
    return ParsedRequirement(canonical_name=name, specifier=spec, pinned=pinned, raw_line=f"{name}{spec}", line_number=1)


class FakePyPI:
    """Release lists and Requires-Dist per (name, version); records every lookup."""

    def __init__(self, releases: dict[str, list[str]], deps: dict[tuple[str, str], list[str]] | None = None,
                 broken_metadata: set[tuple[str, str]] = frozenset()):
        self.releases = releases
        self.deps = deps or {}
        self.broken = broken_metadata
        self.version_calls: list[str] = []
        self.metadata_calls: list[str] = []

    async def versions(self, name: str) -> VersionIndex:
        self.version_calls.append(name)
        if name not in self.releases:
            raise VersionsUnavailable("not found on PyPI")
        rel = {Version(v): ReleaseInfo(version=Version(v), target_wheel=True, has_wheel=True, yanked=False)
               for v in self.releases[name]}
        return VersionIndex(package=name, releases=rel, url=f"https://pypi.org/simple/{name}/", fetched_at=NOW)

    async def metadata(self, r: ParsedRequirement) -> MetadataResult:
        version = r.specifier.removeprefix("==")
        self.metadata_calls.append(f"{r.canonical_name}=={version}")
        url = f"https://pypi.org/pypi/{r.canonical_name}/{version}/json"
        if (r.canonical_name, version) in self.broken:
            return MetadataResult(package_name=r.canonical_name, version=version,
                                  evidence=Evidence(source=EvidenceSource.UNKNOWN, url=url, fetched_at=NOW),
                                  error="No wheel found on PyPI")
        lines = self.deps.get((r.canonical_name, version), [])
        return MetadataResult(
            package_name=r.canonical_name, version=version,
            dependencies=_parse_requires_dist(lines, r.canonical_name, EvidenceSource.PYPI_JSON, url, NOW),
            evidence=Evidence(source=EvidenceSource.PYPI_JSON, url=url, fetched_at=NOW),
        )

    async def build(self, roots: list[ParsedRequirement]):
        return await expand_declared_graph(roots, self.metadata, self.versions)


# --- expansion ---------------------------------------------------------------------


async def test_unpinned_root_gets_assumed_version_and_children():
    pypi = FakePyPI({"flask": ["1.0", "2.0", "3.0", "4.0rc1"], "werkzeug": ["2.0", "3.0", "3.1"]},
                    {("flask", "3.0"): ["Werkzeug>=3.0", "pytest; extra == 'test'"]})
    dg = await pypi.build([req("flask", ">=2")])

    flask, werkzeug = dg.node("flask"), dg.node("werkzeug")
    assert flask.assumed_version == Version("3.0")  # pre-release skipped (R10.1)
    assert (flask.version_source, flask.assumed_spec, flask.pinned, flask.pinned_version) == ("assumed-latest", ">=2", False, None)
    assert flask.version_evidence.url == "https://pypi.org/simple/flask/"
    assert flask.version_evidence.fetched_at == NOW
    assert flask.status == NodeStatus.UNPINNED_OK
    assert werkzeug.assumed_version == Version("3.1") and werkzeug.assumed_spec == ">=3.0"
    assert werkzeug.status == NodeStatus.UNPINNED_OK and not werkzeug.is_root
    assert "pytest" not in dg.graph  # extras are not followed
    assert dg.depths == {"flask": 0, "werkzeug": 1}
    assert [e.evidence.source for e in dg.edges()] == [EvidenceSource.PYPI_JSON]


async def test_manifest_pin_wins_over_assumption():
    pypi = FakePyPI({"requests": ["2.19.0", "2.20.0"], "urllib3": ["1.23", "1.24.1", "2.0"]},
                    {("requests", "2.20.0"): ["urllib3<1.24,>=1.21.1"], ("urllib3", "1.24.1"): []})
    dg = await pypi.build([req("requests", "<2.21"), req("urllib3", "==1.24.1")])

    urllib3 = dg.node("urllib3")
    assert urllib3.version_source == "pinned" and urllib3.pinned_version == Version("1.24.1")
    assert urllib3.status == NodeStatus.HEALTHY
    assert "urllib3" not in pypi.version_calls  # no assumption for a pinned manifest line
    [conflict] = detect_conflicts(dg)
    # R4.3: urllib3 stays pinned, but the specifier was read from requests at its
    # Assumed version 2.20.0, so the conflict is labelled assumed on the requirer side.
    assert (conflict.requirer, conflict.required, conflict.assumed_side) == ("requests", "urllib3", "requirer")
    assert conflict.assumed is True and conflict.requirer_version == Version("2.20.0")


async def test_transitive_dependency_not_in_manifest_is_assumed_with_all_parent_specifiers():
    pypi = FakePyPI({"c": ["1.0", "1.5", "2.5"]},
                    {("a", "1.0"): ["c>=1.0"], ("b", "1.0"): ["c<2"]})
    dg = await pypi.build([req("a", "==1.0"), req("b", "==1.0")])

    c = dg.node("c")
    assert c.assumed_version == Version("1.5")
    assert c.assumed_spec == ">=1.0, <2"
    assert pypi.version_calls == ["c"]  # chosen once for both parents
    assert detect_conflicts(dg) == []


async def test_conflict_on_assumed_target_is_labelled_assumed():
    pypi = FakePyPI({"c": ["1.5", "2.5"]}, {("a", "1.0"): ["c<2"], ("b", "1.0"): ["c>=2"]})
    dg = await pypi.build([req("a", "==1.0"), req("b", "==1.0")])

    assert dg.node("c").assumed_version == Version("1.5")  # first specifier wins when they disagree
    [conflict] = detect_conflicts(dg)
    assert (conflict.requirer, conflict.required, conflict.specifier) == ("b", "c", ">=2")
    assert conflict.pinned_version == Version("1.5") and conflict.assumed is True


async def test_chain_deeper_than_three_levels_ends_in_unknown():
    chain = [f"p{i}" for i in range(6)]
    pypi = FakePyPI({n: ["1.0"] for n in chain},
                    {(chain[i], "1.0"): [chain[i + 1]] for i in range(5)})
    dg = await pypi.build([req("p0")])

    for i in range(MAX_ASSUMED_DEPTH + 1):
        assert dg.node(chain[i]).status == NodeStatus.UNPINNED_OK
    beyond = dg.node(chain[MAX_ASSUMED_DEPTH + 1])
    assert beyond.status == NodeStatus.UNKNOWN and beyond.unknown_reason == DEPTH_CAP_REASON
    assert beyond.version_source is None and beyond.assumed_version is None
    assert DEPTH_CAP_REASON == "Not expanded: beyond 3 levels of assumed-latest"
    assert chain[MAX_ASSUMED_DEPTH + 2] not in dg.graph
    assert chain[MAX_ASSUMED_DEPTH + 1] not in pypi.version_calls
    assert dg.depths[chain[MAX_ASSUMED_DEPTH + 1]] == MAX_ASSUMED_DEPTH + 1


async def test_more_than_sixty_assumed_packages_are_capped():
    deps = [f"d{i:02d}" for i in range(MAX_ASSUMED_PACKAGES + 5)]
    releases = {d: ["1.0"] for d in deps[1:]}  # d00 cannot be listed: it does not use a slot
    pypi = FakePyPI(releases, {("hub", "1.0"): deps})
    dg = await pypi.build([req("hub", "==1.0")])

    assumed = [n for n in dg.nodes() if n.version_source == "assumed-latest"]
    assert len(assumed) == MAX_ASSUMED_PACKAGES
    assert dg.node("d00").unknown_reason == "Versions unavailable: not found on PyPI"
    capped = [n.id for n in dg.nodes() if n.unknown_reason == COUNT_CAP_REASON]
    assert capped == deps[MAX_ASSUMED_PACKAGES + 1:]
    assert COUNT_CAP_REASON == "Not expanded: assumed-latest limit of 60 packages reached"
    assert all(n.status == NodeStatus.UNKNOWN and n.version_source is None
               for n in dg.nodes() if n.id in capped)
    assert not set(capped) & set(pypi.version_calls)


async def test_no_eligible_version_is_unknown_with_reason():
    pypi = FakePyPI({"x": ["1.0", "2.0"]})
    dg = await pypi.build([req("x", ">=5")])
    x = dg.node("x")
    assert x.status == NodeStatus.UNKNOWN and x.version_source is None
    assert x.unknown_reason == reason_no_choice("x", [">=5"])
    assert pypi.metadata_calls == []  # R2.6: no version, no metadata


async def test_versions_lookup_failure_is_unknown():
    pypi = FakePyPI({}, {("a", "1.0"): ["ghost>=1"]})
    dg = await pypi.build([req("a", "==1.0"), req("missing")])
    for name in ("ghost", "missing"):
        node = dg.node(name)
        assert node.status == NodeStatus.UNKNOWN
        assert node.unknown_reason == "Versions unavailable: not found on PyPI"


async def test_metadata_failure_on_assumed_version_is_unknown_but_keeps_the_version():
    pypi = FakePyPI({"x": ["1.0"]}, broken_metadata={("x", "1.0")})
    dg = await pypi.build([req("x")])
    x = dg.node("x")
    assert x.status == NodeStatus.UNKNOWN and x.unknown_reason == "No wheel found on PyPI"
    assert x.version_source == "assumed-latest" and x.assumed_version == Version("1.0")
    assert x.assumed_spec == ""  # any version


async def test_force_remove_does_not_treat_unpinned_ok_as_unknown():
    pypi = FakePyPI({"b": ["1.0"]}, {("a", "1.0"): ["b"]})
    dg = await pypi.build([req("a", "==1.0")])
    result = force_remove(dg, "b")
    assert [i.package for i in result.impacted] == ["a"]
    assert result.incomplete is False


# --- re-choice of Assumed versions reached by other packages ---------------------------


async def test_bare_root_is_rechosen_for_its_parents_and_no_conflict_is_drawn():
    # samples/unpinned_30.txt: a bare python-dateutil line first assumes 4.0.0, but
    # celery asks for ==2.9.0.post0 and botocore (under boto3) for <3.0.0,>=2.1.
    pypi = FakePyPI(
        {"python-dateutil": ["2.8.2", "2.9.0.post0", "4.0.0"], "celery": ["5.5.3"], "boto3": ["1.40.0"],
         "botocore": ["1.40.0"], "six": ["1.17.0"]},
        {("celery", "5.5.3"): ["python-dateutil==2.9.0.post0"],
         ("boto3", "1.40.0"): ["botocore<1.41,>=1.40"],
         ("botocore", "1.40.0"): ["python-dateutil<3.0.0,>=2.1"],
         ("python-dateutil", "2.9.0.post0"): ["six>=1.5"]},
    )
    dg = await pypi.build([req("python-dateutil"), req("celery", "~=5.3"), req("boto3", ">=1.34")])

    dateutil = dg.node("python-dateutil")
    assert dateutil.assumed_version == Version("2.9.0.post0")
    assert dateutil.version_source == "assumed-latest" and dateutil.status == NodeStatus.UNPINNED_OK
    assert dateutil.assumed_spec == "==2.9.0.post0, <3.0.0,>=2.1"  # every specifier it satisfies
    assert detect_conflicts(dg) == []
    assert dg.graph.has_edge("python-dateutil", "six") and dg.depths["six"] == 1  # new version's child
    assert pypi.metadata_calls.count("python-dateutil==2.9.0.post0") == 1
    assert pypi.version_calls.count("python-dateutil") == 1  # memoized across the rebuild


async def test_no_release_satisfies_all_keeps_first_choice_and_the_assumed_conflict():
    pypi = FakePyPI({"x": ["1.0", "2.0"]}, {("p", "1.0"): ["x>=2"]})
    dg = await pypi.build([req("x", "<2"), req("p", "==1.0")])

    x = dg.node("x")
    assert x.assumed_version == Version("1.0") and x.assumed_spec == "<2"
    [conflict] = detect_conflicts(dg)
    assert (conflict.requirer, conflict.required, conflict.specifier) == ("p", "x", ">=2")
    assert conflict.pinned_version == Version("1.0") and conflict.assumed is True


async def test_rechoice_rebuilds_children_of_the_new_version():
    pypi = FakePyPI(
        {"x": ["1.0", "2.0"], "old-child": ["1.0"], "new-child": ["1.0"], "shared": ["1.0"]},
        {("p", "1.0"): ["x<2"], ("q", "1.0"): ["shared"],
         ("x", "2.0"): ["old-child", "shared"], ("x", "1.0"): ["new-child"]},
    )
    dg = await pypi.build([req("x"), req("p", "==1.0"), req("q", "==1.0")])

    assert dg.node("x").assumed_version == Version("1.0")
    assert "old-child" not in dg.graph  # existed only through x 2.0
    assert not dg.graph.has_edge("x", "shared")
    assert dg.graph.has_edge("q", "shared") and dg.depths["shared"] == 1  # still reached through q
    assert dg.graph.has_edge("x", "new-child") and dg.node("new-child").status == NodeStatus.UNPINNED_OK
    assert detect_conflicts(dg) == []
    assert set(dg.graph) == {"x", "p", "q", "new-child", "shared"}


async def test_rechoice_stops_after_two_rounds_when_choices_would_oscillate():
    # a 2.0 wants b<2, b 2.0 wants a<2; a 1.0 wants b>=2, b 1.0 wants a>=2.
    pypi = FakePyPI(
        {"a": ["1.0", "2.0"], "b": ["1.0", "2.0"]},
        {("a", "2.0"): ["b<2"], ("b", "2.0"): ["a<2"], ("a", "1.0"): ["b>=2"], ("b", "1.0"): ["a>=2"]},
    )
    roots_reported: list[list[tuple[str, str]]] = []

    def on_level(pairs):
        if {name for name, _ in pairs} == {"a", "b"}:
            roots_reported.append(pairs)

    dg = await expand_declared_graph([req("a"), req("b")], pypi.metadata, pypi.versions, on_assumed_versions=on_level)

    # First build, then 2 re-choice rounds: 2.0/2.0 -> 1.0/1.0 -> 2.0/2.0, then stop.
    assert [sorted(p) for p in roots_reported] == [
        [("a", "2.0"), ("b", "2.0")], [("a", "1.0"), ("b", "1.0")], [("a", "2.0"), ("b", "2.0")],
    ]
    assert dg.node("a").assumed_version == dg.node("b").assumed_version == Version("2.0")
    conflicts = detect_conflicts(dg)
    assert sorted((c.requirer, c.required) for c in conflicts) == [("a", "b"), ("b", "a")]
    assert all(c.assumed for c in conflicts)


async def test_pinned_node_is_never_rechosen():
    pypi = FakePyPI({"x": ["1.0", "2.0"]}, {("p", "1.0"): ["x<2"], ("x", "2.0"): []})
    dg = await pypi.build([req("x", "==2.0"), req("p", "==1.0")])
    assert dg.node("x").pinned_version == Version("2.0") and "x" not in pypi.version_calls
    [conflict] = detect_conflicts(dg)
    assert conflict.assumed is False


async def test_on_assumed_versions_reports_each_level_once_chosen():
    pypi = FakePyPI({"flask": ["3.0"], "werkzeug": ["3.1"]}, {("flask", "3.0"): ["werkzeug>=3.0"]})
    levels: list[list[tuple[str, str]]] = []
    await expand_declared_graph([req("flask"), req("pin", "==1.0")], pypi.metadata, pypi.versions,
                                on_assumed_versions=levels.append)
    assert levels == [[("flask", "3.0")], [("werkzeug", "3.1")]]  # pins are not reported


# --- model rule: Assumed is never healthy -----------------------------------------


def test_assumed_node_can_never_be_healthy():
    fields = dict(id="x", canonical_name="x", requested_spec="", pinned=False, is_root=True,
                  version_source="assumed-latest", assumed_version="1.0")
    with pytest.raises(ValueError):
        PackageNode(status=NodeStatus.HEALTHY, **fields)
    node = PackageNode(status=NodeStatus.UNPINNED_OK, **fields)
    with pytest.raises(ValueError):
        node.status = NodeStatus.HEALTHY
    assert node.status == NodeStatus.UNPINNED_OK


# --- analyse(): second OSV batch, statuses, payload -----------------------------------

FILES = "https://files.pythonhosted.org/packages"
SIMPLE = {
    "pkga": ["1.0", "2.0"],
    "pkgb": ["1.0", "1.1"],
    "pkgd": ["1.0", "2.0"],
}
RELEASE_JSON = {
    ("pkga", "1.0"): ["pkgc; extra == 'x'"],
    ("pkga", "2.0"): ["pkgb>=1.0", "pkgc; extra == 'x'"],
    ("pkgb", "1.0"): ["pkgc; extra == 'x'"],
    ("pkgb", "1.1"): ["pkgc; extra == 'x'"],
    ("pkgd", "1.0"): ["pkgb>=1.1"],
}
OSV_IDS = {("pkga", "2.0"): ["GHSA-aaaa-bbbb-cccc"]}


def _handler(calls: list[str], osv_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url}")
        host, path = request.url.host, request.url.path
        if host == "pypi.org" and path.startswith("/simple/"):
            name = path.split("/")[2]
            if name not in SIMPLE:
                return httpx.Response(404)
            files = [{"filename": f"{name}-{v}-py3-none-any.whl", "url": f"{FILES}/{name}-{v}-py3-none-any.whl",
                      "hashes": {}, "requires-python": None, "yanked": False} for v in SIMPLE[name]]
            return httpx.Response(200, json={"meta": {"api-version": "1.1"}, "name": name, "files": files})
        if host == "pypi.org" and path.startswith("/pypi/"):
            _, _, name, version, _ = path.split("/")
            if (name, version) not in RELEASE_JSON:
                return httpx.Response(404)
            return httpx.Response(200, json={"info": {"name": name, "version": version,
                                                      "requires_dist": RELEASE_JSON[(name, version)]}, "urls": []})
        if host == "api.osv.dev":
            if osv_status != 200:
                return httpx.Response(osv_status)
            if path == "/v1/querybatch":
                queries = json.loads(request.content)["queries"]
                results = []
                for q in queries:
                    ids = OSV_IDS.get((q["package"]["name"], q["version"]), [])
                    results.append({"vulns": [{"id": i, "modified": "2026-01-01T00:00:00Z"} for i in ids]} if ids else {})
                return httpx.Response(200, json={"results": results})
            if path == "/v1/vulns/GHSA-aaaa-bbbb-cccc":
                return httpx.Response(200, json={"id": "GHSA-aaaa-bbbb-cccc", "modified": "2026-01-01T00:00:00Z",
                                                 "aliases": [], "database_specific": {"severity": "HIGH"}})
        return httpx.Response(404)

    return handler


async def _analyse(text: str, osv_status: int = 200):
    calls: list[str] = []
    validation = validate_manifest(text)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler(calls, osv_status))) as client:
        analysis = await analyse(validation, Cache(":memory:"), client)
    return Patient(id="p", validation=validation, text=text, analysis=analysis), calls


async def test_assumed_nodes_get_osv_and_status_never_healthy():
    patient, calls = await _analyse("pkga\n")
    graph = patient.analysis.graph

    assert graph.node("pkga").status == NodeStatus.VULNERABLE  # known finding on the assumed 2.0
    assert graph.node("pkgb").status == NodeStatus.UNPINNED_OK  # no finding: best case, not healthy
    assert all(n.status != NodeStatus.HEALTHY for n in graph.nodes())
    # No pins: one assumed batch per level (pkga at depth 0, pkgb at depth 1), each
    # started as soon as its level is chosen (R10.6).
    batches = [c for c in calls if "/v1/querybatch" in c]
    assert len(batches) == 2
    assert calls.index(batches[0]) < calls.index("GET https://pypi.org/pypi/pkgb/1.1/json")
    assert patient.analysis.osv["pkgb"].version == "1.1"


async def test_osv_failure_on_assumed_node_is_unknown():
    patient, _ = await _analyse("pkga\n", osv_status=503)
    for node in patient.analysis.graph.nodes():
        assert node.status == NodeStatus.UNKNOWN
        assert node.unknown_reason.startswith("Vulnerability status unknown: ")


async def test_graph_json_carries_assumed_fields():
    payload = graph_json((await _analyse("pkga\n"))[0])
    nodes = {n["id"]: n for n in payload["nodes"]}

    b = nodes["pkgb"]
    assert (b["version"], b["pinned_version"], b["pinned"]) == ("1.1", None, False)
    assert (b["version_source"], b["assumed_spec"], b["status"]) == ("assumed-latest", ">=1.0", "unpinned-ok")
    assert b["version_evidence"]["url"] == "https://pypi.org/simple/pkgb/"
    assert b["version_evidence"]["source"] == "pypi-json"
    assert nodes["pkga"]["assumed_spec"] == "" and nodes["pkga"]["vulnerable"] is True
    assert payload["vulnerabilities"]["pkgb"]["version"] == "1.1"
    assert payload["summary"]["status_counts"]["unpinned-ok"] == 1
    assert payload["unknowns"] == []
    assert payload["conflicts"] == []


async def test_graph_json_pinned_fields_and_assumed_conflict():
    # pkgd<2 -> assumed 1.0, which requires pkgb>=1.1; the line pkgb<1.1 -> assumed 1.0.
    patient, calls = await _analyse("pkgd<2\npkgb<1.1\npkga==1.0\n")
    payload = graph_json(patient)
    nodes = {n["id"]: n for n in payload["nodes"]}

    a = nodes["pkga"]
    assert (a["version_source"], a["version_evidence"], a["version"], a["pinned_version"]) == ("pinned", None, "1.0", "1.0")
    assert a["status"] == "healthy"
    [conflict] = payload["conflicts"]
    assert (conflict["requirer"], conflict["required"], conflict["pinned_version"]) == ("pkgd", "pkgb", "1.0")
    assert conflict["assumed"] is True
    assert nodes["pkgb"]["status"] == nodes["pkgd"]["status"] == "conflict"
    assert sum("/v1/querybatch" in c for c in calls) == 2  # pins alongside, assumed afterwards
