"""
Property-based test for app/graph.py force_remove (R6.2).

Feature: postmortem, Property 4: Removing one root never removes a dependency still
required by another root. For any declared graph and any root R, force-removing R
retains every dependency still reachable from at least one remaining root. A shared
transitive dependency is never orphaned just because R also required it.

The oracle below is computed independently of app.graph: G' = G - {P}, and
reachable = union over remaining roots r of ({r} | descendants(G', r)).

**Validates: Requirements 6.2**
"""

from datetime import datetime, timezone

import networkx as nx
from hypothesis import given, settings, strategies as st

from app.graph import DeclaredGraph, force_remove
from app.models import DependencyEdge, Evidence, EvidenceSource, NodeStatus, PackageNode

_EVIDENCE = Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/x", fetched_at=datetime.now(timezone.utc))


def _name(i: int) -> str:
    return f"pkg{i}"  # already canonical (PEP 503), so force_remove's canonicalization is a no-op


def _make_graph(n: int, roots: list[int], edges: set[tuple[int, int]], unknown: set[int]) -> DeclaredGraph:
    g = nx.DiGraph()
    for i in range(n):
        g.add_node(
            _name(i),
            node=PackageNode(
                id=_name(i),
                canonical_name=_name(i),
                requested_spec="==1.0",
                pinned=True,
                pinned_version="1.0",
                is_root=i in roots,
                status=NodeStatus.UNKNOWN if i in unknown else NodeStatus.HEALTHY,
                evidence=_EVIDENCE,
            ),
        )
    for a, b in edges:
        e = DependencyEdge(
            source=_name(a), target=_name(b), specifier=">=1", marker=None, marker_applies=True, evidence=_EVIDENCE
        )
        g.add_edge(_name(a), _name(b), edge=e, edges=[e])
    return DeclaredGraph(graph=g, roots=[_name(r) for r in roots])


@st.composite
def _shared_graph(draw):
    """
    A random DiGraph (cycles and self-loops allowed) with >= 2 roots and at least one
    non-root node S directly required by two distinct roots, plus a package P to remove.
    Returns (graph, P, shared_witness, roots).
    """
    n = draw(st.integers(min_value=3, max_value=12))
    idx = st.integers(min_value=0, max_value=n - 1)
    shared = draw(idx)
    root_pool = [i for i in range(n) if i != shared]
    roots = draw(st.lists(st.sampled_from(root_pool), min_size=2, max_size=len(root_pool), unique=True))
    edges = set(draw(st.lists(st.tuples(idx, idx), max_size=n * 3)))
    r1, r2 = roots[0], roots[1]
    edges |= {(r1, shared), (r2, shared)}  # guaranteed shared transitive dependency
    unknown = set(draw(st.lists(idx, max_size=n)))
    # Mostly remove a root (the property's subject); sometimes a non-root.
    p = draw(st.one_of(st.sampled_from(roots), idx) if draw(st.booleans()) else st.sampled_from(roots))
    return _make_graph(n, roots, edges, unknown), _name(p), _name(shared), [_name(r) for r in roots]


def _oracle_reachable(g: nx.DiGraph, roots: list[str], p: str) -> set[str]:
    without = nx.restricted_view(g, [p], [])
    reachable: set[str] = set()
    for r in roots:
        if r == p:
            continue
        reachable.add(r)
        reachable |= nx.descendants(without, r)
    return reachable


@settings(max_examples=300, deadline=None)
@given(_shared_graph())
def test_p4_shared_dependencies_are_retained(case):
    dg, p, shared, roots = case
    g = dg.graph
    nodes_before = set(g.nodes)
    edges_before = set(g.edges)

    result = force_remove(dg, p)

    reachable = _oracle_reachable(g, roots, p)
    subtree = set(nx.descendants(g, p)) - {p}
    retained = set(result.retained_shared)
    orphaned = set(result.orphaned)

    # R6.2: every descendant of P still reachable from another root is retained, never orphaned.
    for d in subtree & reachable:
        assert d in retained, f"{d} reachable from a remaining root but not retained"
        assert d not in orphaned, f"{d} reachable from a remaining root but orphaned"
    # Orphaned are exactly the descendants no remaining root reaches.
    assert orphaned == subtree - reachable
    # Partition of P's subtree.
    assert retained | orphaned == subtree
    assert not (retained & orphaned)
    # Only P is removed.
    assert set(result.remaining) == nodes_before - {p}
    # The input graph is not mutated.
    assert set(g.nodes) == nodes_before and set(g.edges) == edges_before

    # The witness S is required by two distinct roots. Removing one of them (when S is in
    # P's subtree) must keep S: the other root still requires it.
    if p in roots and shared in subtree:
        assert shared in retained, f"shared dep {shared} orphaned after removing root {p}"
