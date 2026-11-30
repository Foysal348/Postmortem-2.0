"""Unit tests for app/visual.py: the Visual Language table (R9.1)."""

import json

import pytest

from app.visual import (
    SEVERITY_UNKNOWN,
    VISUAL_LANGUAGE,
    edge_classes,
    edge_kind,
    node_classes,
    node_kind,
)

NODE_KINDS = {"healthy", "vulnerable", "vulnerable-unknown-severity", "conflict", "unknown"}
EDGE_KINDS = {"normal", "conflict"}


def _node(node_id="pkg", status="healthy", finding_count=0):
    """A node shaped like graph_json output (fields the table uses, plus neighbours)."""
    return {
        "id": node_id,
        "canonical_name": node_id,
        "version": "1.0",
        "pinned": True,
        "status": status,
        "unknown_reason": None,
        "vulnerable": finding_count > 0,
        "finding_count": finding_count,
        "in_conflict": status == "conflict",
    }


def _vulns(node_id, *severity_labels):
    """A top-level "vulnerabilities" dict shaped like graph_json output."""
    return {
        node_id: {
            "version": "1.0",
            "raw_count": len(severity_labels),
            "dedup_count": len(severity_labels),
            "is_unknown": False,
            "findings": [
                {"ids": [f"GHSA-{i}"], "severity_label": s, "severity_source": "cvss", "advisories": []}
                for i, s in enumerate(severity_labels)
            ],
        }
    }


def _all_copy():
    for section in VISUAL_LANGUAGE.values():
        for entry in section.values():
            yield entry["label"]
            yield entry["legend"]


# --- the table ---------------------------------------------------------------


def test_table_has_exactly_the_agreed_kinds():
    assert set(VISUAL_LANGUAGE["nodes"]) == NODE_KINDS
    assert set(VISUAL_LANGUAGE["edges"]) == EDGE_KINDS


def test_every_entry_has_classes_label_and_legend():
    for section in VISUAL_LANGUAGE.values():
        for entry in section.values():
            assert entry["classes"] and all(isinstance(c, str) and c for c in entry["classes"])
            assert entry["label"].strip()
            assert entry["legend"].strip()


def test_design_class_names():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert nodes["healthy"]["classes"] == ["node-healthy"]
    assert nodes["vulnerable"]["classes"] == ["node-vuln"]
    assert nodes["vulnerable-unknown-severity"]["classes"] == ["node-vuln", "sev-unknown"]
    assert nodes["conflict"]["classes"] == ["node-conflict"]
    assert nodes["unknown"]["classes"] == ["node-unknown"]
    assert VISUAL_LANGUAGE["edges"]["conflict"]["classes"] == ["edge-conflict"]


def test_table_is_json_serializable():
    assert json.loads(json.dumps(VISUAL_LANGUAGE)) == VISUAL_LANGUAGE


def test_unknown_severity_is_never_styled_or_labelled_critical():
    entry = VISUAL_LANGUAGE["nodes"]["vulnerable-unknown-severity"]
    assert not any("critical" in c for c in entry["classes"])
    assert "critical" not in entry["label"].lower()


def test_only_the_healthy_entry_uses_healthy_classes():
    for kind, entry in VISUAL_LANGUAGE["nodes"].items():
        if kind != "healthy":
            assert "node-healthy" not in entry["classes"]


def test_required_honesty_labels():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert "Not a guarantee" in nodes["healthy"]["legend"]
    assert "no OSV record does not mean safe" in nodes["healthy"]["legend"]
    assert "Unknown: no evidence" in nodes["unknown"]["legend"]
    assert "not proof of exploitability" in nodes["vulnerable"]["legend"]


def test_copy_never_claims_safety_death_or_exploitability():
    allowed = "does not mean safe"
    for text in _all_copy():
        lowered = text.lower().replace(allowed, "")
        for word in ("safe", "dead", "exploitable", "will run"):
            assert word not in lowered, f"{word!r} in {text!r}"


# --- node mapping on payload-shaped data ---------------------------------------


@pytest.mark.parametrize("status", ["healthy", "conflict", "unknown"])
def test_direct_statuses_map_to_their_own_kind(status):
    assert node_kind(_node(status=status)) == status


def test_vulnerable_with_known_severity():
    node = _node("flask", "vulnerable", finding_count=2)
    vulns = _vulns("flask", "HIGH", SEVERITY_UNKNOWN)
    assert node_kind(node, vulns) == "vulnerable"
    assert node_classes(node, vulns) == ["node-vuln"]


def test_vulnerable_with_only_unknown_severity_is_grey():
    node = _node("werkzeug", "vulnerable", finding_count=2)
    vulns = _vulns("werkzeug", SEVERITY_UNKNOWN, SEVERITY_UNKNOWN)
    assert node_kind(node, vulns) == "vulnerable-unknown-severity"
    assert node_classes(node, vulns) == ["node-vuln", "sev-unknown"]


def test_vulnerable_without_finding_data_is_not_given_a_severity():
    node = _node("idna", "vulnerable", finding_count=1)
    assert node_kind(node) == "vulnerable-unknown-severity"
    assert node_kind(node, {}) == "vulnerable-unknown-severity"
    assert node_kind(node, _vulns("other-package", "CRITICAL")) == "vulnerable-unknown-severity"


def test_missing_severity_label_counts_as_unknown():
    node = _node("idna", "vulnerable", finding_count=1)
    assert node_kind(node, _vulns("idna", None)) == "vulnerable-unknown-severity"
    assert node_kind(node, _vulns("idna", "")) == "vulnerable-unknown-severity"


def test_conflict_with_findings_stays_conflict():
    node = _node("urllib3", "conflict", finding_count=13)
    assert node_classes(node, _vulns("urllib3", "HIGH")) == ["node-conflict"]


@pytest.mark.parametrize("status", [None, "", "HEALTHY", "resolved", "pending"])
def test_unrecognised_status_is_fog_never_healthy(status):
    node = _node(status="healthy")
    node["status"] = status
    assert node_kind(node) == "unknown"
    assert "node-healthy" not in node_classes(node)


def test_node_classes_returns_a_copy():
    classes = node_classes(_node())
    classes.append("tampered")
    assert VISUAL_LANGUAGE["nodes"]["healthy"]["classes"] == ["node-healthy"]


# --- edge mapping on payload-shaped data ---------------------------------------


def _edge(conflict):
    edge = {
        "source": "requests",
        "target": "urllib3",
        "specifier": "<1.24,>=1.21.1",
        "marker": None,
        "evidence": {"source": "pypi-json", "url": "https://pypi.org/pypi/requests/2.19.0/json"},
    }
    if conflict is not None:
        edge["conflict"] = conflict
    return edge


def test_conflict_edge_is_a_torn_artery():
    assert edge_kind(_edge(True)) == "conflict"
    assert edge_classes(_edge(True)) == ["edge-conflict"]


@pytest.mark.parametrize("flag", [False, None, "true", 1])
def test_only_a_true_conflict_flag_tears_the_artery(flag):
    assert edge_kind(_edge(flag)) == "normal"
    assert edge_classes(_edge(flag)) == ["edge-normal"]