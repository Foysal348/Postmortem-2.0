"""
Property test P8 for app/osv.py.

Feature: postmortem, Property 8: OSV deduplication is sound and complete over aliases.
Dedup count <= raw count, every raw id maps to exactly one deduplicated finding,
and records sharing any alias id collapse into one finding.

**Validates: Requirements 5.2**
"""

from __future__ import annotations

from datetime import datetime, timezone

import networkx as nx
from hypothesis import given, settings, strategies as st

from app.models import Advisory, Evidence, EvidenceSource
from app.osv import dedup_advisories

# Small id pool so aliases overlap often.
ID_POOL = (
    [f"GHSA-{c}{c}{c}{c}-{c}{c}{c}{c}-{c}{c}{c}{c}" for c in "abcd"]
    + [f"PYSEC-2018-{n}" for n in range(1, 5)]
    + [f"CVE-2018-{n:05d}" for n in range(1, 5)]
)

SEVERITIES = [
    ("LOW", "database_specific.severity"),
    ("MODERATE", "database_specific.severity"),
    ("HIGH", "cvss"),
    ("CRITICAL", "cvss"),
    ("severity unknown", "none"),
]

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _advisory(osv_id: str, aliases: list[str], severity: tuple[str, str]) -> Advisory:
    label, source = severity
    return Advisory(
        osv_id=osv_id,
        aliases=aliases,
        severity_label=label,
        severity_source=source,
        url=f"https://osv.dev/vulnerability/{osv_id}",
        evidence=Evidence(
            source=EvidenceSource.OSV,
            url=f"https://api.osv.dev/v1/vulns/{osv_id}",
            fetched_at=_NOW,
        ),
    )


@st.composite
def advisory_sets(draw) -> list[Advisory]:
    """Records with unique ids and random alias subsets drawn from the shared pool.

    Aliases may name another record's id, the record's own id, or be empty.
    """
    record_ids = draw(st.lists(st.sampled_from(ID_POOL), unique=True, max_size=8))
    advisories = []
    for osv_id in record_ids:
        aliases = draw(st.lists(st.sampled_from(ID_POOL), unique=True, max_size=4))
        severity = draw(st.sampled_from(SEVERITIES))
        advisories.append(_advisory(osv_id, aliases, severity))
    return advisories


def _oracle_components(advisories: list[Advisory]) -> list[set[str]]:
    """Connected components over all ids, kept only if they contain a record id."""
    graph = nx.Graph()
    for adv in advisories:
        graph.add_node(adv.osv_id)
        for alias in adv.aliases:
            graph.add_edge(adv.osv_id, alias)
    record_ids = {adv.osv_id for adv in advisories}
    return [comp for comp in nx.connected_components(graph) if comp & record_ids]


@settings(max_examples=300)
@given(advisory_sets())
def test_osv_dedup_sound(advisories: list[Advisory]) -> None:
    """Feature: postmortem, Property 8: OSV dedup is sound and complete over aliases."""
    findings = dedup_advisories(advisories)
    raw_count = len(advisories)
    dedup_count = len(findings)
    components = _oracle_components(advisories)

    # Count matches the independent oracle and never exceeds the raw count.
    assert dedup_count == len(components)
    assert dedup_count <= raw_count

    # Every record id appears in exactly one finding (no drop, no duplication).
    for adv in advisories:
        holders = [f for f in findings if adv.osv_id in f.ids]
        assert len(holders) == 1, (adv.osv_id, [f.ids for f in findings])
        record_holders = [
            f for f in findings if any(a.osv_id == adv.osv_id for a in f.advisories)
        ]
        assert record_holders == holders

    # Advisories are partitioned across findings: same multiset, nothing invented.
    grouped_ids = sorted(a.osv_id for f in findings for a in f.advisories)
    assert grouped_ids == sorted(adv.osv_id for adv in advisories)

    # Each finding is exactly one oracle component: its ids are all ids reachable
    # from its records, so two records share a finding iff they are connected.
    finding_id_sets = sorted(sorted(set(f.ids)) for f in findings)
    oracle_id_sets = sorted(sorted(comp) for comp in components)
    assert finding_id_sets == oracle_id_sets
    for f in findings:
        assert len(f.ids) == len(set(f.ids))  # no id repeated within a finding
