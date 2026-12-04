"""Unit tests for app/visual.py: the Visual Language table (R9.1)."""

import json

import pytest

from app.visual import (
    SEVERITY_UNKNOWN,
    VISUAL_LANGUAGE,
    after_conflict_state,
    after_edge_classes,
    after_edge_kind,
    after_node_classes,
    after_node_kind,
    after_osv_kind,
    after_osv_text,
    after_overlay_classes,
    after_status_lines,
    after_version,
    ecg_state,
    edge_classes,
    edge_kind,
    node_assumed,
    node_classes,
    node_kind,
    node_marker,
    severity_text,
    surgery_edge_classes,
    surgery_edge_kind,
    surgery_node_classes,
    surgery_node_kind,
)

SECTIONS = {
    "nodes": {"healthy", "unpinned-ok", "vulnerable", "vulnerable-unknown-severity", "conflict", "unknown"},
    "markers": {"has-findings", "has-findings-unknown-severity", "assumed", "no-wheel"},
    "edges": {"normal", "conflict", "unknown"},
    "ecg": {"idle", "steady", "survives", "weak", "infected", "arrhythmia"},
    "surgery": {"removed", "impacted", "orphaned", "bystander", "severed"},
    "after": {"changed", "removed", "healed", "closed", "open", "findings", "clean", "osv-unknown", "calm"},
}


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


def _edge(conflict=None, target="urllib3"):
    edge = {
        "source": "requests",
        "target": target,
        "specifier": "<1.24,>=1.21.1",
        "marker": None,
        "evidence": {"source": "pypi-json", "url": "https://pypi.org/pypi/requests/2.19.0/json"},
    }
    if conflict is not None:
        edge["conflict"] = conflict
    return edge


def _payload(*nodes, conflicts=()):
    return {"nodes": list(nodes), "edges": [], "conflicts": list(conflicts), "vulnerabilities": {}}


def _all_copy():
    for section in VISUAL_LANGUAGE.values():
        for entry in section.values():
            yield entry["label"]
            yield entry["legend"]


# --- the table ---------------------------------------------------------------


def test_table_has_exactly_the_agreed_sections_and_kinds():
    assert {name: set(entries) for name, entries in VISUAL_LANGUAGE.items()} == SECTIONS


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
    assert VISUAL_LANGUAGE["markers"]["has-findings"]["classes"] == ["has-findings"]
    assert VISUAL_LANGUAGE["edges"]["conflict"]["classes"] == ["edge-conflict"]
    assert VISUAL_LANGUAGE["edges"]["unknown"]["classes"] == ["edge-unknown"]


def test_status_is_never_shown_by_colour_alone():
    nodes = VISUAL_LANGUAGE["nodes"]
    glyphs = {kind: nodes[kind]["glyph"] for kind in ("healthy", "unpinned-ok", "vulnerable", "conflict", "unknown")}
    assert all(glyphs.values())
    assert len(set(glyphs.values())) == len(glyphs)


def test_table_is_json_serializable():
    assert json.loads(json.dumps(VISUAL_LANGUAGE)) == VISUAL_LANGUAGE


def test_unknown_severity_is_never_styled_or_labelled_critical():
    for entry in (
        VISUAL_LANGUAGE["nodes"]["vulnerable-unknown-severity"],
        VISUAL_LANGUAGE["markers"]["has-findings-unknown-severity"],
    ):
        assert not any("critical" in c for c in entry["classes"])
        assert "critical" not in entry["label"].lower()


def test_only_the_healthy_entry_uses_healthy_classes():
    for name, section in VISUAL_LANGUAGE.items():
        for kind, entry in section.items():
            if (name, kind) != ("nodes", "healthy"):
                assert "node-healthy" not in entry["classes"]


def test_required_honesty_labels():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert "Not a guarantee" in nodes["healthy"]["legend"]
    assert "no OSV record does not mean safe" in nodes["healthy"]["legend"]
    assert "Unknown: no evidence" in nodes["unknown"]["legend"]
    assert "not proof of exploitability" in nodes["vulnerable"]["legend"]
    assert "Not a guarantee" in VISUAL_LANGUAGE["ecg"]["steady"]["legend"]


def test_unknown_legend_no_longer_says_unpinned_means_unknown():
    """Since R10 an unpinned line gets an Assumed version unless none can be chosen."""
    legend = VISUAL_LANGUAGE["nodes"]["unknown"]["legend"]
    assert "or the package is unpinned" not in legend
    assert "no version could be assumed for an unpinned line" in legend


def test_legends_say_the_label_names_the_severity():
    """R9.4: severity is text, not only breathing speed."""
    assert "the label names the worst known severity" in VISUAL_LANGUAGE["nodes"]["vulnerable"]["legend"]
    assert "worst known severity" in VISUAL_LANGUAGE["markers"]["has-findings"]["legend"]
    assert "red glow" in VISUAL_LANGUAGE["markers"]["has-findings"]["legend"]


def test_copy_never_claims_safety_death_or_exploitability():
    allowed = "does not mean safe"
    for text in _all_copy():
        lowered = text.lower().replace(allowed, "")
        for word in ("safe", "dead", "exploitable", "will run"):
            assert word not in lowered, f"{word!r} in {text!r}"


# --- node mapping on payload-shaped data ---------------------------------------


@pytest.mark.parametrize("status", ["healthy", "unpinned-ok", "conflict", "unknown"])
def test_direct_statuses_map_to_their_own_kind(status):
    assert node_kind(_node(status=status)) == status
    assert node_classes(_node(status=status)) == VISUAL_LANGUAGE["nodes"][status]["classes"]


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


def test_vulnerable_nodes_get_no_extra_marker():
    node = _node("flask", "vulnerable", finding_count=2)
    assert node_marker(node, _vulns("flask", "HIGH")) is None


def test_conflict_with_findings_also_shows_the_infection_ring():
    node = _node("urllib3", "conflict", finding_count=13)
    assert node_marker(node, _vulns("urllib3", "HIGH")) == "has-findings"
    assert node_classes(node, _vulns("urllib3", "HIGH")) == ["node-conflict", "has-findings"]


def test_conflict_with_unknown_severity_findings_gets_a_grey_ring():
    node = _node("urllib3", "conflict", finding_count=1)
    vulns = _vulns("urllib3", SEVERITY_UNKNOWN)
    assert node_classes(node, vulns) == ["node-conflict", "has-findings", "sev-unknown"]


def test_unknown_with_findings_keeps_its_fog_and_gets_the_ring():
    node = _node("markupsafe", "unknown", finding_count=1)
    assert node_classes(node, _vulns("markupsafe", "LOW")) == ["node-unknown", "has-findings"]


def test_conflict_without_findings_has_no_ring():
    assert node_classes(_node("requests", "conflict")) == ["node-conflict"]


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


# --- severity as text (R9.4) -----------------------------------------------------


@pytest.mark.parametrize("status, count, labels, expected", [
    ("vulnerable", 2, ("LOW", "HIGH"), "HIGH"),
    ("vulnerable", 2, ("MEDIUM", SEVERITY_UNKNOWN), "MEDIUM"),
    ("vulnerable", 1, (SEVERITY_UNKNOWN,), SEVERITY_UNKNOWN),
    ("vulnerable", 1, (), SEVERITY_UNKNOWN),
    ("conflict", 3, ("CRITICAL",), "CRITICAL"),
    ("conflict", 1, (SEVERITY_UNKNOWN,), SEVERITY_UNKNOWN),
    ("conflict", 0, (), None),
    ("healthy", 0, (), None),
    ("unknown", 1, ("LOW",), "LOW"),
])
def test_severity_text_is_the_worst_known_severity_or_says_unknown(status, count, labels, expected):
    node = _node("a", status, finding_count=count)
    assert severity_text(node, _vulns("a", *labels) if labels else {}) == expected


def test_severity_text_never_invents_critical():
    node = _node("a", "vulnerable", finding_count=1)
    assert severity_text(node, _vulns("a", None)) == SEVERITY_UNKNOWN
    assert severity_text(node, _vulns("other", "CRITICAL")) == SEVERITY_UNKNOWN


# --- assumed versions (R10.2, R10.4) -------------------------------------------


def _assumed(node_id="six", status="unpinned-ok", finding_count=0):
    node = _node(node_id, status, finding_count)
    node.update(pinned=False, version_source="assumed-latest", assumed_spec=">=1.10")
    return node


def test_unpinned_ok_and_assumed_marker_entries():
    entry = VISUAL_LANGUAGE["nodes"]["unpinned-ok"]
    assert entry["classes"] == ["node-unpinned-ok"]
    assert entry["label"] == "Unpinned, assumed OK"
    assert entry["glyph"] not in (VISUAL_LANGUAGE["nodes"]["healthy"]["glyph"], VISUAL_LANGUAGE["nodes"]["unknown"]["glyph"])
    assert "not healthy" in entry["legend"] and "not a guarantee" in entry["legend"]
    assert "pip may pick another version" in entry["legend"]
    marker = VISUAL_LANGUAGE["markers"]["assumed"]
    assert marker["classes"] == ["assumed"] and marker["label"] == "Assumed version"
    assert marker["legend"].startswith("Dashed border: version not pinned in the manifest")
    assert "not pip's resolution" in marker["legend"]


def test_unpinned_ok_breathes_between_healthy_and_the_infected():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert nodes["vulnerable-unknown-severity"]["breath_ms"] < nodes["unpinned-ok"]["breath_ms"] < nodes["healthy"]["breath_ms"]


def test_unpinned_ok_node_gets_its_kind_and_the_dashed_assumed_marker():
    node = _assumed()
    assert node_kind(node) == "unpinned-ok"
    assert node_marker(node) is None
    assert node_assumed(node) is True
    assert node_classes(node) == ["node-unpinned-ok", "assumed"]


@pytest.mark.parametrize("status, findings, labels, expected", [
    ("conflict", 0, (), ["node-conflict", "assumed"]),
    ("conflict", 1, ("HIGH",), ["node-conflict", "has-findings", "assumed"]),
    ("vulnerable", 1, ("HIGH",), ["node-vuln", "assumed"]),
    ("vulnerable", 1, (SEVERITY_UNKNOWN,), ["node-vuln", "sev-unknown", "assumed"]),
    ("unknown", 0, (), ["node-unknown", "assumed"]),
])
def test_assumed_marker_applies_to_every_kind(status, findings, labels, expected):
    node = _assumed("six", status, findings)
    assert node_classes(node, _vulns("six", *labels) if labels else {}) == expected


@pytest.mark.parametrize("source", [None, "pinned", "", "assumed"])
def test_only_assumed_latest_gets_the_marker(source):
    node = _node()
    node["version_source"] = source
    assert node_assumed(node) is False
    assert "assumed" not in node_classes(node)


def test_assumed_status_healthy_still_gets_the_dashed_marker():
    """Defensive: the server never sends this (P15), but a dashed border would still show it."""
    node = _assumed(status="healthy")
    assert node_classes(node) == ["node-healthy", "assumed"]


# --- edge mapping on payload-shaped data ---------------------------------------


def test_conflict_edge_is_a_torn_artery():
    assert edge_kind(_edge(True)) == "conflict"
    assert edge_classes(_edge(True)) == ["edge-conflict"]


@pytest.mark.parametrize("flag", [False, None, "true", 1])
def test_only_a_true_conflict_flag_tears_the_artery(flag):
    assert edge_kind(_edge(flag)) == "normal"
    assert edge_classes(_edge(flag)) == ["edge-normal"]


def test_edge_into_an_unknown_node_is_dotted_amber():
    nodes = {"markupsafe": _node("markupsafe", "unknown")}
    edge = _edge(False, target="markupsafe")
    assert edge_kind(edge, nodes) == "unknown"
    assert edge_classes(edge, nodes) == ["edge-unknown"]


def test_edge_into_a_node_with_unrecognised_status_is_dotted_amber():
    target = _node("odd")
    target["status"] = "pending"
    assert edge_kind(_edge(False, target="odd"), {"odd": target}) == "unknown"


def test_conflict_flag_wins_over_unknown_target():
    nodes = {"urllib3": _node("urllib3", "unknown")}
    assert edge_kind(_edge(True), nodes) == "conflict"


def test_edge_into_a_known_node_is_normal():
    nodes = {"urllib3": _node("urllib3", "vulnerable", finding_count=1)}
    assert edge_kind(_edge(False), nodes) == "normal"


def test_edge_with_unlisted_target_is_normal():
    assert edge_kind(_edge(False, target="ghost"), {}) == "normal"


# --- heart monitor ----------------------------------------------------------


def test_ecg_idle_without_a_patient():
    assert ecg_state(None) == "idle"
    assert ecg_state({}) == "idle"


def test_ecg_steady_only_when_every_node_is_healthy():
    assert ecg_state(_payload(_node("a"), _node("b"))) == "steady"


def test_ecg_weak_when_any_node_is_unknown():
    assert ecg_state(_payload(_node("a"), _node("b", "unknown"))) == "weak"


def test_ecg_weak_when_there_are_no_nodes():
    assert ecg_state(_payload()) == "weak"


def test_ecg_treats_unpinned_ok_like_unknown():
    assert ecg_state(_payload(_node("a"), _assumed("b"))) == "weak"
    assert ecg_state(_payload(_assumed("a"), _assumed("b"))) == "weak"
    assert "assumed version" in VISUAL_LANGUAGE["ecg"]["weak"]["legend"]


def test_ecg_assumed_findings_and_conflicts_keep_their_precedence():
    assert ecg_state(_payload(_assumed("a"), _assumed("b", "vulnerable", 1))) == "infected"
    assert ecg_state(_payload(_assumed("a", "conflict"))) == "arrhythmia"


def test_edge_into_an_unpinned_ok_node_is_normal():
    assert edge_kind(_edge(False, target="six"), {"six": _assumed()}) == "normal"


def test_ecg_infected_when_any_known_finding():
    payload = _payload(_node("a"), _node("b", "unknown"), _node("c", "vulnerable", finding_count=1))
    assert ecg_state(payload) == "infected"


def test_ecg_infected_for_unknown_node_with_findings():
    assert ecg_state(_payload(_node("a", "unknown", finding_count=2))) == "infected"


def test_ecg_arrhythmia_wins_over_everything():
    payload = _payload(
        _node("a", "vulnerable", finding_count=3),
        _node("b", "unknown"),
        _node("requests", "conflict"),
        conflicts=[{"requirer": "requests", "required": "urllib3"}],
    )
    assert ecg_state(payload) == "arrhythmia"


def test_ecg_arrhythmia_from_conflict_list_alone():
    payload = _payload(_node("a"), conflicts=[{"requirer": "a", "required": "b"}])
    assert ecg_state(payload) == "arrhythmia"

# --- breathing periods (graph motion encodes status) ---------------------------


def test_every_node_kind_has_a_breathing_period():
    for kind, entry in VISUAL_LANGUAGE["nodes"].items():
        assert isinstance(entry["breath_ms"], int) and entry["breath_ms"] >= 0, kind


def test_unknown_drifts_instead_of_breathing():
    assert VISUAL_LANGUAGE["nodes"]["unknown"]["breath_ms"] == 0
    for kind in ("healthy", "unpinned-ok", "vulnerable", "vulnerable-unknown-severity", "conflict"):
        assert VISUAL_LANGUAGE["nodes"][kind]["breath_ms"] > 0, kind


def test_more_urgent_status_breathes_faster():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert nodes["conflict"]["breath_ms"] < nodes["vulnerable"]["breath_ms"] < nodes["healthy"]["breath_ms"]


def test_unknown_severity_never_breathes_like_a_known_severity():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert nodes["vulnerable-unknown-severity"]["breath_ms"] > nodes["vulnerable"]["breath_ms"]


# --- force remove (what-if) ----------------------------------------------------

# Shaped like the POST /api/patients/{id}/force-remove response for the demo patient.
FORCE_REMOVE_URLLIB3 = {
    "package": "urllib3",
    "impacted": [{"package": "requests", "specifier": "<1.24,>=1.21.1", "evidence": {"source": "pypi-json"}}],
    "remaining": ["certifi", "requests"],
    "retained_shared": [],
    "orphaned": [],
    "incomplete": False,
    "unknown_involved": [],
    "label": "Hypothetical removal from the declared graph - not a resolver run",
}


def test_surgery_classes():
    surgery = VISUAL_LANGUAGE["surgery"]
    assert surgery["removed"]["classes"] == ["fr-removed"]
    assert surgery["impacted"]["classes"] == ["fr-impacted"]
    assert surgery["orphaned"]["classes"] == ["fr-orphaned"]
    assert surgery["bystander"]["classes"] == ["fr-dimmed"]
    assert surgery["severed"]["classes"] == ["fr-severed"]


def test_surgery_legend_says_it_is_hypothetical():
    assert "unchanged" in VISUAL_LANGUAGE["surgery"]["removed"]["legend"]
    assert "hypothetical" in VISUAL_LANGUAGE["surgery"]["removed"]["label"].lower()


def test_no_surgery_means_no_surgery_classes():
    assert surgery_node_kind("urllib3", None) is None
    assert surgery_node_kind("urllib3", {}) is None
    assert surgery_node_kind("urllib3", {"package": None}) is None
    assert surgery_node_classes("urllib3", None) == []
    assert surgery_edge_kind(_edge(), None) is None
    assert surgery_edge_classes(_edge(), None) == []


def test_surgery_node_kinds_on_the_demo():
    result = FORCE_REMOVE_URLLIB3
    assert surgery_node_kind("urllib3", result) == "removed"
    assert surgery_node_kind("requests", result) == "impacted"
    assert surgery_node_kind("flask", result) == "bystander"
    assert surgery_node_classes("requests", result) == ["fr-impacted"]
    assert surgery_node_classes("flask", result) == ["fr-dimmed"]


def test_orphaned_and_precedence():
    result = {
        "package": "p",
        "impacted": [{"package": "both"}, {"package": "dep"}],
        "orphaned": ["both", "lonely", "p"],
    }
    assert surgery_node_kind("p", result) == "removed"
    assert surgery_node_kind("both", result) == "impacted"
    assert surgery_node_kind("lonely", result) == "orphaned"
    assert surgery_node_kind("other", result) == "bystander"


def test_malformed_surgery_lists_are_ignored():
    result = {"package": "p", "impacted": "requests", "orphaned": "lonely"}
    assert surgery_node_kind("requests", result) == "bystander"
    assert surgery_node_kind("lonely", result) == "bystander"
    assert surgery_node_kind("x", {"package": "p", "impacted": [None, 3, {"package": 5}]}) == "bystander"


def test_surgery_edge_kinds():
    result = FORCE_REMOVE_URLLIB3
    assert surgery_edge_kind(_edge(), result) == "severed"
    assert surgery_edge_classes(_edge(), result) == ["fr-severed"]
    outgoing = {"source": "urllib3", "target": "certifi"}
    assert surgery_edge_kind(outgoing, result) == "removed"
    self_loop = {"source": "urllib3", "target": "urllib3"}
    assert surgery_edge_kind(self_loop, result) == "removed"
    other = {"source": "flask", "target": "jinja2"}
    assert surgery_edge_kind(other, result) == "bystander"
    assert surgery_edge_classes(other, result) == ["fr-dimmed"]


# --- after-state overlay (R7.7) -------------------------------------------------

# Shaped like a passing POST /api/patients/{id}/operations response for Plan A
# plus a removed flask line (only the fields the overlay reads).
OPERATE_PASS = {
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"},
                   {"kind": "remove_pin", "package": "flask", "new_spec": None}],
    "resolution": {"ok": True, "resolved": {"requests": "2.19.0", "urllib3": "1.23", "certifi": "1.0"}},
}


def test_after_classes_and_labels_say_simulation():
    after = VISUAL_LANGUAGE["after"]
    assert after["changed"]["classes"] == ["after-changed"]
    assert after["removed"]["classes"] == ["after-removed"]
    assert after["healed"]["classes"] == ["after-healed"]
    for entry in after.values():
        assert "(simulation)" in entry["label"]
    assert "runtime not tested" in after["changed"]["legend"] and "unchanged" in after["changed"]["legend"]


def test_after_overlay_from_a_passing_operate():
    """**Validates: Requirements 7.7**"""
    urllib3 = {**_node("urllib3", "conflict"), "version": "1.24.1"}
    requests = {**_node("requests", "conflict"), "version": "2.19.0"}
    flask = {**_node("flask", "vulnerable", 4), "version": "0.12.2"}
    assert after_node_kind(urllib3, OPERATE_PASS) == "changed"
    assert after_version("urllib3", OPERATE_PASS) == "1.23"
    assert after_node_classes(urllib3, OPERATE_PASS) == ["after-changed"]
    assert after_node_kind(requests, OPERATE_PASS) == "unchanged"
    assert after_node_classes(requests, OPERATE_PASS) == []
    assert after_node_kind(flask, OPERATE_PASS) == "removed"
    assert after_node_classes(flask, OPERATE_PASS) == ["after-removed"]
    assert after_edge_kind(_edge(conflict=True), OPERATE_PASS) == "healed"
    assert after_edge_classes(_edge(conflict=True), OPERATE_PASS) == ["after-healed"]
    assert after_edge_kind(_edge(conflict=False, target="certifi"), OPERATE_PASS) == "unchanged"
    assert after_edge_classes(_edge(conflict=False, target="certifi"), OPERATE_PASS) == []
    into_flask = {"source": "flask", "target": "jinja2", "conflict": True}
    assert after_edge_kind(into_flask, OPERATE_PASS) == "removed"


@pytest.mark.parametrize("response", [
    None, {}, {"resolution": None},
    {"resolution": {"ok": False, "resolved": None}},
    {"resolution": {"ok": False, "inconclusive": True, "resolved": None}},
    {"resolution": {"ok": "true", "resolved": {"urllib3": "1.23"}}},
    {"resolution": {"ok": True, "resolved": {}}},
    {"resolution": {"ok": True, "resolved": ["urllib3"]}},
])
def test_no_overlay_without_a_constraint_pass(response):
    node = {**_node("urllib3", "conflict"), "version": "1.24.1"}
    assert after_node_kind(node, response) is None
    assert after_node_classes(node, response) == []
    assert after_edge_kind(_edge(conflict=True), response) is None
    assert after_version("urllib3", response) is None


# --- after-surgery state of an organ (R7.8) ----------------------------------------

# Plan C-like: versions change, most after counts are 0, one package has findings, one
# OSV lookup is Unknown, one organ pip keeps at the same version.
PLAN_C = {
    "resolution": {"ok": True, "resolved": {"requests": "2.34.2", "urllib3": "2.8.0", "flask": "3.1.3",
                                            "markupsafe": "3.0.4", "chardet": "3.0.4"}},
    "osv_after": {
        "requests": {"version": "2.34.2", "dedup_count": 2, "is_unknown": False, "worst_severity": "HIGH"},
        "urllib3": {"version": "2.8.0", "dedup_count": 0, "is_unknown": False, "worst_severity": None},
        "flask": {"version": "3.1.3", "dedup_count": 0, "is_unknown": False, "worst_severity": None},
        "markupsafe": {"version": "3.0.4", "dedup_count": None, "is_unknown": True, "worst_severity": None},
        "chardet": {"version": "3.0.4", "dedup_count": 0, "is_unknown": False, "worst_severity": None},
    },
}
PLAN_C_EDGES = [{"source": "requests", "target": "urllib3", "conflict": True},
                {"source": "requests", "target": "chardet", "conflict": False}]


def _at(node_id, status, version, findings=0):
    return {**_node(node_id, status, findings), "version": version}


def test_changed_organs_show_their_after_state_never_the_uploaded_one():
    """**Validates: Requirements 7.8**"""
    requests = _at("requests", "conflict", "2.19.0")
    urllib3 = _at("urllib3", "conflict", "1.24.1")
    flask = _at("flask", "vulnerable", "0.12.2", 4)
    markupsafe = _at("markupsafe", "unknown", "1.0")
    assert after_status_lines(requests, PLAN_C_EDGES, PLAN_C) == [
        "Conflict closed (simulation)", "\u2623 2 known OSV findings: HIGH"]
    assert after_overlay_classes(requests, PLAN_C_EDGES, PLAN_C) == ["after-changed", "after-closed", "after-findings"]
    assert after_status_lines(urllib3, PLAN_C_EDGES, PLAN_C) == [
        "Conflict closed (simulation)", "\u25cb No known OSV record (does not mean safe)"]
    assert after_overlay_classes(urllib3, PLAN_C_EDGES, PLAN_C) == ["after-changed", "after-closed", "after-clean"]
    assert after_status_lines(flask, PLAN_C_EDGES, PLAN_C) == ["\u25cb No known OSV record (does not mean safe)"]
    assert after_overlay_classes(flask, PLAN_C_EDGES, PLAN_C) == ["after-changed", "after-clean"]
    assert after_status_lines(markupsafe, PLAN_C_EDGES, PLAN_C) == ["? OSV status unknown"]
    assert after_overlay_classes(markupsafe, PLAN_C_EDGES, PLAN_C) == ["after-changed", "after-osv-unknown"]
    for lines in (after_status_lines(n, PLAN_C_EDGES, PLAN_C) for n in (requests, urllib3, flask, markupsafe)):
        assert not any("Vulnerable" in line or "Conflict +" in line or "Unknown:" in line for line in lines)


def test_unchanged_organs_keep_their_status_and_are_calm():
    """**Validates: Requirements 7.8**"""
    chardet = _at("chardet", "healthy", "3.0.4")
    assert after_node_kind(chardet, PLAN_C) == "unchanged"
    assert after_status_lines(chardet, PLAN_C_EDGES, PLAN_C) is None
    assert after_overlay_classes(chardet, PLAN_C_EDGES, PLAN_C) == ["after-calm"]
    # Not installed after the surgery: ghosted, no after state of its own.
    gone = _at("itsdangerous", "unknown", "0.24")
    assert after_status_lines(gone, PLAN_C_EDGES, PLAN_C) is None
    assert after_overlay_classes(gone, PLAN_C_EDGES, PLAN_C) == ["after-removed"]


def test_a_closed_conflict_versus_one_the_pass_does_not_close():
    """Same version, conflict closed: the after state replaces the red. A torn artery
    whose other end pip does not install is not shown closed. **Validates: Requirements 7.8**"""
    response = {"resolution": {"ok": True, "resolved": {"requests": "2.19.0", "urllib3": "1.23"}},
                "osv_after": {"requests": {"dedup_count": 1, "is_unknown": False, "worst_severity": None},
                              "urllib3": {"dedup_count": 0, "is_unknown": False, "worst_severity": None}}}
    requests = _at("requests", "conflict", "2.19.0")
    assert after_conflict_state(requests, PLAN_C_EDGES[:1], response) == "closed"
    assert after_status_lines(requests, PLAN_C_EDGES[:1], response) == [
        "Conflict closed (simulation)", "\u2623 1 known OSV finding: severity unknown"]
    assert after_overlay_classes(requests, PLAN_C_EDGES[:1], response) == ["after-closed", "after-findings"]

    into_gone = [{"source": "flask", "target": "urllib3", "conflict": True}]
    unchanged = _at("urllib3", "conflict", "1.23")
    assert after_conflict_state(unchanged, into_gone, response) == "open"
    assert after_status_lines(unchanged, into_gone, response) is None   # keeps its red status
    assert after_overlay_classes(unchanged, into_gone, response) == []
    changed = _at("urllib3", "conflict", "1.24.1")
    assert after_status_lines(changed, into_gone, response) == [
        "\u2716 Conflict not closed (simulation)", "\u25cb No known OSV record (does not mean safe)"]
    assert after_overlay_classes(changed, into_gone, response) == ["after-changed", "after-open", "after-clean"]
    assert after_conflict_state(changed, [], response) == "open"   # no torn artery known: no evidence


def test_after_osv_text_never_guesses():
    """**Validates: Requirements 7.8**"""
    assert after_osv_text({"dedup_count": 1, "is_unknown": False, "worst_severity": "CRITICAL"}) == (
        "\u2623 1 known OSV finding: CRITICAL")
    assert after_osv_text({"dedup_count": 3}) == "\u2623 3 known OSV findings"   # counts only
    assert after_osv_text({"dedup_count": 3, "worst_severity": "made up"}) == "\u2623 3 known OSV findings"
    assert after_osv_text({"dedup_count": 2, "is_unknown": True}) == "? OSV status unknown"
    assert after_osv_text(None) == "? OSV status unknown"
    assert after_osv_kind({"dedup_count": 0}) == "clean"


@pytest.mark.parametrize("response", [
    None, {"resolution": {"ok": False, "resolved": None}, "osv_after": PLAN_C["osv_after"]},
    {"resolution": {"ok": False, "inconclusive": True, "resolved": None}},
])
def test_no_after_state_without_a_constraint_pass(response):
    node = _at("requests", "conflict", "2.19.0")
    assert after_status_lines(node, PLAN_C_EDGES, response) is None
    assert after_overlay_classes(node, PLAN_C_EDGES, response) == []
    assert after_conflict_state(node, PLAN_C_EDGES, response) is None
