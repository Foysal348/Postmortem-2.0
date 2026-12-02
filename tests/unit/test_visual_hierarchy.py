# Visual hierarchy (judge C): healthy organs are the calmest objects on the slab,
# conflicts and critical or high findings draw the eye, and breathing speed follows
# severity. Also the footer's demo hint and links.

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.visual import (
    SEVERITY_UNKNOWN,
    VISUAL_LANGUAGE,
    node_breath_ms,
    node_urgent,
    worst_severity,
)

APP = Path(__file__).resolve().parents[2] / "app"
GRAPH_JS = (APP / "static" / "js" / "graph.js").read_text(encoding="utf-8")
CSS = (APP / "static" / "css" / "app.css").read_text(encoding="utf-8")
HTML = (APP / "templates" / "index.html").read_text(encoding="utf-8")
NODES = VISUAL_LANGUAGE["nodes"]
BY_SEVERITY = NODES["vulnerable"]["breath_by_severity"]


def _node(status, findings=0):
    return {"id": "a", "status": status, "finding_count": findings, "vulnerable": findings > 0}


def _vulns(*labels):
    return {"a": {"findings": [{"ids": [f"X-{i}"], "severity_label": s} for i, s in enumerate(labels)]}}


def _breath(label):
    return node_breath_ms(_node("vulnerable", 1), _vulns(label))


def test_worse_severity_breathes_faster():
    assert _breath("CRITICAL") < _breath("HIGH") < _breath("MODERATE") < _breath("LOW")
    assert _breath("MEDIUM") == _breath("MODERATE")


def test_unknown_severity_breathes_slowest_of_the_infected():
    unknown = node_breath_ms(_node("vulnerable", 1), _vulns(SEVERITY_UNKNOWN))
    assert unknown == NODES["vulnerable-unknown-severity"]["breath_ms"]
    assert unknown > max(BY_SEVERITY.values())


def test_healthy_is_the_calmest_breathing_organ():
    periods = [e["breath_ms"] for e in NODES.values() if e["breath_ms"] > 0] + list(BY_SEVERITY.values())
    assert NODES["healthy"]["breath_ms"] == max(periods)
    depth = float(re.search(r"var BREATH_DEPTH = ([0-9.]+);", GRAPH_JS).group(1))
    still = float(re.search(r"var STILL_DEPTH = ([0-9.]+);", GRAPH_JS).group(1))
    assert 0 < still < depth / 2
    assert 'depth: kind === "healthy" ? STILL_DEPTH : BREATH_DEPTH,' in GRAPH_JS


def test_the_worst_finding_sets_the_pace():
    vulns = _vulns("LOW", SEVERITY_UNKNOWN, "HIGH")
    assert worst_severity(_node("vulnerable", 3), vulns) == "HIGH"
    assert node_breath_ms(_node("vulnerable", 3), vulns) == BY_SEVERITY["HIGH"]


def test_conflict_is_fast_and_an_infected_conflict_takes_the_faster_period():
    assert NODES["conflict"]["breath_ms"] <= BY_SEVERITY["HIGH"]
    assert node_breath_ms(_node("conflict", 1), _vulns("CRITICAL")) == BY_SEVERITY["CRITICAL"]
    assert node_breath_ms(_node("conflict", 1), _vulns("LOW")) == NODES["conflict"]["breath_ms"]


def test_unknown_still_drifts_in_fog_whatever_its_findings():
    assert node_breath_ms(_node("unknown", 1), _vulns("CRITICAL")) == 0


@pytest.mark.parametrize("node, vulns, urgent", [
    (_node("conflict"), {}, True),
    (_node("vulnerable", 1), _vulns("CRITICAL"), True),
    (_node("vulnerable", 1), _vulns("HIGH"), True),
    (_node("vulnerable", 1), _vulns("MODERATE"), False),
    (_node("vulnerable", 1), _vulns("LOW"), False),
    (_node("vulnerable", 1), _vulns(SEVERITY_UNKNOWN), False),
    (_node("unknown", 1), _vulns("CRITICAL"), False),
    (_node("healthy"), {}, False),
])
def test_only_conflicts_and_critical_or_high_findings_are_urgent(node, vulns, urgent):
    assert node_urgent(node, vulns) is urgent


def _style(selector):
    m = re.search(r'\{ selector: "' + re.escape(selector) + r'", style: \{(.*?)\} \}', GRAPH_JS, re.S)
    assert m, selector
    return m.group(1)


def test_healthy_organs_are_drawn_dimmest():
    healthy = _style(".node-healthy")
    assert '"underlay-opacity": 0,' in healthy
    assert "color: c.boneDim" in healthy
    assert '"border-width": 2' in healthy
    assert "#e9e1cf" not in healthy
    for loud in (".node-vuln", ".node-conflict"):
        width = int(re.search(r'"border-width": (\d+)', _style(loud)).group(1))
        assert width > 2, loud


def _num(style, prop):
    return float(re.search(r'"' + re.escape(prop) + r'": ([0-9.]+)', style).group(1))


def test_unpinned_ok_is_drawn_between_healthy_and_unknown():
    """R10.4: louder than healthy, calmer than fog, findings and conflicts; never healthy's style."""
    healthy, assumed, unknown = _style(".node-healthy"), _style(".node-unpinned-ok"), _style(".node-unknown")
    assert _num(healthy, "border-width") < _num(assumed, "border-width") < _num(_style(".node-vuln"), "border-width")
    assert _num(healthy, "underlay-opacity") < _num(assumed, "underlay-opacity") < _num(unknown, "underlay-opacity")
    assert _num(assumed, "underlay-padding") < _num(unknown, "underlay-padding")
    assert "color: c.boneDim" in assumed and "c.fog" in assumed
    assert '"background-color": "#24202a"' not in assumed


def test_assumed_marker_is_a_dashed_border_on_any_kind():
    assert _style(".assumed").strip() == '"border-style": "dashed"'
    order = GRAPH_JS.index('selector: ".assumed"')
    for kind in (".node-healthy", ".node-unpinned-ok", ".node-vuln", ".node-conflict", ".node-unknown"):
        assert GRAPH_JS.index(f'selector: "{kind}"') < order, kind


def test_organ_list_sorts_unpinned_ok_between_unknown_and_healthy():
    order = re.search(r"var KIND_ORDER = (\[.*?\]);", GRAPH_JS).group(1)
    assert order == '["conflict", "vulnerable", "vulnerable-unknown-severity", "unknown", "unpinned-ok", "healthy"]'
    assert '.organ[data-assumed] { border-left-style: dashed; }' in CSS
    assert '.organ[data-kind="unpinned-ok"]' in CSS and ".chip-unpinned-ok" in CSS


def test_legend_intro_mentions_assumed_versions():
    assert "the version is assumed, not pinned" in HTML
    assert "never healthy" in HTML


def test_urgent_organs_are_drawn_loudest():
    urgent = _style("node[?urgent]")
    widths = [int(w) for w in re.findall(r'"border-width": (\d+)', GRAPH_JS[:GRAPH_JS.index("force remove (what-if)")])]
    assert int(re.search(r'"border-width": (\d+)', urgent).group(1)) == max(widths)
    assert "urgent: V.nodeUrgent(n, vulns)," in GRAPH_JS
    assert "breath: V.nodeBreathMs(VL, n, vulns) || 0," in GRAPH_JS


def test_healthy_entries_are_dim_in_the_list_and_legend():
    assert '.organ[data-kind="healthy"] .organ-name { color: var(--bone-dim); font-weight: 400; }' in CSS
    assert ".swatch.node-healthy { background: #24202a;" in CSS


def test_legend_explains_the_breathing_speeds():
    assert "critical or high findings breathe fastest" in HTML
    assert "healthy organs stay dim and almost still" in HTML


def test_footer_has_the_demo_hint_and_links():
    footer = HTML[HTML.index('<footer class="footer">'):]
    assert 'class="footer-try"' in footer and "Summon the demo patient" in footer
    assert 'href="https://github.com/Foysal348/Postmortem-2.0"' in footer
    assert 'href="https://github.com/Foysal348/Postmortem-2.0/blob/main/docs/KIRO_LOG.md"' in footer
    assert "body:not(.no-patient) .footer-try { display: none; }" in CSS