"""
Property test P15 for the Assumed-latest status pipeline (R10.4).

Feature: postmortem, Property 15: An organ with an Assumed version never receives the "healthy" status.

The full GET pipeline of `app.main.analyse` runs on random patients: Assumed-latest
expansion -> first OSV batch (manifest pins) -> second OSV batch (Assumed versions)
-> detect_conflicts -> mark_conflicts -> OSV status (`_apply_osv_status`). No network:
- `app.main.build_declared_graph_async` is patched with a wrapper that calls the real
  function with injected fake metadata and release-list lookups (so the real
  `expand_declared_graph` runs);
- `app.main.query_vulnerabilities` is patched with a fake that builds real
  `PackageVulns` records (real `build_advisory` / `dedup_advisories` / `found_label`)
  from random outcomes per (name, version): no record, findings with random
  severities, OSV unknown, or no entry at all.
`analyse` itself, `graph_json` and every status rule are the real code.

**Validates: Requirements 10.4**
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import patch

import pytest
from hypothesis import event, given, settings, strategies as st
from packaging.version import Version

import app.main as main_mod
from app.main import Patient, analyse, graph_json
from app.metadata import _parse_requires_dist
from app.models import (
    Evidence,
    EvidenceSource,
    MetadataResult,
    NodeStatus,
    OSVResult,
    PackageNode,
    PackageVulns,
    ParsedRequirement,
    ValidationResult,
)
from app.osv import OSV_QUERYBATCH_URL, _unknown, build_advisory, dedup_advisories, found_label
from app.surgery.versions import ReleaseInfo, VersionIndex, VersionsUnavailable

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

POOL = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]
VERSIONS = ["0.9", "1.0", "1.1", "2.0", "2.1rc1", "3.0"]
SPECS = ["", ">=1.0", "<2", ">=2.0", "==1.1", "!=2.0", "<1.0", "~=2.0", ">=2.1rc1", ">=0.9,<3"]
MARKERS = ["", "", "", "; extra == 'x'", "; sys_platform == 'win32'", "; python_version >= '3.8'"]
SEVERITIES = ["LOW", "MODERATE", "HIGH", "CRITICAL", None]  # None: record with no severity
OSV_REASONS = ["OSV timeout", "OSV unreachable", "OSV answered HTTP 503"]

ASSUMED_ALLOWED = {NodeStatus.UNPINNED_OK, NodeStatus.CONFLICT, NodeStatus.VULNERABLE, NodeStatus.UNKNOWN}
ASSUMED_ALLOWED_JSON = {s.value for s in ASSUMED_ALLOWED}


def _req(name: str, spec: str, line: int) -> ParsedRequirement:
    return ParsedRequirement(
        canonical_name=name, extras=[], specifier=spec, marker=None,
        pinned=spec.startswith("==") and "," not in spec, raw_line=f"{name}{spec}", line_number=line,
    )


# --- generators -------------------------------------------------------------------

def _weighted(*pairs):
    """Pick one strategy by integer weight (keeps failures present but not dominant)."""
    total = sum(w for w, _ in pairs)

    def pick(i: int):
        for w, strategy in pairs:
            if i < w:
                return strategy
            i -= w
        raise AssertionError("unreachable")

    return st.integers(min_value=0, max_value=total - 1).flatmap(pick)


_mostly_true = st.integers(min_value=0, max_value=4).map(lambda i: i != 0)
_mostly_false = st.integers(min_value=0, max_value=4).map(lambda i: i == 0)
_releases = _weighted(
    (1, st.just("versions-unavailable")),
    (1, st.just("versions-raise")),
    (8, st.dictionaries(
        st.sampled_from(VERSIONS),
        st.tuples(_mostly_true, _mostly_false),  # (target_wheel, yanked)
        min_size=1, max_size=len(VERSIONS),
    )),
)
_dep_line = st.builds(lambda t, s, m: f"{t}{s}{m}", st.sampled_from(POOL), st.sampled_from(SPECS), st.sampled_from(MARKERS))
_metadata = _weighted(
    (1, st.just("metadata-error")),
    (1, st.just("metadata-raise")),
    (8, st.lists(_dep_line, max_size=4)),
)
_osv = _weighted(
    (4, st.just("none")),
    (3, st.lists(st.sampled_from(SEVERITIES), min_size=1, max_size=3)),  # findings
    (2, st.just("unknown")),
    (1, st.just("missing")),
)


@st.composite
def patients(draw):
    names = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=5, unique=True))
    roots = []
    for i, name in enumerate(names, start=1):
        if draw(st.booleans()):
            roots.append(_req(name, f"=={draw(st.sampled_from(VERSIONS))}", i))
        else:
            roots.append(_req(name, draw(st.sampled_from(SPECS)), i))
    releases = {n: draw(_releases) for n in POOL}
    metadata = {(n, v): draw(_metadata) for n in POOL for v in VERSIONS}
    osv = {(n, v): draw(_osv) for n in POOL for v in VERSIONS}
    return roots, releases, metadata, osv


# --- fakes ------------------------------------------------------------------------


def _fakes(releases, metadata, osv):
    async def versions_lookup(name: str) -> VersionIndex:
        outcome = releases.get(name, "versions-unavailable")
        if outcome == "versions-unavailable":
            raise VersionsUnavailable("not found on PyPI")
        if outcome == "versions-raise":
            raise RuntimeError("fake release list failure")
        rel = {
            Version(v): ReleaseInfo(version=Version(v), target_wheel=tw, has_wheel=True, yanked=y)
            for v, (tw, y) in outcome.items()
        }
        return VersionIndex(package=name, releases=rel, url=f"https://pypi.org/simple/{name}/", fetched_at=NOW)

    async def metadata_lookup(r: ParsedRequirement) -> MetadataResult:
        version = r.specifier.removeprefix("==")
        url = f"https://pypi.org/pypi/{r.canonical_name}/{version}/json"
        outcome = metadata.get((r.canonical_name, version), "metadata-error")
        if outcome == "metadata-raise":
            raise RuntimeError("fake metadata failure")
        if outcome == "metadata-error":
            return MetadataResult(package_name=r.canonical_name, version=version,
                                  evidence=Evidence(source=EvidenceSource.UNKNOWN, url=url, fetched_at=NOW),
                                  error="No wheel found on PyPI")
        return MetadataResult(
            package_name=r.canonical_name, version=version,
            dependencies=_parse_requires_dist(outcome, r.canonical_name, EvidenceSource.PYPI_JSON, url, NOW),
            evidence=Evidence(source=EvidenceSource.PYPI_JSON, url=url, fetched_at=NOW),
        )

    async def query_vulnerabilities(packages, cache, http_client=None) -> OSVResult:
        per: dict[tuple[str, str], PackageVulns] = {}
        for name, version in dict.fromkeys(packages):
            outcome = osv.get((name, version), "none")
            if outcome == "missing":
                continue
            if outcome == "unknown":
                per[(name, version)] = _unknown(name, version, OSV_REASONS[len(name) % 3], OSV_QUERYBATCH_URL, NOW)
                continue
            severities = [] if outcome == "none" else outcome
            advisories = []
            for i, sev in enumerate(severities):
                record = {"id": f"GHSA-{name}-{i}", "modified": "2026-01-01T00:00:00Z"}
                if sev is not None:
                    record["database_specific"] = {"severity": sev}
                advisories.append(build_advisory(record["id"], record, NOW))
            findings = dedup_advisories(advisories)
            per[(name, version)] = PackageVulns(
                package_name=name, version=version, raw_count=len(advisories), dedup_count=len(findings),
                advisories=advisories, findings=findings, unknown_reason=None,
                label=found_label(len(advisories), len(findings)),
                evidence=Evidence(source=EvidenceSource.OSV, url=OSV_QUERYBATCH_URL, fetched_at=NOW),
            )
        return OSVResult(per_package=per)

    return versions_lookup, metadata_lookup, query_vulnerabilities


def _run_analyse(roots, releases, metadata, osv):
    versions_lookup, metadata_lookup, fake_osv = _fakes(releases, metadata, osv)
    real_build = main_mod.build_declared_graph_async

    async def build(requirements, cache=None, client=None, *args, **kwargs):
        return await real_build(requirements, cache, client,
                                metadata_lookup=metadata_lookup, versions_lookup=versions_lookup)

    validation = ValidationResult(requirements=roots)
    with patch.object(main_mod, "build_declared_graph_async", build), \
            patch.object(main_mod, "query_vulnerabilities", fake_osv):
        analysis = asyncio.run(analyse(validation, None, None))
    return Patient(id="p15", validation=validation, analysis=analysis)


def _expected_assumed_status(node: PackageNode, analysis, osv) -> NodeStatus:
    """Oracle for an Assumed node, following the documented analyse() rules."""
    if analysis.metadata_status[node.id]["status"] == "unknown":
        return NodeStatus.UNKNOWN
    if any(node.id in (c.requirer, c.required) for c in analysis.conflicts):
        return NodeStatus.CONFLICT
    outcome = osv[(node.id, str(node.assumed_version))]
    if outcome in ("unknown", "missing"):
        return NodeStatus.UNKNOWN
    if outcome == "none":
        return NodeStatus.UNPINNED_OK
    return NodeStatus.VULNERABLE


# --- properties ---------------------------------------------------------------------


@settings(max_examples=150, deadline=None)
@given(patients())
def test_p15_assumed_organ_never_healthy_through_analyse(case):
    """Feature: postmortem, Property 15: no Assumed organ is healthy after the full status pipeline.

    **Validates: Requirements 10.4**
    """
    roots, releases, metadata, osv = case
    patient = _run_analyse(roots, releases, metadata, osv)
    analysis = patient.analysis

    assumed = [n for n in analysis.graph.nodes() if n.version_source == "assumed-latest"]
    for status in sorted({n.status.value for n in assumed}):
        event(f"assumed status seen: {status}")
    for node in assumed:
        assert node.assumed_version is not None and node.pinned_version is None
        assert node.status != NodeStatus.HEALTHY, node
        assert node.status in ASSUMED_ALLOWED, node
        assert node.status == _expected_assumed_status(node, analysis, osv), node
        if node.status == NodeStatus.UNKNOWN:
            assert node.unknown_reason

    payload = graph_json(patient)
    by_id = {n["id"]: n for n in payload["nodes"]}
    for node in assumed:
        view = by_id[node.id]
        assert view["version_source"] == "assumed-latest"
        assert view["status"] != "healthy"
        assert view["status"] in ASSUMED_ALLOWED_JSON
    # Every healthy organ in the payload is a manifest pin, never an assumption.
    for view in payload["nodes"]:
        if view["status"] == "healthy":
            assert view["version_source"] == "pinned" and view["pinned"] is True


# --- model rule ---------------------------------------------------------------------

_text = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)
_other_fields = st.fixed_dictionaries({
    "id": _text,
    "canonical_name": _text,
    "requested_spec": st.sampled_from(SPECS),
    "pinned": st.booleans(),
    "pinned_version": st.one_of(st.none(), st.sampled_from(VERSIONS)),
    "is_root": st.booleans(),
    "unknown_reason": st.one_of(st.none(), _text),
    "assumed_version": st.one_of(st.none(), st.sampled_from(VERSIONS)),
    "assumed_spec": st.one_of(st.none(), st.sampled_from(SPECS)),
})
_non_healthy = st.sampled_from(sorted(ASSUMED_ALLOWED, key=lambda s: s.value))


@settings(max_examples=200, deadline=None)
@given(_other_fields)
def test_p15_constructing_healthy_assumed_node_raises(fields):
    """Feature: postmortem, Property 15: a healthy Assumed PackageNode cannot be constructed.

    **Validates: Requirements 10.4**
    """
    with pytest.raises(ValueError):
        PackageNode(status=NodeStatus.HEALTHY, version_source="assumed-latest", **fields)


@settings(max_examples=200, deadline=None)
@given(_other_fields, _non_healthy)
def test_p15_assigning_healthy_to_assumed_node_raises(fields, start):
    """Feature: postmortem, Property 15: an Assumed PackageNode cannot be mutated to healthy.

    **Validates: Requirements 10.4**
    """
    node = PackageNode(status=start, version_source="assumed-latest", **fields)
    with pytest.raises(ValueError):
        node.status = NodeStatus.HEALTHY
    assert node.status == start


@settings(max_examples=200, deadline=None)
@given(_other_fields, st.sampled_from([None, "pinned"]))
def test_p15_marking_healthy_node_assumed_raises(fields, source: Optional[str]):
    """Feature: postmortem, Property 15: a healthy PackageNode cannot be relabelled as Assumed.

    **Validates: Requirements 10.4**
    """
    # A HEALTHY node carries no unknown_reason (R2.11), so the generated one is dropped here.
    fields = {**fields, "unknown_reason": None}
    node = PackageNode(status=NodeStatus.HEALTHY, version_source=source, **fields)
    with pytest.raises(ValueError):
        node.version_source = "assumed-latest"
    assert node.version_source == source and node.status == NodeStatus.HEALTHY
