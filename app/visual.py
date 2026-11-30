"""
Visual Language for the autopsy table (R9.1).

One table maps API data to CSS class names and legend labels, so every visual state
is derived from a data field (design.md, "Data-driven visual classes"). The page will
embed VISUAL_LANGUAGE with Jinja's |tojson and the JS will look classes up here
instead of keeping its own mapping.

Node kinds come from the node's `status` in GET /api/patients/{id}. A vulnerable node
is split by severity: if none of its findings carries a known severity it is
"vulnerable-unknown-severity" (grey glow), never treated as critical (R5.5).
Any status this table does not know renders as "unknown" fog, never as healthy
(principle 3: Unknown is never green).
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

SEVERITY_UNKNOWN = "severity unknown"

VISUAL_LANGUAGE: dict[str, dict[str, dict[str, Any]]] = {
    "nodes": {
        "healthy": {
            "classes": ["node-healthy"],
            "label": "Healthy",
            "legend": (
                "Pale bone: pinned, metadata recovered, no conflict and no known OSV "
                "record. Not a guarantee: no OSV record does not mean safe."
            ),
        },
        "vulnerable": {
            "classes": ["node-vuln"],
            "label": "Vulnerable",
            "legend": (
                "Green infection glow: at least one known OSV finding for this exact "
                "version. A known OSV finding is not proof of exploitability."
            ),
        },
        "vulnerable-unknown-severity": {
            "classes": ["node-vuln", "sev-unknown"],
            "label": "Vulnerable (severity unknown)",
            "legend": (
                "Grey glow: known OSV finding whose record gives no severity. Shown as "
                "severity unknown, never as critical."
            ),
        },
        "conflict": {
            "classes": ["node-conflict"],
            "label": "Conflict",
            "legend": (
                "Red artery: a package in this graph declares a requirement that the "
                "pinned version does not satisfy."
            ),
        },
        "unknown": {
            "classes": ["node-unknown"],
            "label": "Unknown",
            "legend": (
                "Fog - Unknown: no evidence. Metadata or OSV status could not be "
                "recovered, or the package is unpinned."
            ),
        },
    },
    "edges": {
        "normal": {
            "classes": ["edge-normal"],
            "label": "Vessel",
            "legend": (
                "Declared requirement whose marker applies to the analysis target "
                "(CPython 3.12, Linux x86_64)."
            ),
        },
        "conflict": {
            "classes": ["edge-conflict"],
            "label": "Torn artery",
            "legend": (
                "The requirer's specifier excludes the version pinned in the manifest."
            ),
        },
    },
}

_DIRECT_NODE_KINDS = {"healthy", "conflict", "unknown"}


def _severity_labels(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]]
) -> list[Optional[str]]:
    entry = (vulnerabilities or {}).get(node.get("id")) or {}
    return [f.get("severity_label") for f in entry.get("findings") or []]


def node_kind(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> str:
    """
    Table key for one node of GET /api/patients/{id}.

    `vulnerabilities` is the payload's top-level "vulnerabilities" dict, where the
    findings and their severity labels live. A vulnerable node with no known severity
    (all "severity unknown", or no finding data available) is
    "vulnerable-unknown-severity".
    """
    status = node.get("status")
    if status == "vulnerable":
        labels = _severity_labels(node, vulnerabilities)
        if any(label and label != SEVERITY_UNKNOWN for label in labels):
            return "vulnerable"
        return "vulnerable-unknown-severity"
    if status in _DIRECT_NODE_KINDS:
        return status
    return "unknown"


def node_classes(
    node: Mapping[str, Any], vulnerabilities: Optional[Mapping[str, Any]] = None
) -> list[str]:
    """CSS classes for one node of GET /api/patients/{id}."""
    return list(VISUAL_LANGUAGE["nodes"][node_kind(node, vulnerabilities)]["classes"])


def edge_kind(edge: Mapping[str, Any]) -> str:
    """Table key for one edge of GET /api/patients/{id} (uses its `conflict` flag)."""
    return "conflict" if edge.get("conflict") is True else "normal"


def edge_classes(edge: Mapping[str, Any]) -> list[str]:
    """CSS classes for one edge of GET /api/patients/{id}."""
    return list(VISUAL_LANGUAGE["edges"][edge_kind(edge)]["classes"])