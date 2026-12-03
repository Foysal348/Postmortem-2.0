"""
Feature: postmortem, Property 3: Force Remove of P affects only packages with an edge to P.

For any declared graph and any node P, force_remove(graph, P).impacted is exactly the
set of direct dependents of P (nodes X != P with an edge X -> P). Only P leaves the
graph (remaining == all nodes - {P}), and the input graph is never mutated.

**Validates: Requirements 6.1**

Graphs are built directly as DeclaredGraph instances (no network). They include
cycles and self-loops, a random subset of roots, and random node statuses.
"""

from datetime import datetime, timezone

import networkx as nx
from hypothesis import given, settings
from hypothesis import strategies as st

from app.graph import DeclaredGraph, force_remove
from app.models import DependencyEdge, Evidence, EvidenceSource, NodeStatus, PackageNode

_NOW = datetime(2026, 11, 23, tzinfo=timezone.utc)
_NAMES = [f"pkg-{i}" for i in range(12)]


def _evidence(status: NodeStatus) -> Evidence:
    if status is NodeStatus.UNKNOWN:
        return Evidence(source=EvidenceSource.UNKNOWN, url=None, fetched_at=_NOW)
    return Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/pypi/x/1.0/json", fetched_at=_NOW)


def _node(name: str, status: NodeStatus, is_root: bool) -> PackageNode:
    return PackageNode(
        id=name,
        canonical_name=name,
        requested_spec="==1.0" if is_root else "",
        pinned=is_root,
        pinned_version="1.0" if is_root else None,
        is_root=is_root,
        status=status,
        unknown_reason="no wheel (sdist only)" if status is NodeStatus.UNKNOWN else None,
        evidence=_evidence(status),
    )


def _edge(src: str, tgt: str, spec: str) -> DependencyEdge:
    return DependencyEdge(
        source=src,
        target=tgt,
        specifier=spec,
        marker=None,
        marker_applies=True,
        evidence=_evidence(NodeStatus.HEALTHY),
    )


@st.composite
def graph_and_target(draw):
    """A random DeclaredGraph of 1-12 nodes (cycles and self-loops allowed) plus a node P."""
    n = draw(st.integers(min_value=1, max_value=12))
    names = _NAMES[:n]
    pairs = [(a, b) for a in names for b in names]  # includes (a, a): self-loops
    edge_pairs = draw(st.lists(st.sampled_from(pairs), unique=True, max_size=min(len(pairs), 40)))
    roots = draw(st.lists(st.sampled_from(names), unique=True))
    statuses = draw(st.lists(st.sampled_from(list(NodeStatus)), min_size=n, max_size=n))
    specs = draw(st.lists(st.sampled_from(["", ">=1.0", "<2,>=1.0", "==1.0"]), min_size=len(edge_pairs), max_size=len(edge_pairs)))

    g = nx.DiGraph()
    for name, status in zip(names, statuses):
        g.add_node(name, node=_node(name, status, name in roots))
    for (a, b), spec in zip(edge_pairs, specs):
        e = _edge(a, b, spec)
        g.add_edge(a, b, edge=e, edges=[e])

    target = draw(st.sampled_from(names))
    return DeclaredGraph(graph=g, roots=list(roots)), target


def _snapshot(dg: DeclaredGraph):
    g = dg.graph
    nodes = {n: data["node"].model_dump() for n, data in g.nodes(data=True)}
    edges = {(a, b): [e.model_dump() for e in data["edges"]] for a, b, data in g.edges(data=True)}
    return nodes, edges, list(dg.roots)


@settings(max_examples=200)
@given(graph_and_target())
def test_force_remove_impacts_exactly_direct_dependents(case):
    """Feature: postmortem, Property 3. **Validates: Requirements 6.1**"""
    dg, p = case
    before = _snapshot(dg)
    expected_dependents = set(dg.graph.predecessors(p)) - {p}
    all_nodes = set(dg.graph.nodes)

    result = force_remove(dg, p)

    # impacted is exactly the direct dependents of P; a self-loop never makes P impacted
    impacted = [d.package for d in result.impacted]
    assert set(impacted) == expected_dependents
    assert len(impacted) == len(set(impacted))
    assert p not in impacted

    # every impacted entry carries the specifier and evidence of its X -> P edge
    for d in result.impacted:
        first = dg.graph.edges[d.package, p]["edges"][0]
        assert d.specifier == first.specifier
        assert d.evidence == first.evidence

    # only P is removed; no other node's membership changes
    assert result.package == p
    assert set(result.remaining) == all_nodes - {p}
    assert len(result.remaining) == len(all_nodes) - 1

    # the input graph is never mutated (nodes, edges, statuses, roots)
    assert _snapshot(dg) == before
