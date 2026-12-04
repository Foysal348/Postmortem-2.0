"""
Visual Language for the autopsy table (R9.1).

One table maps API data to CSS class names and legend labels, so every visual state
is derived from a data field (design.md, "Data-driven visual classes"). The page
embeds VISUAL_LANGUAGE with Jinja's |tojson and renders the legend from it; the JS
reads the same table and mirrors the small helpers below instead of keeping its own
mapping (app/static/js/app.js: nodeKind, ecgStateFor).

Sections:
- nodes:   one entry per node kind, from the node's `status` in GET /api/patients/{id}.
           A vulnerable node with no known severity is "vulnerable-unknown-severity"
           (grey glow), never treated as critical (R5.5). "unpinned-ok" is the best
           an organ with an Assumed version can reach (R10.4): styled between healthy
           and unknown, never healthy. Any status this table does not know renders as
           "unknown" fog, never as healthy (Unknown is never green).
- markers: extra classes. A conflict or unknown node that also has OSV findings gets
           the "has-findings" infection ring, so neither fact is lost. Any node whose
           version_source is "assumed-latest" also gets "assumed" (dashed border,
           R10.2), whatever its kind; see node_assumed(). A pinned node whose
           target_wheel is False gets "no-wheel" (R2.13), whatever its kind; see
           node_no_wheel().
- edges:   "conflict" (the edge's conflict flag), else "unknown" (target node is
           Unknown), else "normal".
- ecg:     heart monitor states for the whole patient, see ecg_state(). "survives" is
           only shown by the operating theatre after a constraint pass; ecg_state()
           never returns it, because the uploaded patient itself is unchanged.
- surgery: what-if classes after POST /api/patients/{id}/force-remove, see
           surgery_node_kind() and surgery_edge_kind(). Nothing changes on the
           server; the page only redraws the declared graph.
- after:   the after-state overlay (R7.7) after an Operate that passed the resolver,
           see after_node_kind() and after_edge_kind(). Decided only from the POST
           /operations response's resolution.resolved (the set pip accepted):
           "changed" when pip picked another version than the organ shows,
           "removed" when the organ is not in that set (for example after Remove pin),
           "healed" for a torn artery whose two ends are both in that set. A pip
           success means every installed package's requirements are met by the
           installed set for the target, so that conflict is closed; no specifier is
           re-evaluated here. A failed or inconclusive surgery gives no overlay.
           R7.8: a changed organ, or one whose conflict that pass closed, shows its
           after state instead of the uploaded status (after_status_lines,
           after_overlay_classes): "closed" or "open" for its conflict, and
           "findings", "clean" or "osv-unknown" from osv_after for the version pip
           picked. Organs pip kept at the same version are "calm" (status kept).

nodes[*].breath_ms is the organ's breathing period on the graph: a shorter period
means a more urgent status. 0 means no breath: Unknown organs drift in fog instead.
A vulnerable organ breathes by its worst known severity
(nodes["vulnerable"]["breath_by_severity"], see node_breath_ms): critical and high
fastest, moderate and low slower. Unknown severity breathes slower than any known
severity, never like an emergency. Unpinned-ok organs breathe slowly, a little
faster than healthy ones. Healthy organs are the calmest: the slowest
period, a shallower breath on the graph and the dimmest styling, so the eye goes to
conflicts and critical or high findings first (node_urgent marks those).
Motion is never the only carrier: severity_text gives the worst known severity
("HIGH", or "severity unknown") that node labels and the organ list print (R9.4).
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

SEVERITY_UNKNOWN = "severity unknown"

VISUAL_LANGUAGE: dict[str, dict[str, dict[str, Any]]] = {
    "nodes": {
        "healthy": {
            "classes": ["node-healthy"],
            "label": "Healthy",
            "breath_ms": 12000,
            "glyph": "\u25cb",
            "legend": (
                "Dim and almost still: pinned, metadata recovered, no conflict and no "
                "known OSV record. Not a guarantee: no OSV record does not mean safe."
            ),
        },
        "unpinned-ok": {
            "classes": ["node-unpinned-ok"],
            "label": "Unpinned, assumed OK",
            "breath_ms": 9000,
            "glyph": "\u25cc",
            "legend": (
                "Dashed and dim: not healthy. Not pinned, so the slab examined the newest "
                "version the specifier allows and found no conflict and no known OSV "
                "record. pip may pick another version; not a guarantee."
            ),
        },
        "vulnerable": {
            "classes": ["node-vuln"],
            "label": "Vulnerable",
            "breath_ms": 3200,
            # Worst known severity -> breathing period in ms (see node_breath_ms).
            "breath_by_severity": {"CRITICAL": 1300, "HIGH": 1800, "MODERATE": 3200, "MEDIUM": 3200, "LOW": 4400},
            "glyph": "\u2623",
            "legend": (
                "Green infection glow on a hexagon (green means infected here, never "
                "healthy): at least one known OSV finding for this exact "
                "version, and the label names the worst known severity. Critical and "
                "high glow brighter and breathe faster. A known OSV finding is not proof "
                "of exploitability."
            ),
        },
        "vulnerable-unknown-severity": {
            "classes": ["node-vuln", "sev-unknown"],
            "label": "Vulnerable (severity unknown)",
            "breath_ms": 5600,
            "glyph": "\u2623",
            "legend": (
                "Grey glow: known OSV finding whose record gives no severity. Shown as "
                "severity unknown, never as critical, and it breathes slower than "
                "any known severity."
            ),
        },
        "conflict": {
            "classes": ["node-conflict"],
            "label": "Conflict",
            "breath_ms": 1800,
            "glyph": "\u2716",
            "legend": (
                "Red artery: a package in this graph declares a requirement that the "
                "pinned version does not satisfy."
            ),
        },
        "unknown": {
            "classes": ["node-unknown"],
            "label": "Unknown",
            "breath_ms": 0,
            "glyph": "?",
            "legend": (
                "Fog - Unknown: no evidence. Metadata or OSV status could not be "
                "recovered, or no version could be assumed for an unpinned line."
            ),
        },
    },
    "markers": {
        "has-findings": {
            "classes": ["has-findings"],
            "label": "Also infected",
            "legend": (
                "A conflict or unknown organ that also has known OSV findings: its label "
                "adds \u2623 findings and the worst known severity. A conflict keeps its "
                "red glow; an unknown organ gets a green ring. Not proof of "
                "exploitability."
            ),
        },
        "has-findings-unknown-severity": {
            "classes": ["has-findings", "sev-unknown"],
            "label": "Also infected (severity unknown)",
            "legend": (
                "The same when no finding gives a severity: the label says severity "
                "unknown, and an unknown organ's ring is grey. Never treated as critical."
            ),
        },
        "assumed": {
            "classes": ["assumed"],
            "label": "Assumed version",
            "legend": (
                "Dashed border: version not pinned in the manifest; the newest release "
                "allowed by the declared specifier, with a CPython 3.12 Linux wheel. An "
                "assumption, not pip's resolution."
            ),
        },
        "no-wheel": {
            "classes": ["no-wheel"],
            "label": "No wheel for the target",
            "glyph": "\u2298",
            "legend": (
                "\u2298 in the label and a dashed red outline: PyPI's file list for this pinned "
                "version has no wheel for CPython 3.12 manylinux2014_x86_64, so pip cannot "
                "install that version there. The status is unchanged; a release with no "
                "wheel at all is Unknown instead."
            ),
        },
    },
    "edges": {
        "normal": {
            "classes": ["edge-normal"],
            "label": "Vessel",
            "legend": (
                "Declared requirement whose marker applies to the analysis target "
                "named at the top of the page."
            ),
        },
        "conflict": {
            "classes": ["edge-conflict"],
            "label": "Torn artery",
            "legend": (
                "The requirer's specifier excludes the version pinned in the manifest."
            ),
        },
        "unknown": {
            "classes": ["edge-unknown"],
            "label": "Fogged vessel",
            "legend": (
                "Dotted amber: the required package is Unknown: no evidence, so this "
                "requirement cannot be checked."
            ),
        },
    },
    "surgery": {
        "removed": {
            "classes": ["fr-removed"],
            "label": "Cut out (hypothetical)",
            "legend": (
                "Ghosted, dashed organ or vessel: the package you force-removed and its "
                "own requirements. A what-if on this page only; the server and your "
                "manifest are unchanged."
            ),
        },
        "impacted": {
            "classes": ["fr-impacted"],
            "label": "Would bleed",
            "legend": (
                "Thick red outline, plus a short shake when motion is allowed: this "
                "package declares the removed one as a requirement."
            ),
        },
        "orphaned": {
            "classes": ["fr-orphaned"],
            "label": "Orphaned",
            "legend": (
                "Dashed amber outline: a requirement of the removed package that no "
                "other package listed in the manifest still reaches."
            ),
        },
        "bystander": {
            "classes": ["fr-dimmed"],
            "label": "Unaffected",
            "legend": (
                "Dimmed: does not declare the removed package and is not orphaned "
                "by its removal."
            ),
        },
        "severed": {
            "classes": ["fr-severed"],
            "label": "Severed vessel",
            "legend": "Dashed red vessel: a declared requirement on the removed package.",
        },
    },
    "after": {
        "changed": {
            "classes": ["after-changed"],
            "label": "New version (simulation)",
            "legend": (
                "Pale cyan outline and \u2192 version: the version pip picked in the last "
                "Operate that passed, and its status line names the known OSV findings "
                "for that version. Constraints satisfied - runtime not tested; your "
                "manifest is unchanged."
            ),
        },
        "closed": {
            "classes": ["after-closed"],
            "label": "Conflict closed (simulation)",
            "legend": (
                "Pale cyan instead of red: every torn artery of this organ joins two "
                "packages pip installed together, so the resolver satisfied it. A "
                "constraint pass, not proof the app runs."
            ),
        },
        "open": {
            "classes": ["after-open"],
            "label": "Conflict not closed (simulation)",
            "glyph": "\u2716",
            "legend": (
                "Stays red: a torn artery of this organ does not join two installed "
                "packages, so pip's pass is no evidence that it is closed."
            ),
        },
        "findings": {
            "classes": ["after-findings"],
            "label": "Known OSV findings after the surgery (simulation)",
            "glyph": "\u2623",
            "text": "known OSV finding",
            "text_many": "known OSV findings",
            "legend": (
                "Green halo inside the cyan outline: OSV lists findings for the version "
                "pip picked; the label gives the count after alias dedup and the worst "
                "known severity. Not proof of exploitability."
            ),
        },
        "clean": {
            "classes": ["after-clean"],
            "label": "No known OSV record after the surgery (simulation)",
            "glyph": "\u25cb",
            "text": "No known OSV record (does not mean safe)",
            "legend": (
                "No halo: OSV lists no record for the version pip picked. Not a "
                "guarantee: no OSV record does not mean safe."
            ),
        },
        "osv-unknown": {
            "classes": ["after-osv-unknown"],
            "label": "OSV status unknown after the surgery (simulation)",
            "glyph": "?",
            "text": "OSV status unknown",
            "legend": (
                "Fog inside the cyan outline: the OSV lookup for the version pip picked "
                "gave no answer. Unknown, never healthy."
            ),
        },
        "calm": {
            "classes": ["after-calm"],
            "label": "Not changed by the surgery (simulation)",
            "legend": (
                "Faded and still: pip kept the same version, so the status line is the "
                "uploaded one and still applies."
            ),
        },
        "removed": {
            "classes": ["after-removed"],
            "label": "Not installed (simulation)",
            "legend": (
                "Ghosted organ or vessel: not in the set pip picked, for example after "
                "Remove pin. Only pip's dry-run says so; nothing was uninstalled."
            ),
        },
        "healed": {
            "classes": ["after-healed"],
            "label": "Closed artery (simulation)",
            "legend": (
                "Solid pale cyan vessel: a torn artery whose two packages are both in "
                "the set pip accepted, so the resolver found versions that satisfy it. "
                "Not proof the app runs."
            ),
        },
    },
    "ecg": {
        "idle": {
            "classes": ["ecg-idle"],
            "label": "Waiting for a patient",
            "legend": "Dim, flat trace: nobody is on the slab yet.",
        },
        "steady": {
            "classes": ["ecg-steady"],
            "label": "Steady",
            "legend": (
                "Even rhythm: no conflicts, no unknowns and no known OSV records. "
                "Not a guarantee."
            ),
        },
        "survives": {
            "classes": ["ecg-survives"],
            "label": "Survives the surgery",
            "legend": (
                "Pale cyan, even trace after Operate: the planned edit passes the "
                "resolver's constraints. A simulation: runtime not tested, and the "
                "uploaded manifest is unchanged."
            ),
        },
        "weak": {
            "classes": ["ecg-weak"],
            "label": "Weak signal",
            "legend": (
                "Faint, shallow beats: at least one organ is Unknown: no evidence, or "
                "only examined at an assumed version (unpinned-ok, not pinned)."
            ),
        },
        "infected": {
            "classes": ["ecg-infected"],
            "label": "Fever",
            "legend": (
                "Fast, uneven beats: at least one known OSV finding. Not proof of "
                "exploitability."
            ),
        },
        "arrhythmia": {
            "classes": ["ecg-arrhythmia"],
            "label": "Arrhythmia",
            "legend": (
                "Erratic, near-flat trace with sudden spikes: at least one conflict "
                "(torn artery)."
            ),
        },
    },
}

_DIRECT_NODE_KINDS = {"healthy", "unpinned-ok", "conflict", "unknown"}
ASSUMED_SOURCE = "assumed-latest"


def _severity_labels(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]]
) -> list[Optional[str]]:
    entry = (vulnerabilities or {}).get(node.get("id")) or {}
    return [f.get("severity_label") for f in entry.get("findings") or []]


def _has_known_severity(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]]
) -> bool:
    return any(
        label and label != SEVERITY_UNKNOWN
        for label in _severity_labels(node, vulnerabilities)
    )


def _has_findings(node: Mapping[str, Any]) -> bool:
    count = node.get("finding_count")
    return node.get("vulnerable") is True or (isinstance(count, int) and count > 0)


def node_kind(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> str:
    """
    Table key (VISUAL_LANGUAGE["nodes"]) for one node of GET /api/patients/{id}.

    `vulnerabilities` is the payload's top-level "vulnerabilities" dict, where the
    findings and their severity labels live. A vulnerable node with no known severity
    (all "severity unknown", or no finding data available) is
    "vulnerable-unknown-severity".
    """
    status = node.get("status")
    if status == "vulnerable":
        if _has_known_severity(node, vulnerabilities):
            return "vulnerable"
        return "vulnerable-unknown-severity"
    if status in _DIRECT_NODE_KINDS:
        return status
    return "unknown"


def node_marker(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> Optional[str]:
    """Table key (VISUAL_LANGUAGE["markers"]) for a conflict/unknown node with findings."""
    if node_kind(node, vulnerabilities) not in ("conflict", "unknown"):
        return None
    if not _has_findings(node):
        return None
    if _has_known_severity(node, vulnerabilities):
        return "has-findings"
    return "has-findings-unknown-severity"


def node_assumed(node: Mapping[str, Any]) -> bool:
    """
    True when the node's version is Assumed (version_source "assumed-latest", R10.2),
    whatever its kind. It then also gets the "assumed" marker (dashed border).
    """
    return node.get("version_source") == ASSUMED_SOURCE


def node_no_wheel(node: Mapping[str, Any]) -> bool:
    """
    R2.13: True when the node's `target_wheel` is exactly False (PyPI lists files for
    the pinned version, none of them a wheel for the target). None or a missing field
    means not known and gives no marker; neither does any other value.
    """
    return node.get("target_wheel") is False


def node_classes(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> list[str]:
    """
    CSS classes for one node of GET /api/patients/{id}: the kind's classes, then the
    findings marker (node_marker), then the "assumed" marker (node_assumed), then the
    "no-wheel" marker (node_no_wheel).
    """
    markers = VISUAL_LANGUAGE["markers"]
    classes = list(VISUAL_LANGUAGE["nodes"][node_kind(node, vulnerabilities)]["classes"])
    marker = node_marker(node, vulnerabilities)
    if marker is not None:
        classes += markers[marker]["classes"]
    if node_assumed(node):
        classes += markers["assumed"]["classes"]
    if node_no_wheel(node):
        classes += markers["no-wheel"]["classes"]
    return classes


# Worst first. MEDIUM is an alias some records use for MODERATE.
SEVERITY_ORDER = ("CRITICAL", "HIGH", "MODERATE", "MEDIUM", "LOW")
URGENT_SEVERITIES = ("CRITICAL", "HIGH")


def worst_severity_label(labels: Iterable[Optional[str]]) -> Optional[str]:
    """The worst known label among finding severity labels (SEVERITY_ORDER), or None."""
    present = set(labels)
    for label in SEVERITY_ORDER:
        if label in present:
            return label
    return None


def worst_severity(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> Optional[str]:
    """The worst known severity label among the node's findings, or None."""
    return worst_severity_label(_severity_labels(node, vulnerabilities))


def severity_text(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> Optional[str]:
    """
    The worst known OSV severity as text for labels (R9.4): the label ("HIGH"), or
    "severity unknown" when the node has findings but none gives a known severity,
    or None when it has no findings. A still frame or reduced motion then loses no
    severity information.
    """
    worst = worst_severity(node, vulnerabilities)
    if worst is not None:
        return worst
    if _has_findings(node) or node.get("status") == "vulnerable":
        return SEVERITY_UNKNOWN
    return None


def node_breath_ms(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> int:
    """
    Breathing period on the graph in ms; 0 means no breath (Unknown drifts in fog).
    A vulnerable organ breathes by its worst known severity. A conflict organ that is
    also infected takes the faster of the two periods.
    """
    nodes = VISUAL_LANGUAGE["nodes"]
    kind = node_kind(node, vulnerabilities)
    base = nodes[kind]["breath_ms"]
    by_severity = nodes["vulnerable"]["breath_by_severity"]
    severity = worst_severity(node, vulnerabilities)
    if kind == "vulnerable" and severity in by_severity:
        return by_severity[severity]
    if kind == "conflict" and severity in by_severity:
        return min(base, by_severity[severity])
    return base


def node_urgent(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> bool:
    """Organs that should draw the eye first: conflicts, and critical or high findings."""
    kind = node_kind(node, vulnerabilities)
    if kind == "conflict":
        return True
    return kind == "vulnerable" and worst_severity(node, vulnerabilities) in URGENT_SEVERITIES


def edge_kind(
    edge: Mapping[str, Any], nodes_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None
) -> str:
    """
    Table key (VISUAL_LANGUAGE["edges"]) for one edge of GET /api/patients/{id}.
    A true conflict flag wins; otherwise an edge into an Unknown node is "unknown".
    """
    if edge.get("conflict") is True:
        return "conflict"
    target = (nodes_by_id or {}).get(edge.get("target"))
    if target is not None and node_kind(target) == "unknown":
        return "unknown"
    return "normal"


def edge_classes(
    edge: Mapping[str, Any], nodes_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None
) -> list[str]:
    """CSS classes for one edge of GET /api/patients/{id}."""
    return list(VISUAL_LANGUAGE["edges"][edge_kind(edge, nodes_by_id)]["classes"])


def ecg_state(payload: Optional[Mapping[str, Any]]) -> str:
    """
    Heart monitor state (VISUAL_LANGUAGE["ecg"]) for a whole GET /api/patients/{id}
    payload. Precedence: conflicts > known OSV findings > anything not healthy.
    "steady" only when every node is healthy; an unpinned-ok (Assumed) organ counts
    like Unknown, so it gives "weak", never "steady".
    """
    if not payload:
        return "idle"
    nodes = payload.get("nodes") or []
    if payload.get("conflicts") or any(n.get("status") == "conflict" for n in nodes):
        return "arrhythmia"
    if any(_has_findings(n) or n.get("status") == "vulnerable" for n in nodes):
        return "infected"
    if not nodes or any(n.get("status") != "healthy" for n in nodes):
        return "weak"
    return "steady"

# --- force remove (what-if) ------------------------------------------------------


def _removed_package(result: Optional[Mapping[str, Any]]) -> Optional[str]:
    if not result:
        return None
    package = result.get("package")
    return package if isinstance(package, str) else None


def _impacted_ids(result: Mapping[str, Any]) -> set[str]:
    impacted = result.get("impacted")
    if not isinstance(impacted, list):
        return set()
    return {
        d["package"]
        for d in impacted
        if isinstance(d, Mapping) and isinstance(d.get("package"), str)
    }


def surgery_node_kind(node_id: str, result: Optional[Mapping[str, Any]]) -> Optional[str]:
    """
    Table key (VISUAL_LANGUAGE["surgery"]) for one node, given a force-remove response.
    None when no force remove is active. Precedence: removed > impacted > orphaned.
    """
    removed = _removed_package(result)
    if removed is None:
        return None
    if node_id == removed:
        return "removed"
    if node_id in _impacted_ids(result):
        return "impacted"
    orphaned = result.get("orphaned")
    if isinstance(orphaned, list) and node_id in orphaned:
        return "orphaned"
    return "bystander"


def surgery_node_classes(node_id: str, result: Optional[Mapping[str, Any]]) -> list[str]:
    kind = surgery_node_kind(node_id, result)
    return [] if kind is None else list(VISUAL_LANGUAGE["surgery"][kind]["classes"])


def surgery_edge_kind(
    edge: Mapping[str, Any], result: Optional[Mapping[str, Any]]
) -> Optional[str]:
    """
    Table key for one edge, given a force-remove response. Edges leaving the removed
    package are ghosted with it ("removed"); edges into it are "severed".
    """
    removed = _removed_package(result)
    if removed is None:
        return None
    if edge.get("source") == removed:
        return "removed"
    if edge.get("target") == removed:
        return "severed"
    return "bystander"


def surgery_edge_classes(
    edge: Mapping[str, Any], result: Optional[Mapping[str, Any]]
) -> list[str]:
    kind = surgery_edge_kind(edge, result)
    return [] if kind is None else list(VISUAL_LANGUAGE["surgery"][kind]["classes"])


# --- after-state overlay (R7.7) ----------------------------------------------------


def _after_resolved(response: Optional[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """resolution.resolved of a POST /operations response that passed, else None."""
    if not isinstance(response, Mapping):
        return None
    resolution = response.get("resolution")
    if not isinstance(resolution, Mapping) or resolution.get("ok") is not True:
        return None
    resolved = resolution.get("resolved")
    if not isinstance(resolved, Mapping) or not resolved:
        return None
    return resolved


def after_version(node_id: str, response: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The version pip picked for this organ, or None (no overlay, or not installed)."""
    resolved = _after_resolved(response)
    if resolved is None or not isinstance(node_id, str):
        return None
    version = resolved.get(node_id)
    return version if isinstance(version, str) else None


def after_node_kind(
    node: Mapping[str, Any], response: Optional[Mapping[str, Any]]
) -> Optional[str]:
    """
    Table key (VISUAL_LANGUAGE["after"]) for one node, "unchanged", or None when the
    response gives no overlay (failed, inconclusive, or no resolved set).
    """
    resolved = _after_resolved(response)
    if resolved is None:
        return None
    version = after_version(node.get("id"), response)
    if version is None:
        return "removed"
    return "changed" if version != node.get("version") else "unchanged"


def after_node_classes(
    node: Mapping[str, Any], response: Optional[Mapping[str, Any]]
) -> list[str]:
    kind = after_node_kind(node, response)
    entry = VISUAL_LANGUAGE["after"].get(kind) if kind is not None else None
    return list(entry["classes"]) if entry else []


def after_edge_kind(
    edge: Mapping[str, Any], response: Optional[Mapping[str, Any]]
) -> Optional[str]:
    """
    "removed" when either end is not in the resolved set, "healed" for a torn artery
    with both ends in it, else "unchanged"; None when there is no overlay.
    """
    if _after_resolved(response) is None:
        return None
    if after_version(edge.get("source"), response) is None or after_version(edge.get("target"), response) is None:
        return "removed"
    return "healed" if edge.get("conflict") is True else "unchanged"


def after_edge_classes(
    edge: Mapping[str, Any], response: Optional[Mapping[str, Any]]
) -> list[str]:
    kind = after_edge_kind(edge, response)
    entry = VISUAL_LANGUAGE["after"].get(kind) if kind is not None else None
    return list(entry["classes"]) if entry else []


# --- after-surgery state of an organ (R7.8) ------------------------------------------
# While the overlay is on, an organ whose version pip changed, or whose conflict pip's
# pass closed, shows its after state instead of the uploaded status: "Conflict closed"
# and the known OSV findings for the version pip picked (osv_after in the same
# response). An organ pip kept at the same version keeps its uploaded status, faded
# ("calm"), unless it is still in a conflict the pass does not show closed ("open").


def after_conflict_state(
    node: Mapping[str, Any], edges: Optional[list], response: Optional[Mapping[str, Any]]
) -> Optional[str]:
    """
    "closed" when the organ is a conflict, pip installs it, and every torn artery
    touching it is healed (after_edge_kind); "open" when it is an installed conflict
    organ and any of them is not (or none is known); None otherwise.
    """
    if node_kind(node) != "conflict" or after_version(node.get("id"), response) is None:
        return None
    node_id = node.get("id")
    torn = [
        e for e in edges or []
        if isinstance(e, Mapping) and e.get("conflict") is True
        and node_id in (e.get("source"), e.get("target"))
    ]
    if torn and all(after_edge_kind(e, response) == "healed" for e in torn):
        return "closed"
    return "open"


def after_osv_entry(node_id: Any, response: Optional[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """osv_after[node_id] of the response, or None."""
    if not isinstance(response, Mapping) or not isinstance(node_id, str):
        return None
    osv_after = response.get("osv_after")
    entry = osv_after.get(node_id) if isinstance(osv_after, Mapping) else None
    return entry if isinstance(entry, Mapping) else None


def _after_count(entry: Optional[Mapping[str, Any]]) -> Optional[int]:
    if entry is None or entry.get("is_unknown") is True:
        return None
    count = entry.get("dedup_count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        return None
    return count


def after_osv_kind(entry: Optional[Mapping[str, Any]]) -> str:
    """Table key for an osv_after entry: "findings", "clean" or "osv-unknown"."""
    count = _after_count(entry)
    if count is None:
        return "osv-unknown"
    return "findings" if count > 0 else "clean"


def after_osv_text(entry: Optional[Mapping[str, Any]]) -> str:
    """
    The after-state OSV line: "\u2623 2 known OSV findings: HIGH" (worst_severity from
    the server; "severity unknown" when it says none is known; no suffix when the
    field is absent), "\u25cb No known OSV record (does not mean safe)", or
    "? OSV status unknown".
    """
    after = VISUAL_LANGUAGE["after"]
    kind = after_osv_kind(entry)
    entry_ = after[kind]
    if kind != "findings":
        return entry_["glyph"] + " " + entry_["text"]
    count = _after_count(entry)
    text = f"{entry_['glyph']} {count} {entry_['text'] if count == 1 else entry_['text_many']}"
    worst = entry.get("worst_severity")
    if worst in SEVERITY_ORDER:
        text += ": " + worst
    elif "worst_severity" in entry and worst is None:
        text += ": " + SEVERITY_UNKNOWN
    return text


def after_status_lines(
    node: Mapping[str, Any], edges: Optional[list], response: Optional[Mapping[str, Any]]
) -> Optional[list[str]]:
    """
    The label lines that replace the uploaded status while the overlay is on, or None
    when the uploaded status stays (no overlay, not installed, or same version with no
    closed conflict).
    """
    kind = after_node_kind(node, response)
    if kind not in ("changed", "unchanged"):
        return None
    conflict = after_conflict_state(node, edges, response)
    if kind == "unchanged" and conflict != "closed":
        return None
    after = VISUAL_LANGUAGE["after"]
    lines = []
    if conflict == "closed":
        lines.append(after["closed"]["label"])
    elif conflict == "open":
        lines.append(after["open"]["glyph"] + " " + after["open"]["label"])
    lines.append(after_osv_text(after_osv_entry(node.get("id"), response)))
    return lines


def after_overlay_classes(
    node: Mapping[str, Any], edges: Optional[list], response: Optional[Mapping[str, Any]]
) -> list[str]:
    """
    Every after-state class for one organ while the overlay is on. An organ with
    after_status_lines replaces its status classes with these; the rest keep theirs.
    """
    after = VISUAL_LANGUAGE["after"]
    kind = after_node_kind(node, response)
    if kind is None:
        return []
    if kind == "removed":
        return list(after["removed"]["classes"])
    conflict = after_conflict_state(node, edges, response)
    if after_status_lines(node, edges, response) is None:
        return [] if conflict == "open" else list(after["calm"]["classes"])
    classes = list(after["changed"]["classes"]) if kind == "changed" else []
    if conflict is not None:
        classes += after[conflict]["classes"]
    classes += after[after_osv_kind(after_osv_entry(node.get("id"), response))]["classes"]
    return classes
