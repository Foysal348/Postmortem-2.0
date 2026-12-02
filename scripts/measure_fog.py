"""
Measure how long one analysis takes and how much of the patient is Unknown (fog).

The manifest goes through the same pipeline as an upload (validate_manifest, then
app.main.analyse) against live PyPI and OSV, in-process:

1. cold: a brand-new Cache on a temporary SQLite file, so nothing is cached;
2. warm: analyse again on the same cache, --runs-warm times.

Status counts come from app.main.graph_json, exactly as GET /api/patients/{id}
reports them. The status list is not hard-coded, so new statuses (R10) show up
on their own. The temporary cache is deleted at the end.

Used for R10.6 (cold analysis SHOULD finish in under 10 s). Run:
    python -m uv run python scripts/measure_fog.py samples/legacy_flask_requests.txt
    python -m uv run python scripts/measure_fog.py samples/unpinned_30.txt --runs-warm 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.cache import Cache  # noqa: E402
from app.main import Patient, _new_http_client, analyse, graph_json  # noqa: E402
from app.validate import validate_manifest  # noqa: E402


def summarize(patient: Patient) -> dict[str, Any]:
    """The numbers the API reports for this patient, plus the OSV finding total."""
    payload = graph_json(patient)
    summary = payload["summary"]
    return {
        "node_count": summary["node_count"],
        "status_counts": summary["status_counts"],
        "unknown_count": summary["unknown_count"],
        "conflict_count": summary["conflict_count"],
        # Conflicts on an Assumed version (R10.3): pip may pick another version.
        "assumed_conflict_count": sum(1 for c in payload["conflicts"] if c.get("assumed")),
        "osv_finding_count": sum(n["finding_count"] for n in payload["nodes"]),
        "unknown_reasons": {u["id"]: u["reason"] for u in payload["unknowns"]},
    }


async def measure(path: Path, runs_warm: int) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    validation = validate_manifest(text)
    if validation.rejected:
        raise SystemExit(f"{path} was rejected: " + "; ".join(e.message for e in validation.errors))

    with tempfile.TemporaryDirectory(prefix="measure_fog_", ignore_cleanup_errors=True) as tmp:
        cache = Cache(str(Path(tmp) / "cache.db"), keep_open=True)
        try:
            async with _new_http_client() as client:
                start = time.perf_counter()
                cold = await analyse(validation, cache, client)
                cold_seconds = time.perf_counter() - start

                warm_runs: list[float] = []
                warm = cold
                for _ in range(runs_warm):
                    start = time.perf_counter()
                    warm = await analyse(validation, cache, client)
                    warm_runs.append(time.perf_counter() - start)
        finally:
            # Close before the directory is removed: Windows cannot delete an open file.
            cache.close()

    cold_view = summarize(Patient(id="measure", validation=validation, text=text, analysis=cold))
    warm_view = summarize(Patient(id="measure", validation=validation, text=text, analysis=warm))
    return {
        "file": str(path),
        "requirement_lines": len(validation.requirements),
        "error_count": len(validation.errors),
        "cold_seconds": round(cold_seconds, 3),
        "warm_seconds": round(statistics.median(warm_runs), 3) if warm_runs else None,
        "warm_runs_seconds": [round(s, 3) for s in warm_runs],
        **cold_view,
        # A cold run can hit a network timeout that a warm run does not (or the reverse).
        "warm_matches_cold": warm_view == cold_view,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time a cold and a warm analysis of a manifest.")
    parser.add_argument("manifest", type=Path, help="requirements.txt to analyse")
    parser.add_argument("--runs-warm", type=int, default=1, metavar="N", help="warm runs after the cold one (default 1)")
    args = parser.parse_args(argv)
    if args.runs_warm < 0:
        parser.error("--runs-warm must be >= 0")
    result = asyncio.run(measure(args.manifest, args.runs_warm))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
