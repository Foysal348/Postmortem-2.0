"""
Declared dependency graph for PostMortem 2.0 (R3, R4, R6).

This module builds the *declared* graph: manifest roots plus the dependency edges
recovered from package metadata, evaluated for ONE fixed analysis target
(CPython 3.12, Linux x86_64). It is not a resolved graph and does not prove anything
about what pip would install.

Semantics of the declared graph:
- A root is a manifest requirement. A pinned root has its metadata looked up.
- A transitive dependency is only "known" if the manifest pins it (then it is the
  same node as that root). Any other transitive is a leaf Unknown node: the
  declared graph does not resolve versions (R2.11, R3.3).
- An Unknown node is never HEALTHY. CONFLICT / VULNERABLE are assigned by later
  stages (conflict detector, OSV).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

import httpx
import networkx as nx
from packaging.markers import InvalidMarker, Marker, UndefinedComparison, UndefinedEnvironmentName
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from app.cache import Cache
from app.models import (
    Conflict,
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    NodeStatus,
    PackageNode,
    ParsedRequirement,
)

# R3.1: the analysis target, NOT the host runtime. Every key that Marker.evaluate
# can read is set explicitly, because packaging fills missing keys from the host's
# default_environment(). platform_release / platform_version are unknowable for a
# generic Linux target and are left empty.
TARGET_ENV: dict[str, str] = {
    "python_version": "3.12",
    "python_full_version": "3.12.0",
    "implementation_name": "cpython",
    "implementation_version": "3.12.0",
    "platform_python_implementation": "CPython",
    "platform_system": "Linux",
    "platform_machine": "x86_64",
    "platform_release": "",
    "platform_version": "",
    "sys_platform": "linux",
    "os_name": "posix",
    "extra": "",  # R3.2: P0 requests no extras
}

UNPINNED_TRANSITIVE_REASON = "Not pinned in manifest: version not determined"

MetadataLookup = Callable[[ParsedRequirement], MetadataResult]


@dataclass
class DeclaredGraph:
    """
    The declared graph. `graph` is a networkx.DiGraph with edges requirer -> required.

    Node attribute `node` holds a PackageNode. Edge attribute `edge` holds the first
    DependencyEdge between the pair; `edges` holds all applicable ones (the same
    pair can be linked by several requirement lines with different markers).
    """

    graph: nx.DiGraph = field(default_factory=nx.DiGraph)
    roots: list[str] = field(default_factory=list)
    target_env: dict[str, str] = field(default_factory=lambda: dict(TARGET_ENV))

    def node(self, name: str) -> PackageNode:
        return self.graph.nodes[name]["node"]

    def nodes(self) -> list[PackageNode]:
        return [data["node"] for _, data in self.graph.nodes(data=True)]

    def edges(self) -> list[DependencyEdge]:
        out: list[DependencyEdge] = []
        for _, _, data in self.graph.edges(data=True):
            out.extend(data["edges"])
        return out


def marker_applies(marker: Optional[str], env: Optional[dict[str, str]] = None) -> bool:
    """
    Evaluate a marker string against the target env (R3.1, R3.2).

    No marker means unconditional. A marker that cannot be parsed or evaluated is
    treated as not applying: we do not claim an edge we cannot evidence.
    """
    if not marker:
        return True
    try:
        return bool(Marker(marker).evaluate(dict(env if env is not None else TARGET_ENV)))
    except (InvalidMarker, UndefinedComparison, UndefinedEnvironmentName):
        return False


def _pinned_version(req: ParsedRequirement) -> Optional[Version]:
    if not req.pinned:
        return None
    try:
        specs = list(SpecifierSet(req.specifier))
        if len(specs) != 1 or specs[0].operator != "==":
            return None
        return Version(specs[0].version)
    except (InvalidVersion, ValueError):
        return None


def _unknown_evidence() -> Evidence:
    return Evidence(source=EvidenceSource.UNKNOWN, url=None, fetched_at=datetime.now())


def build_declared_graph(
    roots: list[ParsedRequirement],
    metadata_lookup: MetadataLookup,
    target_env: Optional[dict[str, str]] = None,
) -> DeclaredGraph:
    """
    Build the declared graph (R3.1-R3.3, R2.11).

    `metadata_lookup` is injected so this function is pure and needs no network.
    It is called once per pinned root and never for unpinned requirements (R2.6).
    """
    env = dict(target_env if target_env is not None else TARGET_ENV)
    dg = DeclaredGraph(target_env=env)
    g = dg.graph
    by_name: dict[str, ParsedRequirement] = {}
    results: dict[str, MetadataResult] = {}

    # Pass 1: root nodes.
    for req in roots:
        name = req.canonical_name
        if name in by_name:
            continue
        by_name[name] = req
        dg.roots.append(name)
        version = _pinned_version(req)
        status = NodeStatus.UNKNOWN
        reason: Optional[str] = None
        evidence: Optional[Evidence] = None

        if version is None:
            reason = "Unpinned requirement: version not determined"
            evidence = _unknown_evidence()
        else:
            result = metadata_lookup(req)
            results[name] = result
            evidence = result.evidence
            if result.is_unknown:
                reason = result.unknown_reason
            else:
                status = NodeStatus.HEALTHY

        g.add_node(
            name,
            node=PackageNode(
                id=name,
                canonical_name=name,
                requested_spec=req.specifier,
                pinned=version is not None,
                pinned_version=version,
                is_root=True,
                status=status,
                unknown_reason=reason,
                evidence=evidence,
            ),
        )

    # Pass 2: edges. Only recovered pinned roots contribute edges. Transitives that
    # are pinned in the manifest are roots already, so no further recursion is needed:
    # every reachable pinned node was processed in pass 1.
    for name, result in results.items():
        if result.is_unknown:
            continue
        for edge in result.dependencies:
            applies = marker_applies(edge.marker, env)
            if not applies:
                continue  # R3.1 / R3.2: dropped
            target = edge.target
            if target == name:
                continue
            if target not in g:
                g.add_node(
                    target,
                    node=PackageNode(
                        id=target,
                        canonical_name=target,
                        requested_spec=edge.specifier,
                        pinned=False,
                        pinned_version=None,
                        is_root=False,
                        status=NodeStatus.UNKNOWN,
                        unknown_reason=UNPINNED_TRANSITIVE_REASON,
                        evidence=_unknown_evidence(),
                    ),
                )
            kept = edge.model_copy(update={"marker_applies": True})
            if g.has_edge(name, target):
                g.edges[name, target]["edges"].append(kept)
            else:
                g.add_edge(name, target, edge=kept, edges=[kept])

    return dg


def detect_conflicts(graph: DeclaredGraph) -> list[Conflict]:
    """
    Detect version conflicts (R4.1).

    For every edge A -> B with specifier S where B is pinned to V and V does not
    satisfy S, emit Conflict(A, B, S, V, edge.evidence). Every DependencyEdge between
    a pair is checked, not just the first. Unpinned/Unknown targets yield no conflict:
    without a known version nothing can be judged. R4.2 (torn artery rendering) is a
    frontend concern; this function only emits records and does not mutate the graph.
    """
    conflicts: list[Conflict] = []
    for _, target, data in graph.graph.edges(data=True):
        node = graph.node(target)
        version = node.pinned_version
        if not node.pinned or version is None:
            continue
        for edge in data["edges"]:
            try:
                spec = SpecifierSet(edge.specifier)
            except InvalidSpecifier:
                continue  # unparsable specifier: cannot claim a conflict
            # prereleases=True: the pinned version is exact. Without it, contains()
            # silently rejects a pinned prerelease (e.g. 2.0rc1 vs ">=1.0") even
            # though pip would accept an explicitly pinned prerelease.
            if not spec.contains(version, prereleases=True):
                conflicts.append(
                    Conflict(
                        requirer=edge.source,
                        required=edge.target,
                        specifier=edge.specifier,
                        pinned_version=version,
                        evidence=edge.evidence,
                    )
                )
    return conflicts


def mark_conflicts(graph: DeclaredGraph, conflicts: list[Conflict]) -> None:
    """
    Set CONFLICT on the requirer and required nodes of each conflict.

    Only HEALTHY nodes are changed. UNKNOWN stays UNKNOWN (R2.11: a node with missing
    evidence is never relabelled by another signal) and VULNERABLE is left alone.
    """
    for c in conflicts:
        for name in (c.requirer, c.required):
            if name in graph.graph:
                node = graph.node(name)
                if node.status == NodeStatus.HEALTHY:
                    node.status = NodeStatus.CONFLICT


async def build_declared_graph_async(
    roots: list[ParsedRequirement],
    cache: Cache,
    http_client: Optional[httpx.AsyncClient] = None,
) -> DeclaredGraph:
    """Wire recover_metadata (network + cache) into the pure builder."""
    from app.metadata import recover_metadata

    results: dict[str, MetadataResult] = {}
    for req in roots:
        if req.pinned and req.canonical_name not in results:
            results[req.canonical_name] = await recover_metadata(req, cache, http_client)

    def lookup(req: ParsedRequirement) -> MetadataResult:
        return results[req.canonical_name]

    return build_declared_graph(roots, lookup)
