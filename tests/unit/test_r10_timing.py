"""
Timed check for R10.6: the Assumed-latest expansion fetches each level concurrently.

R10.6 asks for a cold analysis of the demo sample or a 30-line unpinned manifest in
under 10 s. That target depends on PyPI and OSV latency, so the live timing is NOT
tested here: it is measured with scripts/measure_fog.py and recorded in
docs/fog-baseline.md ("R10.6 verdict").

This test is offline and fast. It runs the real `expand_declared_graph` on the
30 roots of samples/unpinned_30.txt with fake release-list and metadata lookups that
each wait a fixed simulated latency (asyncio.sleep). Run one at a time, the lookups
would take (number of lookups) x latency, more than 6 s; the bound below can only be
met if the lookups of a level run together.

**Validates: Requirements 10.6**
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from packaging.version import Version

from app.graph import expand_declared_graph
from app.main import SAMPLE_PATH
from app.metadata import _parse_requires_dist
from app.models import Evidence, EvidenceSource, MetadataResult, NodeStatus, ParsedRequirement
from app.surgery.versions import ReleaseInfo, VersionIndex
from app.validate import validate_manifest

UNPINNED_30 = SAMPLE_PATH.parent / "unpinned_30.txt"
LATENCY_S = 0.05  # simulated time of one PyPI request
BOUND_S = 2.5  # well under the sequential time, well over the concurrent one
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

# One release list for every package; each specifier in unpinned_30.txt allows one of these.
RELEASES = ["0.1", "1.0", "1.50", "2.0.5", "2.5.3", "3.25", "4.2", "5.3.1", "8.1.7", "10.5", "13.0", "99.0"]


class SlowPyPI:
    """Fake lookups: every root depends on one child (2 levels, 60 Assumed packages)."""

    def __init__(self):
        self.lookups = 0
        self.in_flight = 0
        self.peak = 0

    async def _wait(self):
        self.lookups += 1
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(LATENCY_S)
        finally:
            self.in_flight -= 1

    async def versions(self, name: str) -> VersionIndex:
        await self._wait()
        rel = {Version(v): ReleaseInfo(version=Version(v), target_wheel=True, has_wheel=True, yanked=False)
               for v in RELEASES}
        return VersionIndex(package=name, releases=rel, url=f"https://pypi.org/simple/{name}/", fetched_at=NOW)

    async def metadata(self, req: ParsedRequirement) -> MetadataResult:
        await self._wait()
        name, version = req.canonical_name, req.specifier.removeprefix("==")
        url = f"https://pypi.org/pypi/{name}/{version}/json"
        lines = [] if name.endswith("-child") else [f"{name}-child"]
        return MetadataResult(
            package_name=name, version=version,
            dependencies=_parse_requires_dist(lines, name, EvidenceSource.PYPI_JSON, url, NOW),
            evidence=Evidence(source=EvidenceSource.PYPI_JSON, url=url, fetched_at=NOW),
        )


async def test_assumed_expansion_of_30_unpinned_roots_runs_each_level_concurrently():
    roots = validate_manifest(UNPINNED_30.read_text(encoding="utf-8")).requirements
    assert len(roots) == 30 and not any(r.pinned for r in roots)
    pypi = SlowPyPI()

    start = time.perf_counter()
    graph = await expand_declared_graph(roots, pypi.metadata, pypi.versions)
    elapsed = time.perf_counter() - start

    assumed = [n for n in graph.nodes() if n.is_assumed and n.assumed_version is not None]
    assert len(assumed) == 60  # 30 roots + 30 children, all with an Assumed version
    assert all(n.status == NodeStatus.UNPINNED_OK for n in assumed)
    assert set(graph.depths.values()) == {0, 1}

    sequential_s = pypi.lookups * LATENCY_S
    assert pypi.lookups >= 120  # a release list and a metadata lookup per package
    assert sequential_s > 2 * BOUND_S  # the bound really separates the two cases
    assert pypi.peak > 1, "lookups ran one at a time"
    assert elapsed < BOUND_S, f"expansion took {elapsed:.2f} s; one at a time would take {sequential_s:.1f} s"
