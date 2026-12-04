"""
"Suggest a cure": candidate operations from the declared graph and PyPI's file list.

Rules, in this order:
1. Conflict: for each package a requirer's specifier excludes, pin the highest release
   that satisfies every declared requirement on it (all incoming edges) and has a
   wheel for the target.
2. No target wheel: for each other pinned manifest line whose version has no wheel for
   the target (sdist only, or only wheels for other Pythons), pin the lowest later
   release that has one and that its requirers allow; if there is none, remove the pin
   so the resolver may choose.

When a conflict's specifier was read from an Assumed requirer (R4.3, assumed_side
"requirer" or "both"), the reason says so (pip may pick an older requirer that
accepts the current version) and a note names the alternative: pin the requirer.

Prereleases and fully yanked releases are never suggested. A suggestion is not a
verdict: it is built from declared constraints and file names only, and Operate (the
pip dry-run) decides whether the constraints can be satisfied.
"""

from __future__ import annotations

from typing import Optional

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from app.graph import DeclaredGraph
from app.models import Conflict, Operation
from app.surgery.versions import VersionIndex

SUGGEST_LABEL = (
    "A suggestion from declared constraints and PyPI's file list, not a verdict. "
    "Click Operate to check it with the resolver."
)


def incoming_specifier(graph: DeclaredGraph, name: str) -> SpecifierSet:
    """Every declared requirement on `name` in the graph, combined into one set."""
    parts = []
    for source, _ in graph.graph.in_edges(name):
        for edge in graph.graph.edges[source, name]["edges"]:
            if edge.specifier:
                parts.append(edge.specifier)
    try:
        return SpecifierSet(",".join(parts))
    except InvalidSpecifier:
        return SpecifierSet()


def _candidates(index: VersionIndex, spec: SpecifierSet, at_least: Optional[Version] = None) -> list[Version]:
    out = []
    for release in index.releases.values():
        v = release.version
        if not release.target_wheel or release.yanked or v.is_prerelease or v.is_devrelease:
            continue
        if at_least is not None and v < at_least:
            continue
        if spec.contains(v, prereleases=False):
            out.append(v)
    return sorted(out)


def _requirers(graph: DeclaredGraph, name: str) -> str:
    return ", ".join(sorted(source for source, _ in graph.graph.in_edges(name))) or "nothing in this graph"


def _who_allows(graph: DeclaredGraph, name: str) -> str:
    sources = sorted(source for source, _ in graph.graph.in_edges(name))
    return ", ".join(sources) + (" allows" if len(sources) == 1 else " allow")


def _assumed_requirers(name: str, conflicts: list[Conflict]) -> list[Conflict]:
    """Conflicts on `name` whose specifier was read from an Assumed requirer (R4.3), one per requirer."""
    seen: dict[str, Conflict] = {}
    for c in conflicts:
        if c.required == name and c.assumed_side in ("requirer", "both"):
            seen.setdefault(c.requirer, c)
    return list(seen.values())


def _at(c: Conflict) -> str:
    return f"{c.requirer} {c.requirer_version}" if c.requirer_version is not None else c.requirer


def _assumed_requirer_caveat(name: str, conflicts: list[Conflict]) -> str:
    """
    R4.3: the reason must say when the constraint comes from an Assumed requirer: pip
    may pick an older requirer that accepts the current version, so the move may not
    be needed at all.
    """
    assumed = _assumed_requirers(name, conflicts)
    if not assumed:
        return ""
    only = all(c.assumed_side in ("requirer", "both") for c in conflicts if c.required == name)
    at = ", ".join(_at(c) for c in assumed)
    version = assumed[0].pinned_version
    olders = " or ".join(f"an older {c.requirer}" for c in assumed)
    return (f"The constraint comes {'only ' if only else ''}from an assumed version ({at}, not pinned): "
            f"pip may pick {olders} that accepts {name} {version}, so this change may not be needed.")


def _assumed_requirer_alternative(name: str, conflicts: list[Conflict]) -> str:
    assumed = _assumed_requirers(name, conflicts)
    if not assumed:
        return ""
    who = ", ".join(c.requirer for c in assumed)
    return (f"{name}: instead of moving {name}, you can Set pin on {who} to an older release that accepts "
            f"{name} {assumed[0].pinned_version}, then Operate: the resolver decides.")


def suggest_cure(
    graph: DeclaredGraph,
    conflicts: list[Conflict],
    indexes: dict[str, Optional[VersionIndex]],
    errors: Optional[dict[str, str]] = None,
) -> dict:
    """Pure: the suggested operations, one reason per operation, and notes."""
    errors = errors or {}
    operations: list[Operation] = []
    reasons: list[dict] = []
    notes: list[str] = []
    handled: set[str] = set()

    def add(op: Operation, reason: str, index: Optional[VersionIndex]) -> None:
        operations.append(op)
        reasons.append({
            "package": op.package,
            "operation": op.model_dump(),
            "reason": reason,
            "evidence_url": index.url if index else None,
            "fetched_at": index.fetched_at.isoformat() if index and index.fetched_at else None,
        })

    for name in dict.fromkeys(c.required for c in conflicts):
        handled.add(name)
        index = indexes.get(name)
        spec = incoming_specifier(graph, name)
        if index is None:
            notes.append(f"{name}: versions could not be listed ({errors.get(name, 'unknown reason')}); left as is.")
            continue
        caveat = _assumed_requirer_caveat(name, conflicts)
        found = _candidates(index, spec)
        if found:
            best = found[-1]
            add(Operation(kind="set_pin", package=name, new_spec=f"=={best}"),
                f"Highest release that every requirer allows ({spec or 'any version'}, from {_requirers(graph, name)}) "
                f"and that has a wheel for the target." + (f" {caveat}" if caveat else ""), index)
        else:
            notes.append(f"{name}: no release satisfies {spec} with a wheel for the target. "
                         f"Change the requirer instead ({_requirers(graph, name)})." + (f" {caveat}" if caveat else ""))
        alternative = _assumed_requirer_alternative(name, conflicts)
        if alternative:
            notes.append(alternative)

    for node in graph.nodes():
        if not node.is_root or node.pinned_version is None or node.id in handled:
            continue
        index = indexes.get(node.id)
        if index is None:
            notes.append(f"{node.id}: versions could not be listed ({errors.get(node.id, 'unknown reason')}); left as is.")
            continue
        info = index.info(node.pinned_version)
        if info is not None and info.target_wheel:
            continue
        why = "is sdist-only" if info is not None and info.has_sdist and not info.has_wheel else (
            "has no wheel for this Python or platform" if info is not None else "is not listed on PyPI")
        spec = incoming_specifier(graph, node.id)
        found = _candidates(index, spec, at_least=node.pinned_version)
        if found:
            add(Operation(kind="set_pin", package=node.id, new_spec=f"=={found[0]}"),
                f"{node.id}=={node.pinned_version} {why}; {found[0]} is the lowest later release with a wheel for the "
                f"target" + (f" that {_who_allows(graph, node.id)} ({spec})." if len(spec) else "."), index)
        else:
            add(Operation(kind="remove_pin", package=node.id),
                f"{node.id}=={node.pinned_version} {why} and no later release with a wheel for the target fits its "
                f"requirers; removing the pin lets the resolver choose (it may bring the package back).", index)

    return {"operations": [o.model_dump() for o in operations], "reasons": reasons, "notes": notes, "label": SUGGEST_LABEL}