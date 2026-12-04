"""
Self-autopsy: run PostMortem's own analysis on this repository's dependencies.

1. `uv export` turns uv.lock into a requirements.txt (runtime dependencies only, exact
   pins, markers kept, no hashes, without the project itself).
2. That text goes through the same pipeline as an upload: validate_manifest, metadata
   recovery, the declared graph for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17), conflict detection
   and OSV (app.main.analyse). Live PyPI and OSV, through the usual cache.
3. docs/self-autopsy.md gets the result: organs by status, torn arteries, Unknowns,
   lines whose marker does not apply to the target, and known OSV findings with ids.

Used by the Kiro hooks in .kiro/hooks/self-autopsy.json. Run by hand:
    python -m uv run python scripts/self_autopsy.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.cache import Cache, get_cache  # noqa: E402
from app.main import CACHE_DB_ENV_VAR, HTTP_LIMITS, HTTP_TIMEOUT, TARGET_ENV_LABEL, USER_AGENT, analyse  # noqa: E402
from app.osv import SEVERITY_UNKNOWN, severity_rank  # noqa: E402
from app.validate import validate_manifest  # noqa: E402

OUT = ROOT / "docs" / "self-autopsy.md"
UV_EXPORT = ["export", "--frozen", "--no-dev", "--no-hashes", "--no-emit-project", "--format", "requirements-txt"]


def export_requirements() -> str:
    uv = os.environ.get("UV") or shutil.which("uv")
    cmd = [uv, *UV_EXPORT] if uv else [sys.executable, "-m", "uv", *UV_EXPORT]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    if done.returncode != 0:
        raise SystemExit(f"uv export failed: {done.stderr.strip()[:500]}")
    return done.stdout


def md_escape(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


async def autopsy(text: str):
    validation = validate_manifest(text)
    if validation.rejected:
        raise SystemExit("The exported manifest was rejected: " + "; ".join(e.message for e in validation.errors))
    path = os.environ.get(CACHE_DB_ENV_VAR)
    cache = Cache(path, keep_open=True) if path else get_cache()
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, limits=HTTP_LIMITS, headers={"User-Agent": USER_AGENT}) as client:
        return validation, await analyse(validation, cache, client)


def report(validation, analysis, seconds: float) -> str:
    graph = analysis.graph
    nodes = sorted(graph.nodes(), key=lambda n: n.id)
    counts = Counter(n.status.value for n in nodes)
    lines = [
        "# Self-autopsy: PostMortem 2.0 on its own dependencies",
        "",
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC by `scripts/self_autopsy.py` (Kiro hook "
        "`.kiro/hooks/self-autopsy.json`) in {:.1f} s.".format(seconds),
        "",
        "- **Patient:** `uv export` of `uv.lock`, runtime dependencies only "
        f"({len(validation.requirements)} requirement lines, {len(validation.errors)} refused).",
        f"- **Analysed for:** {TARGET_ENV_LABEL}.",
        "- **Kind of graph:** a declared graph from the manifest and package metadata. Not a resolver result, "
        "and not proof that the app runs.",
        "",
        "## Organs by status",
        "",
        "| Status | Count |",
        "|---|---|",
    ]
    for status in ("healthy", "vulnerable", "conflict", "unknown"):
        lines.append(f"| {status} | {counts.get(status, 0)} |")
    lines += ["", "Healthy means: pinned, metadata recovered, no conflict and no known OSV record. Not a guarantee.", ""]

    lines += ["## Torn arteries (conflicts)", ""]
    if analysis.conflicts:
        for c in analysis.conflicts:
            lines.append(f"- {c.requirer} requires {c.required}{c.specifier}, but the manifest pins {c.pinned_version} "
                         f"(evidence: {c.evidence.source.value}, {c.evidence.url}).")
    else:
        lines.append("None: every declared requirement accepts the pinned version.")
    lines.append("")

    unknown = [n for n in nodes if n.status.value == "unknown"]
    lines += ["## Unknown: no evidence", ""]
    lines += [f"- {n.id}{' ' + str(n.pinned_version) if n.pinned_version else ''}: {n.unknown_reason}" for n in unknown] or ["None."]
    lines.append("")

    if graph.not_applicable:
        lines += ["## Not installed on the target (marker does not apply)", ""]
        lines += [f"- {n['id']} (line {n['line_number']}): `{n['marker']}`" for n in graph.not_applicable]
        lines.append("")

    lines += ["## Known OSV findings", "",
              "A known OSV finding is not proof of exploitability; no OSV record does not mean safe.", "",
              "| Package | Version | Records | Findings (dedup) | Worst severity | OSV ids |", "|---|---|---|---|---|---|"]
    clean, unchecked = [], []
    for n in nodes:
        pv = analysis.osv.get(n.id)
        if pv is None or pv.is_unknown:
            if n.pinned_version is not None:
                unchecked.append(f"{n.id} ({pv.unknown_reason if pv else 'not queried'})")
            continue
        if not pv.findings:
            clean.append(f"{n.id} {pv.version}")
            continue
        worst = max((f.severity_label for f in pv.findings), key=severity_rank, default=SEVERITY_UNKNOWN)
        ids = ", ".join(f"[{f.ids[0]}](https://osv.dev/vulnerability/{f.ids[0]})" for f in pv.findings)
        lines.append(f"| {n.id} | {pv.version} | {pv.raw_count} | {pv.dedup_count} | {md_escape(worst)} | {ids} |")
    if len(lines) and lines[-1].startswith("|---"):
        lines.append("| (none) | | | | | |")
    lines += ["", f"No known OSV records ({len(clean)}): " + (", ".join(clean) or "none") + "."]
    if unchecked:
        lines += ["", "OSV could not be checked: " + ", ".join(unchecked) + "."]
    if validation.errors:
        lines += ["", "## Refused manifest lines", ""]
        lines += [f"- line {e.line_number}: {md_escape(e.message)}" for e in validation.errors]
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    import time

    started = time.perf_counter()
    text = export_requirements()
    validation, analysis = asyncio.run(autopsy(text))
    OUT.write_text(report(validation, analysis, time.perf_counter() - started), encoding="utf-8", newline="\n")
    statuses = Counter(n.status.value for n in analysis.graph.nodes())
    # The PostFileSave hook passes the saved path ("{{filePath}}"); it is only named here.
    saved = [a for a in sys.argv[1:] if a.strip() and "{{" not in a]
    if saved:
        print(f"Triggered by a save of {', '.join(saved)}.")
    print(f"Self-autopsy written to {OUT.relative_to(ROOT)}: {dict(statuses)}, "
          f"{len(analysis.conflicts)} conflict(s), {len(analysis.graph.not_applicable)} line(s) not for the target.")
    return 0


if __name__ == "__main__":
    sys.exit(main())