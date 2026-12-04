"""
Declared dependency graph for PostMortem 2.0 (R3, R4, R6).

This module builds the *declared* graph: manifest roots plus the dependency edges
recovered from package metadata, evaluated for ONE fixed analysis target
(CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)). It is not a resolved graph and does not prove anything
about what pip would install.

Semantics of the declared graph:
- A root is a manifest requirement. A pinned root has its metadata looked up.
- `build_declared_graph` (pure, pinned roots only): a transitive dependency is only
  "known" if the manifest pins it (then it is the same node as that root). Any other
  transitive is a leaf Unknown node (R2.11, R3.3).
- `build_declared_graph_async` (R10): an unpinned root, and every transitive
  dependency not pinned in the manifest, gets an Assumed version (app.assumed) and its
  metadata, breadth-first, within MAX_ASSUMED_DEPTH levels and MAX_ASSUMED_PACKAGES
  packages. Everything beyond the caps, or without a usable version, is Unknown with a
  reason. An Assumed package that other packages reach is re-chosen against all the
  specifiers declared for it (at most MAX_RECHOICE_ROUNDS times), so a bare manifest
  line does not produce a false conflict. An Assumed version is a guess about
  today's PyPI, not pip's resolution.
- An Unknown node is never HEALTHY, and neither is an Assumed node (UNPINNED_OK at
  best). CONFLICT / VULNERABLE are assigned by later stages (conflict detector, OSV).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

import httpx
import networkx as nx
from packaging.markers import InvalidMarker, Marker, UndefinedComparison, UndefinedEnvironmentName
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from app.assumed import (
    MAX_ASSUMED_DEPTH,
    MAX_ASSUMED_PACKAGES,
    MAX_RECHOICE_ROUNDS,
    VERSION_SOURCE_ASSUMED,
    VERSION_SOURCE_PINNED,
    AssumedChoice,
    choose_assumed_version,
    reason_no_choice,
)
from app.cache import Cache
from app.surgery.versions import VersionIndex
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
UNPINNED_ROOT_REASON = "Unpinned requirement: version not determined"
DEPTH_CAP_REASON = f"Not expanded: beyond {MAX_ASSUMED_DEPTH} levels of assumed-latest"
COUNT_CAP_REASON = f"Not expanded: assumed-latest limit of {MAX_ASSUMED_PACKAGES} packages reached"
VERSIONS_UNAVAILABLE_PREFIX = "Versions unavailable: "

# PyPI Simple API requests (release lists for Assumed versions) in flight at once.
VERSIONS_CONCURRENCY = 20

MetadataLookup = Callable[[ParsedRequirement], MetadataResult]
# Async lookups injected into build_declared_graph_async (tests use fakes, no network).
AsyncMetadataLookup = Callable[[ParsedRequirement], Awaitable[MetadataResult]]
# Raises VersionsUnavailable when the release list cannot be read.
VersionsLookup = Callable[[str], Awaitable[VersionIndex]]
# Called with the (name, version) pairs of each level's Assumed versions as soon as
# that level is chosen, so OSV can start while the next level expands (R10.6).
AssumedVersionsCallback = Callable[[list[tuple[str, str]]], None]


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
    # Breadth-first level of each node (0 = manifest line), filled by
    # build_declared_graph_async; empty for the pure builder.
    depths: dict[str, int] = field(default_factory=dict)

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
    return Evidence(source=EvidenceSource.UNKNOWN, url=None, fetched_at=datetime.now(timezone.utc))


def _wheel_fields(result: Optional[MetadataResult]) -> dict:
    """
    R2.13: a pinned node's target-wheel fact from its metadata lookup (the release
    JSON file list). An extra fact on the organ: the status is not changed by it.
    """
    if result is None or result.target_wheel is None:
        return {}
    return {"target_wheel": result.target_wheel, "target_wheel_evidence": result.target_wheel_evidence}


def root_applies(req: ParsedRequirement, env: Optional[dict[str, str]] = None) -> bool:
    """Whether a manifest line's own environment marker applies to the target."""
    return req.marker is None or marker_applies(req.marker, env if env is not None else TARGET_ENV)


def _manifest_roots(
    roots: list[ParsedRequirement], env: dict[str, str], dg: DeclaredGraph
) -> dict[str, ParsedRequirement]:
    """
    The manifest lines that apply to the target, first occurrence per name, in order.
    Appends them to dg.roots and the other lines to dg.not_applicable.
    """
    by_name: dict[str, ParsedRequirement] = {}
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
    return by_name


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
    results: dict[str, MetadataResult] = {}

    # Pass 1: root nodes.
    for name, req in _manifest_roots(roots, env, dg).items():
        version = _pinned_version(req)
        status = NodeStatus.UNKNOWN
        reason: Optional[str] = None
        evidence: Optional[Evidence] = None

        if version is None:
            reason = UNPINNED_ROOT_REASON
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
                version_source=VERSION_SOURCE_PINNED if version is not None else None,
                **_wheel_fields(results.get(name)),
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
    a pair is checked, not just the first. An Assumed target (R10.3) is judged at its
    Assumed version. R4.3: the record gets `assumed=True` when either side is at an
    Assumed version, and `assumed_side` names it ("required", "requirer" or "both"):
    an Assumed requirer means S was read from a release pip may not pick (unpinned
    flask at 3.1 declares Werkzeug>=3.1 against werkzeug==0.14.1, but an older flask
    accepts 0.14.1), so pip may pick another version and the conflict may vanish.
    Targets without a version (Unknown, unpinned without an Assumed version) yield no
    conflict: nothing can be judged. R4.2 (torn artery rendering) is a frontend
    concern; this function only emits records and does not mutate the graph.
    """
    conflicts: list[Conflict] = []
    for source, target, data in graph.graph.edges(data=True):
        node = graph.node(target)
        if node.pinned and node.pinned_version is not None:
            version, required_assumed = node.pinned_version, False
        elif node.is_assumed and node.assumed_version is not None:
            version, required_assumed = node.assumed_version, True
        else:
            continue
        requirer = graph.node(source)
        requirer_assumed = requirer.is_assumed
        side = (
            "both" if required_assumed and requirer_assumed
            else "required" if required_assumed
            else "requirer" if requirer_assumed
            else None
        )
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
                        assumed=side is not None,
                        assumed_side=side,
                        requirer_version=requirer.version,
                    )
                )
    return conflicts


def mark_conflicts(graph: DeclaredGraph, conflicts: list[Conflict]) -> None:
    """
    Set CONFLICT on the requirer and required nodes of each conflict.

    Only HEALTHY and UNPINNED_OK nodes are changed. UNKNOWN stays UNKNOWN (R2.11: a
    node with missing evidence is never relabelled by another signal) and VULNERABLE
    is left alone.
    """
    for c in conflicts:
        for name in (c.requirer, c.required):
            if name in graph.graph:
                node = graph.node(name)
                if node.status in (NodeStatus.HEALTHY, NodeStatus.UNPINNED_OK):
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


def _synthetic_pin(name: str, version: Version) -> ParsedRequirement:
    """`name==version` for an Assumed version, so recover_metadata reads that release."""
    return ParsedRequirement(
        canonical_name=name, extras=[], specifier=f"=={version}", marker=None,
        pinned=True, raw_line=f"{name}=={version}", line_number=0,
    )


def _error_text(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__


@dataclass
class _Assumption:
    """Outcome for one package that needs an Assumed version."""

    choice: Optional[AssumedChoice] = None
    metadata: Optional[MetadataResult] = None
    reason: Optional[str] = None  # Unknown reason when no version was chosen


def _version_evidence(choice: AssumedChoice) -> Evidence:
    # Source "pypi-json": the release list is PyPI's JSON API (Simple API, PEP 691).
    # EvidenceSource is a fixed set (tech.md); the URL shows it is the Simple API.
    return Evidence(
        source=EvidenceSource.PYPI_JSON,
        url=choice.index_url,
        fetched_at=choice.fetched_at or datetime.now(timezone.utc),
    )


def _assumed_node(name: str, requested_spec: str, is_root: bool, outcome: _Assumption) -> PackageNode:
    """Node for a package that needed an Assumed version (R10.1, R10.4, R10.5)."""
    choice, meta = outcome.choice, outcome.metadata
    if choice is None:
        return PackageNode(
            id=name, canonical_name=name, requested_spec=requested_spec, pinned=False,
            is_root=is_root, status=NodeStatus.UNKNOWN,
            unknown_reason=outcome.reason or UNPINNED_TRANSITIVE_REASON, evidence=_unknown_evidence(),
        )
    recovered = meta is not None and not meta.is_unknown
    return PackageNode(
        id=name, canonical_name=name, requested_spec=requested_spec, pinned=False,
        pinned_version=None, assumed_version=choice.version, is_root=is_root,
        # Best case UNPINNED_OK, never HEALTHY: the version is a guess (R10.4).
        status=NodeStatus.UNPINNED_OK if recovered else NodeStatus.UNKNOWN,
        unknown_reason=None if recovered else (meta.unknown_reason if meta else "Metadata not recovered"),
        evidence=meta.evidence if meta is not None else _unknown_evidence(),
        version_source=VERSION_SOURCE_ASSUMED, assumed_spec=choice.specifier,
        version_evidence=_version_evidence(choice),
    )


def _capped_node(name: str, requested_spec: str, reason: str) -> PackageNode:
    return PackageNode(
        id=name, canonical_name=name, requested_spec=requested_spec, pinned=False,
        is_root=False, status=NodeStatus.UNKNOWN, unknown_reason=reason, evidence=_unknown_evidence(),
    )


async def expand_declared_graph(
    roots: list[ParsedRequirement],
    metadata_lookup: AsyncMetadataLookup,
    versions_lookup: VersionsLookup,
    concurrency: int = FETCH_CONCURRENCY,
    versions_concurrency: int = VERSIONS_CONCURRENCY,
    target_env: Optional[dict[str, str]] = None,
    on_assumed_versions: Optional[AssumedVersionsCallback] = None,
) -> DeclaredGraph:
    """
    Declared graph with Assumed versions, breadth-first (R10.1, R10.3, R10.5).

    Both lookups are injected, so this needs no network in tests.

    - Depth 0 = manifest lines that apply to the target. A pinned root keeps its pin
      (version_source "pinned"). An unpinned root gets an Assumed version chosen with
      its own specifier.
    - Every node with recovered metadata at depth d <= MAX_ASSUMED_DEPTH is expanded:
      its declared requirements (markers evaluated for the target, extras dropped)
      become edges. A target already in the graph (a manifest line, or a package seen
      earlier) is linked, not chosen again. A new target is a node at depth d+1 whose
      Assumed version is chosen from the specifiers of all its parents at depth d.
    - Children of nodes at depth MAX_ASSUMED_DEPTH are Unknown (DEPTH_CAP_REASON).
      Once MAX_ASSUMED_PACKAGES Assumed versions exist, no new one is chosen
      (COUNT_CAP_REASON). A package whose versions cannot be listed, or with no
      eligible release, is Unknown with that reason. A metadata failure on an
      Assumed version leaves the node Unknown with the metadata reason.
    - Re-choice (no false conflicts): once the graph is built, every Assumed node that
      other packages reach is checked against all specifiers declared for it (its own
      manifest line plus every incoming edge). If a release satisfies all of them and
      it differs from the current choice, that release becomes a fixed choice for the
      package and the graph is built again with the same caps. Lookups are memoized,
      so a rebuild only fetches the new versions; children that existed only through
      the old version are gone, nodes reached otherwise stay, and depths and caps are
      those of a clean breadth-first build. At most MAX_RECHOICE_ROUNDS rebuilds, so a
      set of choices that would oscillate stops. If no release satisfies all
      specifiers, the first choice stays and detect_conflicts reports the
      disagreement (labelled assumed). Pinned nodes are never re-chosen. Finally an
      Assumed node whose version satisfies all of its specifiers gets the full
      specifier set as `assumed_spec`.
    - Lookups of one level run concurrently: release lists at most
      `versions_concurrency` at a time, metadata at most `concurrency` at a time;
      a package's metadata starts as soon as its own version is chosen.
    - `on_assumed_versions`, if given, is called once per level with the
      (name, version) pairs chosen at that level, as soon as the level's versions
      are chosen (before their metadata arrives), so the caller can start OSV
      queries while metadata and the next level are fetched. A rebuild
      reports its levels again; the caller deduplicates. Pairs reported by an earlier
      build may not be in the final graph. Exceptions from the callback are ignored.
    """
    env = dict(target_env if target_env is not None else TARGET_ENV)
    msem = asyncio.Semaphore(max(1, concurrency))
    vsem = asyncio.Semaphore(max(1, versions_concurrency))
    # Memoized lookups, shared by every build: a rebuild repeats no request.
    metadata_tasks: dict[tuple[str, str], asyncio.Future] = {}
    index_tasks: dict[str, asyncio.Future] = {}

    async def _metadata(req: ParsedRequirement) -> MetadataResult:
        async with msem:
            try:
                return await metadata_lookup(req)
            except Exception as exc:  # recover_metadata never raises; an injected lookup may
                return MetadataResult(
                    package_name=req.canonical_name, version=req.specifier.lstrip("="),
                    evidence=_unknown_evidence(), error=f"Metadata recovery failed: {_error_text(exc)}",
                )

    def fetch_metadata(req: ParsedRequirement) -> Awaitable[MetadataResult]:
        key = (req.canonical_name, req.specifier)
        if key not in metadata_tasks:
            metadata_tasks[key] = asyncio.ensure_future(_metadata(req))
        return metadata_tasks[key]

    async def _index(name: str) -> VersionIndex:
        async with vsem:
            return await versions_lookup(name)

    def index_of(name: str) -> Awaitable[VersionIndex]:
        # Raises (when awaited) what versions_lookup raised, every time it is awaited.
        if name not in index_tasks:
            index_tasks[name] = asyncio.ensure_future(_index(name))
        return index_tasks[name]

    def emit(outcomes: dict[str, _Assumption]) -> None:
        if on_assumed_versions is None:
            return
        keys = [(n, str(o.choice.version)) for n, o in outcomes.items() if o.choice is not None]
        if keys:
            try:
                on_assumed_versions(keys)
            except Exception:
                pass  # an observer must not break the graph

    async def build(fixed: dict[str, AssumedChoice]) -> DeclaredGraph:
        """One breadth-first build; `fixed` holds re-chosen versions by package name."""
        dg = DeclaredGraph(target_env=env)
        g = dg.graph
        manifest = _manifest_roots(roots, env, dg)
        assumed_count = 0

        async def assume(name: str, specs: list[str]) -> _Assumption:
            try:
                index = await index_of(name)
            except Exception as exc:  # VersionsUnavailable, or a failing injected lookup
                return _Assumption(reason=f"{VERSIONS_UNAVAILABLE_PREFIX}{_error_text(exc)}")
            choice = fixed.get(name) or choose_assumed_version(index, specs)
            if choice is None:
                return _Assumption(reason=reason_no_choice(name, specs))
            fetch_metadata(_synthetic_pin(name, choice.version))  # starts now; awaited below
            return _Assumption(choice=choice)

        async def resolve_level(candidates: dict[str, list[str]]) -> dict[str, _Assumption]:
            # Rounds, so a failed lookup frees its slot and the count cap is exact.
            nonlocal assumed_count
            out: dict[str, _Assumption] = {}
            pending = list(candidates)
            while pending and assumed_count < MAX_ASSUMED_PACKAGES:
                room = MAX_ASSUMED_PACKAGES - assumed_count
                batch, pending = pending[:room], pending[room:]
                outcomes = await asyncio.gather(*(assume(n, candidates[n]) for n in batch))
                for name, outcome in zip(batch, outcomes):
                    out[name] = outcome
                    if outcome.choice is not None:
                        assumed_count += 1
            for name in pending:
                out[name] = _Assumption(reason=COUNT_CAP_REASON)
            # The level's versions are chosen: report them before waiting for metadata.
            emit(out)
            chosen = [o for o in out.values() if o.choice is not None]
            metadata = await asyncio.gather(
                *(fetch_metadata(_synthetic_pin(n, o.choice.version)) for n, o in out.items() if o.choice is not None)
            )
            for outcome, meta in zip(chosen, metadata):
                outcome.metadata = meta
            return out

        # Depth 0: pinned roots' metadata and unpinned roots' Assumed versions together.
        pinned = {n: r for n, r in manifest.items() if _pinned_version(r) is not None}
        unpinned = {n: ([r.specifier] if r.specifier else []) for n, r in manifest.items() if n not in pinned}
        pinned_results, root_outcomes = await asyncio.gather(
            asyncio.gather(*(fetch_metadata(r) for r in pinned.values())),
            resolve_level(unpinned),
        )
        pinned_by_name = dict(zip(pinned, pinned_results))

        to_expand: dict[str, MetadataResult] = {}
        for name, req in manifest.items():
            dg.depths[name] = 0
            if name in pinned_by_name:
                result = pinned_by_name[name]
                node = PackageNode(
                    id=name, canonical_name=name, requested_spec=req.specifier, pinned=True,
                    pinned_version=_pinned_version(req), is_root=True,
                    status=NodeStatus.UNKNOWN if result.is_unknown else NodeStatus.HEALTHY,
                    unknown_reason=result.unknown_reason, evidence=result.evidence,
                    version_source=VERSION_SOURCE_PINNED, **_wheel_fields(result),
                )
            else:
                outcome = root_outcomes[name]
                node = _assumed_node(name, req.specifier, True, outcome)
                result = outcome.metadata
            g.add_node(name, node=node)
            if result is not None and not result.is_unknown:
                to_expand[name] = result

        depth = 0
        while to_expand:
            new_edges: list[DependencyEdge] = []
            specs: dict[str, list[str]] = {}  # new target -> specifiers from its parents
            first_spec: dict[str, str] = {}
            for parent, result in to_expand.items():
                for edge in result.dependencies:
                    if not marker_applies(edge.marker, env):
                        continue  # R3.1 / R3.2: dropped
                    target = edge.target
                    if target == parent:
                        continue
                    new_edges.append(edge.model_copy(update={"marker_applies": True}))
                    if target in g:
                        continue
                    first_spec.setdefault(target, edge.specifier)
                    collected = specs.setdefault(target, [])
                    if edge.specifier and edge.specifier not in collected:
                        collected.append(edge.specifier)

            to_expand = {}
            if depth >= MAX_ASSUMED_DEPTH:
                for name in specs:
                    g.add_node(name, node=_capped_node(name, first_spec[name], DEPTH_CAP_REASON))
                    dg.depths[name] = depth + 1
            else:
                outcomes = await resolve_level(specs)
                for name in specs:
                    outcome = outcomes[name]
                    g.add_node(name, node=_assumed_node(name, first_spec[name], False, outcome))
                    dg.depths[name] = depth + 1
                    meta = outcome.metadata
                    if meta is not None and not meta.is_unknown:
                        to_expand[name] = meta

            for kept in new_edges:
                if g.has_edge(kept.source, kept.target):
                    g.edges[kept.source, kept.target]["edges"].append(kept)
                else:
                    g.add_edge(kept.source, kept.target, edge=kept, edges=[kept])
            depth += 1

        return dg

    async def recheck(dg: DeclaredGraph) -> dict[str, AssumedChoice]:
        """Assumed nodes reached by other packages -> the choice satisfying all their specifiers."""
        g = dg.graph
        out: dict[str, AssumedChoice] = {}
        for node in dg.nodes():
            if not node.is_assumed or node.assumed_version is None:
                continue  # pinned, capped or without a version: never re-chosen
            parents = [p for p in g.predecessors(node.id) if p != node.id]
            if not parents:
                continue
            specs = [node.requested_spec] if node.is_root and node.requested_spec else []
            for parent in parents:
                for edge in g.edges[parent, node.id]["edges"]:
                    if edge.specifier and edge.specifier not in specs:
                        specs.append(edge.specifier)
            try:
                index = await index_of(node.id)  # memoized: listed when it was chosen
            except Exception:
                continue
            choice = choose_assumed_version(index, specs)
            if choice is not None and choice.satisfied_all:
                out[node.id] = choice
        return out

    try:
        fixed: dict[str, AssumedChoice] = {}
        dg = await build(fixed)
        for _ in range(MAX_RECHOICE_ROUNDS):
            changed = {
                name: choice for name, choice in (await recheck(dg)).items()
                if choice.version != dg.node(name).assumed_version
            }
            if not changed:
                break
            fixed.update(changed)
            dg = await build(fixed)
        for name, choice in (await recheck(dg)).items():
            node = dg.node(name)
            if choice.version == node.assumed_version:
                node.assumed_spec = choice.specifier  # the full specifier set it satisfies
        return dg
    finally:
        for task in (*metadata_tasks.values(), *index_tasks.values()):
            if not task.done():
                task.cancel()


async def build_declared_graph_async(
    roots: list[ParsedRequirement],
    cache: Optional[Cache] = None,
    http_client: Optional[httpx.AsyncClient] = None,
    concurrency: int = FETCH_CONCURRENCY,
    *,
    metadata_lookup: Optional[AsyncMetadataLookup] = None,
    versions_lookup: Optional[VersionsLookup] = None,
    versions_concurrency: int = VERSIONS_CONCURRENCY,
    on_assumed_versions: Optional[AssumedVersionsCallback] = None,
) -> DeclaredGraph:
    """
    Declared graph with Assumed versions (see expand_declared_graph), on the network.

    By default metadata comes from recover_metadata (PyPI JSON, then wheel METADATA,
    cached) and release lists from fetch_versions (PyPI Simple API, cached), both on
    the one shared client. Either lookup can be injected instead (tests). Neither
    default lookup raises, so one failure cannot cancel the others.
    """
    if (metadata_lookup is None or versions_lookup is None) and cache is None:
        raise ValueError("cache is required unless both lookups are injected")
    own_client: Optional[httpx.AsyncClient] = None
    if http_client is None and (metadata_lookup is None or versions_lookup is None):
        own_client = http_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
    try:
        if metadata_lookup is None:
            from app.metadata import recover_metadata

            async def metadata_lookup(req: ParsedRequirement) -> MetadataResult:
                return await recover_metadata(req, cache, http_client)

        if versions_lookup is None:
            from app.surgery.versions import fetch_versions

            async def versions_lookup(name: str) -> VersionIndex:
                return await fetch_versions(name, cache, http_client)

        return await expand_declared_graph(
            roots, metadata_lookup, versions_lookup,
            concurrency=concurrency, versions_concurrency=versions_concurrency,
            on_assumed_versions=on_assumed_versions,
        )
    finally:
        if own_client is not None:
            await own_client.aclose()
