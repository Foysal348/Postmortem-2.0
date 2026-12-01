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

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

import httpx
import networkx as nx
from packaging.markers import InvalidMarker, Marker, UndefinedComparison, UndefinedEnvironmentName
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from app.cache import Cache
from app.models import (
    Conflict,
    DependencyEdge,
    Evidence,
    EvidenceSource,
    ForceRemoveResult,
    ImpactedDependent,
    MetadataResult,
    NodeStatus,
    PackageNode,
    ParsedRequirement,
)

# R3.1: the analysis target, NOT the host runtime. Every key that Marker.evaluate
# can read is set explicitly, because packaging fills missing keys from the host's
# default_environment(). platform_release / platform_version are unknowable for a
# generic Linux target and are left empty.
# PyPI JSON / wheel METADATA requests in flight at once for one patient.
FETCH_CONCURRENCY = 10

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
    # Manifest lines whose environment marker does not apply to the target: they
    # would not be installed there, so they are not in the graph (R3.1).
    not_applicable: list[dict] = field(default_factory=list)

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


def root_applies(req: ParsedRequirement, env: Optional[dict[str, str]] = None) -> bool:
    """Whether a manifest line's own environment marker applies to the target."""
    return req.marker is None or marker_applies(req.marker, env if env is not None else TARGET_ENV)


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
        if not root_applies(req, env):
            # R3.1: e.g. `pywin32==306; sys_platform == "win32"` is not installed on
            # the Linux target. No node, no metadata fetch, no OSV lookup.
            dg.not_applicable.append({
                "id": name,
                "marker": req.marker,
                "line_number": req.line_number,
                "reason": f"Marker does not apply to the analysis target: {req.marker}",
            })
            continue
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


class PackageNotInGraph(KeyError):
    """Raised by force_remove when the requested package is not a node of the graph.

    Subclasses KeyError so callers can catch either; the API maps it to HTTP 404.
    """

    def __init__(self, package: str) -> None:
        super().__init__(package)
        self.package = package

    def __str__(self) -> str:
        return f"package {self.package!r} is not in the declared graph"


def _is_unknown(graph: nx.DiGraph, name: str) -> bool:
    node = graph.nodes[name].get("node")
    # A node without a PackageNode carries no evidence at all: treat it as Unknown.
    return node is None or node.status == NodeStatus.UNKNOWN


def _impacted_dependent(graph: nx.DiGraph, dependent: str, package: str) -> ImpactedDependent:
    data = graph.edges[dependent, package]
    edges = data.get("edges") or ([data["edge"]] if data.get("edge") is not None else [])
    first: Optional[DependencyEdge] = edges[0] if edges else None
    return ImpactedDependent(
        package=dependent,
        specifier=first.specifier if first else "",
        evidence=first.evidence if first else None,
    )


def force_remove(graph: DeclaredGraph, package: str) -> ForceRemoveResult:
    """
    Hypothetical Force Remove of package P from the declared graph (R6.1-R6.3).

    This answers "who declares P, and what may die if P is gone". It is not Remove
    Pin and not a resolver run. The input graph is never mutated: removal happens on
    a copy.

    `package` is canonicalized with packaging.utils.canonicalize_name (PEP 503), so
    "URLLIB3" and "urllib3" are the same. If the canonical name is not a node of the
    graph, PackageNotInGraph (a KeyError subclass) is raised; the API maps it to 404.

    Definitions (sets are over canonical node names; every list is sorted):
    - impacted (R6.1): exactly the nodes X != P with a direct edge X -> P, i.e. the
      packages that declare P as a requirement. Each carries the specifier and
      evidence of its first X -> P edge. A self-loop P -> P does not make P impacted.
    - remaining: every node except P. Only P is removed (R6.2); no other node is
      deleted, whatever its reachability.
    - reachable: the remaining roots (roots other than P) plus everything reachable
      from them in the graph without P.
    - subtree(P): P's descendants in the original graph (P excluded, even on a cycle).
    - retained_shared (R6.2): subtree(P) & reachable. These dependencies are still
      required by another root and are kept, never orphaned.
    - orphaned: subtree(P) - reachable. No remaining root reaches them any more: they
      are "what may die". They are reported, not removed.
    - unknown_involved (R6.3): Unknown nodes among impacted | subtree(P) | {P}. P
      itself counts: if P is Unknown its own dependencies are not known, so its
      subtree, and therefore the blast radius, cannot be determined.
    - incomplete (R6.3): True iff unknown_involved is non-empty.

    Cycles and self-loops terminate: networkx traversals visit each node once.
    """
    name = canonicalize_name(package)
    g = graph.graph
    if name not in g:
        raise PackageNotInGraph(name)

    dependents = sorted(x for x in g.predecessors(name) if x != name)
    impacted = [_impacted_dependent(g, x, name) for x in dependents]

    subtree = set(nx.descendants(g, name))
    subtree.discard(name)

    without = g.copy()
    without.remove_node(name)
    remaining_roots = [r for r in dict.fromkeys(graph.roots) if r != name and r in without]
    reachable: set[str] = set(remaining_roots)
    for r in remaining_roots:
        reachable |= nx.descendants(without, r)

    involved = set(dependents) | subtree | {name}
    unknown = sorted(n for n in involved if _is_unknown(g, n))

    return ForceRemoveResult(
        package=name,
        impacted=impacted,
        retained_shared=sorted(subtree & reachable),
        orphaned=sorted(subtree - reachable),
        remaining=sorted(without.nodes),
        incomplete=bool(unknown),
        unknown_involved=unknown,
    )


async def build_declared_graph_async(
    roots: list[ParsedRequirement],
    cache: Cache,
    http_client: Optional[httpx.AsyncClient] = None,
    concurrency: int = FETCH_CONCURRENCY,
) -> DeclaredGraph:
    """
    Wire recover_metadata (network + cache) into the pure builder.

    Pinned roots are recovered concurrently on the one shared client, at most
    `concurrency` at a time. recover_metadata never raises, so one failure cannot
    cancel the others.
    """
    from app.metadata import recover_metadata

    unique: dict[str, ParsedRequirement] = {}
    for req in roots:
        if req.pinned and root_applies(req) and req.canonical_name not in unique:
            unique[req.canonical_name] = req
    sem = asyncio.Semaphore(max(1, concurrency))

    async def one(req: ParsedRequirement) -> MetadataResult:
        async with sem:
            return await recover_metadata(req, cache, http_client)

    outcomes = await asyncio.gather(*(one(r) for r in unique.values()))
    results: dict[str, MetadataResult] = dict(zip(unique, outcomes))

    def lookup(req: ParsedRequirement) -> MetadataResult:
        return results[req.canonical_name]

    return build_declared_graph(roots, lookup)
