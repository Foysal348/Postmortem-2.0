"""
Property test P17 for the Assumed-latest expansion caps (R10.5).

Feature: postmortem, Property 17: Assumed-latest expansion never exceeds 3 transitive levels or 60 Assumed packages; everything beyond is Unknown with a reason.

Random dependency trees (branching 0-6, up to 6 levels, shared children, cycles and
self-loops allowed) are served by fake release-list and metadata lookups injected
into the real `app.graph.expand_declared_graph`. Every package is unpinned, so every
node that gets a version is Assumed.

`expand_declared_graph` reads MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES,
DEPTH_CAP_REASON and COUNT_CAP_REASON as `app.graph` module globals at call time, so
the small-cap tests patch them there (with reason texts matching the patched caps)
to make cap cases common. One test uses the real constants (3 levels, 60 packages).

**Validates: Requirements 10.5**
"""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
from unittest.mock import patch

from hypothesis import event, given, settings, strategies as st
from packaging.version import Version

import app.graph as graph_mod
from app.assumed import MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES
from app.graph import DeclaredGraph, expand_declared_graph
from app.metadata import _parse_requires_dist
from app.models import Evidence, EvidenceSource, MetadataResult, NodeStatus, ParsedRequirement
from app.surgery.versions import ReleaseInfo, VersionIndex, VersionsUnavailable

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
MAX_LEVELS = 6
MAX_BRANCHING = 6
METADATA_FAILURE = "No wheel found on PyPI"
VERSIONS_FAILURE = "Versions unavailable: not found on PyPI"


def _req(name: str, line: int) -> ParsedRequirement:
    return ParsedRequirement(canonical_name=name, extras=[], specifier="", marker=None,
                             pinned=False, raw_line=name, line_number=line)


# --- generators -------------------------------------------------------------------


@st.composite
def trees(draw, max_nodes: int, min_branching: int = 0, reuse_weight: int = 4, failures: bool = False):
    """
    Level-by-level random tree over package names, with shared children and cycles.

    A child is a new package with probability 1 - 1/reuse_weight, else any package
    already created (an ancestor gives a cycle, the parent itself a self-loop).
    Returns (roots, deps, no_versions, broken_metadata).
    """
    n_roots = draw(st.integers(min_value=1, max_value=4))
    roots = [f"r{i}" for i in range(n_roots)]
    names = list(roots)
    deps: dict[str, list[str]] = {}
    frontier = list(roots)
    for _ in range(MAX_LEVELS):
        if not frontier:
            break
        nxt: list[str] = []
        for parent in frontier:
            children: list[str] = []
            for _ in range(draw(st.integers(min_value=min_branching, max_value=MAX_BRANCHING))):
                reuse = draw(st.integers(min_value=0, max_value=reuse_weight - 1)) == 0
                if reuse or len(names) >= max_nodes:
                    child = draw(st.sampled_from(names))
                else:
                    child = f"p{len(names)}"
                    names.append(child)
                    nxt.append(child)
                if child not in children:
                    children.append(child)
            deps[parent] = children
        frontier = nxt
    for name in names:
        deps.setdefault(name, [])
    no_versions: set[str] = set()
    broken: set[str] = set()
    if failures:
        no_versions = set(draw(st.lists(st.sampled_from(names), max_size=4)))
        broken = set(draw(st.lists(st.sampled_from(names), max_size=4)))
    return roots, deps, no_versions, broken


# --- fakes ------------------------------------------------------------------------


class FakePyPI:
    """One eligible release "1.0" per package; Requires-Dist from the tree."""

    def __init__(self, deps, no_versions=frozenset(), broken=frozenset()):
        self.deps, self.no_versions, self.broken = deps, no_versions, broken
        self.version_calls: list[str] = []
        self.metadata_calls: list[str] = []

    async def versions(self, name: str) -> VersionIndex:
        self.version_calls.append(name)
        if name in self.no_versions or name not in self.deps:
            raise VersionsUnavailable("not found on PyPI")
        v = Version("1.0")
        return VersionIndex(package=name, releases={v: ReleaseInfo(version=v, target_wheel=True, has_wheel=True, yanked=False)},
                            url=f"https://pypi.org/simple/{name}/", fetched_at=NOW)

    async def metadata(self, r: ParsedRequirement) -> MetadataResult:
        name, version = r.canonical_name, r.specifier.removeprefix("==")
        self.metadata_calls.append(name)
        url = f"https://pypi.org/pypi/{name}/{version}/json"
        if name in self.broken:
            return MetadataResult(package_name=name, version=version, error=METADATA_FAILURE,
                                  evidence=Evidence(source=EvidenceSource.UNKNOWN, url=url, fetched_at=NOW))
        lines = [f"{child}>=0.1" for child in self.deps.get(name, [])]
        return MetadataResult(
            package_name=name, version=version,
            dependencies=_parse_requires_dist(lines, name, EvidenceSource.PYPI_JSON, url, NOW),
            evidence=Evidence(source=EvidenceSource.PYPI_JSON, url=url, fetched_at=NOW),
        )


def _depth_reason(depth: int) -> str:
    return f"Not expanded: beyond {depth} levels of assumed-latest"


def _count_reason(count: int) -> str:
    return f"Not expanded: assumed-latest limit of {count} packages reached"


def _expand(case, depth_cap: int, count_cap: int, patch_caps: bool):
    roots, deps, no_versions, broken = case
    pypi = FakePyPI(deps, no_versions, broken)
    reqs = [_req(r, i) for i, r in enumerate(roots, start=1)]
    if patch_caps:
        with patch.multiple(graph_mod, MAX_ASSUMED_DEPTH=depth_cap, MAX_ASSUMED_PACKAGES=count_cap,
                            DEPTH_CAP_REASON=_depth_reason(depth_cap), COUNT_CAP_REASON=_count_reason(count_cap)):
            dg = asyncio.run(expand_declared_graph(reqs, pypi.metadata, pypi.versions))
    else:
        dg = asyncio.run(expand_declared_graph(reqs, pypi.metadata, pypi.versions))
    return dg, pypi


def _graph_distances(dg: DeclaredGraph) -> dict[str, int]:
    """Shortest distance from any root in the produced graph (independent of dg.depths)."""
    dist = {r: 0 for r in dg.roots}
    queue = deque(dg.roots)
    while queue:
        n = queue.popleft()
        for m in dg.graph.successors(n):
            if m not in dist:
                dist[m] = dist[n] + 1
                queue.append(m)
    return dist


def _universe_distances(roots: list[str], deps: dict[str, list[str]]) -> dict[str, int]:
    dist = {r: 0 for r in roots}
    queue = deque(roots)
    while queue:
        n = queue.popleft()
        for m in deps[n]:
            if m not in dist:
                dist[m] = dist[n] + 1
                queue.append(m)
    return dist


def _check_caps(case, dg: DeclaredGraph, pypi: FakePyPI, depth_cap: int, count_cap: int,
                depth_reason: str, count_reason: str) -> None:
    roots, deps, no_versions, broken = case
    nodes = {n.id: n for n in dg.nodes()}
    assumed = {i for i, n in nodes.items() if n.version_source == "assumed-latest"}
    expanded = {i for i in assumed if i not in broken}  # Assumed with recovered metadata

    # Nothing outside the generated tree, nothing pinned (every line is unpinned).
    assert set(nodes) <= set(deps)
    assert all(n.version_source in (None, "assumed-latest") and not n.pinned for n in nodes.values())

    # Levels: dg.depths is the real breadth-first level, and no Assumed node is deeper than the cap.
    dist = _graph_distances(dg)
    assert set(dist) == set(nodes)
    assert dg.depths == dist
    for i in assumed:
        assert dist[i] <= depth_cap, (i, dist[i])
    assert max(dist.values()) <= depth_cap + 1

    # Count: at most count_cap Assumed packages per patient.
    assert len(assumed) <= count_cap

    # Every node without an Assumed version is Unknown with exactly one known reason.
    count_capped, depth_capped = set(), set()
    for i, n in nodes.items():
        if i in assumed:
            assert n.assumed_version == Version("1.0") and n.version_evidence is not None
            if i in broken:
                assert n.status == NodeStatus.UNKNOWN and n.unknown_reason == METADATA_FAILURE
            else:
                assert n.status == NodeStatus.UNPINNED_OK
            continue
        assert n.status == NodeStatus.UNKNOWN and n.assumed_version is None
        if n.unknown_reason == depth_reason:
            depth_capped.add(i)
        elif n.unknown_reason == count_reason:
            count_capped.add(i)
        else:
            assert i in no_versions and n.unknown_reason == VERSIONS_FAILURE, (i, n.unknown_reason)

    event(f"count cap hit: {bool(count_capped)}")
    event(f"depth cap hit: {bool(depth_capped)}")

    # The depth cap applies exactly to the level after the last Assumed level.
    assert depth_capped == {i for i, d in dist.items() if d == depth_cap + 1}
    # The count cap applies only once the limit is reached, and only within the depth limit.
    if count_capped:
        assert len(assumed) == count_cap
        assert all(dist[i] <= depth_cap for i in count_capped)
    # Capped packages were never looked up: no release list, no metadata.
    assert not (depth_capped | count_capped) & set(pypi.version_calls)
    assert not (depth_capped | count_capped) & set(pypi.metadata_calls)

    # No silent drop: every root is in the graph, and every declared child of an
    # expanded node is in the graph with its edge.
    assert dg.roots == roots
    for parent in expanded:
        for child in deps[parent]:
            if child == parent:
                continue  # self-loops are not edges of the declared graph
            assert child in nodes, (parent, child)
            assert dg.graph.has_edge(parent, child), (parent, child)
    # Nodes that were not expanded have no outgoing edges.
    for i in set(nodes) - expanded:
        assert list(dg.graph.successors(i)) == []

    # Without the count cap or failures, every package within depth_cap + 1 levels of a
    # root appears, and nothing deeper does.
    if not count_capped and not no_versions and not broken:
        universe = _universe_distances(roots, deps)
        assert set(nodes) == {i for i, d in universe.items() if d <= depth_cap + 1}
        assert assumed == {i for i, d in universe.items() if d <= depth_cap}


# --- properties ---------------------------------------------------------------------


@settings(max_examples=200, deadline=None)
@given(trees(max_nodes=40), st.integers(min_value=0, max_value=3), st.integers(min_value=1, max_value=10))
def test_p17_small_caps(case, depth_cap, count_cap):
    """Feature: postmortem, Property 17: depth and count caps hold, beyond them is Unknown with a reason.

    **Validates: Requirements 10.5**
    """
    dg, pypi = _expand(case, depth_cap, count_cap, patch_caps=True)
    _check_caps(case, dg, pypi, depth_cap, count_cap, _depth_reason(depth_cap), _count_reason(count_cap))


@settings(max_examples=150, deadline=None)
@given(trees(max_nodes=40, failures=True), st.integers(min_value=0, max_value=3), st.integers(min_value=1, max_value=10))
def test_p17_small_caps_with_lookup_failures(case, depth_cap, count_cap):
    """Feature: postmortem, Property 17: caps hold when some release lists or metadata fail.

    **Validates: Requirements 10.5**
    """
    dg, pypi = _expand(case, depth_cap, count_cap, patch_caps=True)
    _check_caps(case, dg, pypi, depth_cap, count_cap, _depth_reason(depth_cap), _count_reason(count_cap))


@settings(max_examples=100, deadline=None)
@given(trees(max_nodes=100, min_branching=2, reuse_weight=6))
def test_p17_real_caps(case):
    """Feature: postmortem, Property 17: the real limits (3 levels, 60 Assumed packages) hold.

    **Validates: Requirements 10.5**
    """
    assert (MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES) == (3, 60)
    assert graph_mod.DEPTH_CAP_REASON == "Not expanded: beyond 3 levels of assumed-latest"
    assert graph_mod.COUNT_CAP_REASON == "Not expanded: assumed-latest limit of 60 packages reached"
    dg, pypi = _expand(case, MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES, patch_caps=False)
    _check_caps(case, dg, pypi, MAX_ASSUMED_DEPTH, MAX_ASSUMED_PACKAGES,
                graph_mod.DEPTH_CAP_REASON, graph_mod.COUNT_CAP_REASON)
