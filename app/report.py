"""
Surgical report export (R8.1): Markdown and JSON from one SurgeryReport.

R8.1: the report contains every organ with its metadata evidence, every conflict with
its evidence, every OSV finding with its evidence, every Unknown with its reason, and
the last rehearsed surgery (if any).

Signature: the design names `export_report(patient, operations)`. This module takes
the data the API already serialized instead:
- `payload`: the GET /api/patients/{id} body, i.e. `app.main.graph_json(patient)`;
- `surgery`: the body returned by the last POST /api/patients/{id}/operations call,
  or None when no surgery was rehearsed.
Nothing is recomputed, so the report says exactly what the UI showed, and this module
does not import app.main (main imports report for the report routes; the reverse
import would be a cycle).

`build_report` makes one `SurgeryReport`; `render_markdown` and `render_json` both
read that same instance (JSON is `model_dump_json`), so the two forms cannot diverge.

Markdown safety: names, specifiers, reasons and diffs come from PyPI, OSV, pip and
the uploaded manifest. Identifiers go in code spans whose delimiter is longer than any
backtick run inside; free text has backslashes, backticks, brackets and `<` escaped;
table cells escape `|`; newlines are collapsed outside code blocks; multi-line values
(the unified diff, pip's error) go in fenced blocks whose fence is longer than any
backtick run inside. Only https URLs become links (R11.6): `link()` makes them, and free
text breaks the bare URLs, `www.` hosts and email addresses that GitHub-flavoured
Markdown would otherwise autolink (see `text`). The resolver's raw report path is a
server-side temp file and is left out of the report.

Assumed versions (R10.2): the organs, conflicts and OSV tables have an "Assumed"
column ("no", or "yes (newest allowed by <spec>)"), the JSON carries the organ's
`version_source`, `assumed_spec` and `version_evidence`, the conflict's `assumed`,
`assumed_side` and `requirer_version` (R4.3: the conflicts table names the assumed
side, see assumed_conflict_text) and the OSV package's `assumed`/`assumed_spec`, and the
summary explains Assumed and unpinned-ok in one sentence (ASSUMED_DEFINITION).

No wheel for the target (R2.13): an organ whose `target_wheel` is False says so in
its Status cell and in a "No wheel for the target" list with the file-list evidence;
the JSON carries `target_wheel` and `target_wheel_evidence`.

Wording follows the principles: a resolver success is "Constraints satisfied -
runtime not tested", Unknown is never called healthy, a known OSV finding is not
proof of exploitability, and no OSV record does not mean safe.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from urllib.parse import quote

from app.models import (
    Conflict,
    Evidence,
    ForceRemoveResult,
    Operation,
    ReportFinding,
    ReportNotApplicable,
    ReportOrgan,
    ReportOSVCount,
    ReportPackageOSV,
    ReportSummary,
    ReportSurgery,
    ReportUnknown,
    ResolutionResult,
    SurgeryReport,
    ValidationError,
    require_aware_utc,
)

DEFAULT_TARGET_LABEL = "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"
DEFAULT_GRAPH_LABEL = (
    "Declared graph from the manifest and package metadata, evaluated for one target "
    "environment. Not a resolver result and not proof that the app runs."
)
HEALTHY_DEFINITION = "Pinned, metadata recovered, no conflict and no known OSV record. Not a guarantee."
UNKNOWN_DEFINITION = "No reliable metadata or evidence. Unknown is never counted as healthy."
OSV_DISCLAIMER = "A known OSV finding is not proof of exploitability; no OSV record does not mean safe."
NO_SURGERY = "No surgery has been rehearsed for this patient."
OSV_LINK = "https://osv.dev/vulnerability/{}"

ASSUMED_DEFINITION = (
    "Assumed: a package the manifest does not pin is examined at the newest release its "
    "declared specifier allows (not yanked, with a wheel for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)), which is an "
    "assumption and not pip's resolution, so such an organ is at best unpinned-ok, never healthy. "
    "On newer Linux (glibc 2.28+), pip may pick a newer release with different findings."
)
UNPINNED_OK_MEANING = (
    "Assumed version (not pinned): metadata recovered, no conflict and no known OSV record "
    "for that version. Never counted as healthy; pip may pick another version."
)
ASSUMED_SOURCE = "assumed-latest"
NO_WHEEL_MEANING = (
    "PyPI lists files for these pinned versions, but none is a wheel for CPython 3.12 "
    "manylinux2014_x86_64 (from file names and Requires-Python only). The status is unchanged; "
    "a release with no wheel at all is listed as Unknown instead."
)

STATUS_ORDER = ("healthy", "unpinned-ok", "conflict", "vulnerable", "unknown")
STATUS_MEANING = {
    "healthy": HEALTHY_DEFINITION,
    "unpinned-ok": UNPINNED_OK_MEANING,
    "conflict": "Involved in a declared version conflict.",
    "vulnerable": "At least one known OSV finding.",
    "unknown": UNKNOWN_DEFINITION,
}


# --- building the model -------------------------------------------------------------


def _utc(dt: Optional[datetime]) -> datetime:
    # R2.12: a naive time is refused, never reinterpreted as UTC.
    if dt is None:
        return datetime.now(timezone.utc)
    return require_aware_utc(dt)


def osv_link(record_id: str) -> str:
    """Human-facing OSV page for a record id (the id is percent-encoded)."""
    return OSV_LINK.format(quote(record_id, safe=""))


def _evidence(data: Any) -> Optional[Evidence]:
    return Evidence.model_validate(data) if data else None


def _package_osv(package: str, data: dict[str, Any], node: dict[str, Any]) -> ReportPackageOSV:
    findings = [
        ReportFinding.model_validate({**f, "links": [osv_link(i) for i in f.get("ids") or []]})
        for f in data.get("findings") or []
    ]
    assumed = node.get("version_source") == ASSUMED_SOURCE
    return ReportPackageOSV(
        package=package,
        version=data.get("version"),
        assumed=assumed,
        assumed_spec=node.get("assumed_spec") if assumed else None,
        raw_count=data.get("raw_count"),
        dedup_count=data.get("dedup_count"),
        label=data.get("label") or "",
        is_unknown=bool(data.get("is_unknown")),
        unknown_reason=data.get("unknown_reason"),
        evidence=_evidence(data.get("evidence")),
        findings=findings,
    )


def _surgery(data: dict[str, Any]) -> ReportSurgery:
    resolution = ResolutionResult.model_validate(data["resolution"]).model_copy(update={"raw_report_path": None})
    after = data.get("osv_after")
    return ReportSurgery(
        operations=[Operation.model_validate(op) for op in data.get("operations") or []],
        verdict=data["verdict"],
        honesty=data["honesty"],
        changed=bool(data.get("changed")),
        unified_diff=data.get("unified_diff") or "",
        notes=list(data.get("notes") or []),
        resolution=resolution,
        osv_before={k: ReportOSVCount.model_validate(v) for k, v in (data.get("osv_before") or {}).items()},
        osv_after=None if after is None else {k: ReportOSVCount.model_validate(v) for k, v in after.items()},
        force_remove=[ForceRemoveResult.model_validate(i) for i in data.get("force_remove") or []],
        timing={k: float(v) for k, v in (data.get("timing") or {}).items() if v is not None},
    )


def build_report(
    payload: dict[str, Any],
    surgery: Optional[dict[str, Any]] = None,
    generated_at: Optional[datetime] = None,
    *,
    requirement_count: Optional[int] = None,
    patient_name: Optional[str] = None,
) -> SurgeryReport:
    """
    Build the report model from the GET /api/patients/{id} payload and the last
    POST /operations body (or None).

    `requirement_count` is the number of accepted requirement lines; when not given it
    is derived as root nodes plus lines not installed on the target.
    """
    nodes = {n["id"]: n for n in payload.get("nodes") or []}
    summary_in = payload.get("summary") or {}
    not_applicable = [ReportNotApplicable.model_validate(x) for x in payload.get("not_applicable") or []]
    if requirement_count is None:
        requirement_count = sum(1 for n in nodes.values() if n.get("is_root")) + len(not_applicable)
    counts = summary_in.get("status_counts") or {}

    summary = ReportSummary(
        patient_id=payload["patient_id"],
        patient_name=patient_name,
        generated_at=_utc(generated_at),
        target_environment_label=payload.get("target_environment_label") or DEFAULT_TARGET_LABEL,
        target_environment=dict(payload.get("target_environment") or {}),
        graph_kind=payload.get("graph_kind") or "declared",
        graph_label=payload.get("graph_label") or DEFAULT_GRAPH_LABEL,
        healthy_definition=HEALTHY_DEFINITION,
        unknown_definition=UNKNOWN_DEFINITION,
        assumed_definition=ASSUMED_DEFINITION,
        status_counts={s: int(counts.get(s, 0)) for s in (*STATUS_ORDER, *(k for k in counts if k not in STATUS_ORDER))},
        node_count=int(summary_in.get("node_count", len(nodes))),
        edge_count=int(summary_in.get("edge_count", len(payload.get("edges") or []))),
        requirement_count=requirement_count,
        refused_lines=[ValidationError.model_validate(e) for e in payload.get("errors") or []],
        not_applicable=not_applicable,
    )
    unknowns = [
        ReportUnknown(
            id=u["id"],
            reason=u.get("reason"),
            evidence=_evidence((nodes.get(u["id"]) or {}).get("evidence")),
        )
        for u in payload.get("unknowns") or []
    ]
    vulns = payload.get("vulnerabilities") or {}
    return SurgeryReport(
        title=f"Autopsy report: {patient_name or payload['patient_id']}",
        summary=summary,
        organs=[
            ReportOrgan(
                id=n["id"],
                version=n.get("version"),
                is_root=bool(n.get("is_root")),
                status=n["status"],
                unknown_reason=n.get("unknown_reason"),
                evidence=_evidence(n.get("evidence")),
                version_source=n.get("version_source"),
                assumed_spec=n.get("assumed_spec"),
                version_evidence=_evidence(n.get("version_evidence")),
                target_wheel=n.get("target_wheel") if isinstance(n.get("target_wheel"), bool) else None,
                target_wheel_evidence=_evidence(n.get("target_wheel_evidence")),
            )
            for n in nodes.values()
        ],
        conflicts=[Conflict.model_validate(c) for c in payload.get("conflicts") or []],
        osv=[_package_osv(name, vulns[name], nodes.get(name) or {}) for name in sorted(vulns)],
        osv_disclaimer=OSV_DISCLAIMER,
        unknowns=unknowns,
        surgery=_surgery(surgery) if surgery is not None else None,
    )


# --- Markdown escaping ----------------------------------------------------------------

_LINE_BREAKS = re.compile(r"[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029]+")
_BACKTICKS = re.compile(r"`+")
_URL_SAFE = ":/?#[]@!$&'()*+,;=%-._~"


def _one_line(value: Any) -> str:
    return _LINE_BREAKS.sub(" ", "" if value is None else str(value))


def _longest_backtick_run(s: str) -> int:
    return max((len(m) for m in _BACKTICKS.findall(s)), default=0)


_SCHEME_COLON = re.compile(r":(?=//)")
_WWW_DOT = re.compile(r"(?<=www)\.", re.IGNORECASE)
_AT_RUN = re.compile(r"@+")  # one span per run: '`@``@`' would parse as one span holding backticks


def text(value: Any) -> str:
    """
    Free text on one line, with Markdown that could build links, code or HTML escaped.

    Bare-URL autolinks (R11.6). GitHub renders with cmark-gfm, whose autolink extension
    (extensions/autolink.c) links free text in two ways:
    - while parsing inlines, on a ':' followed by '//' after an http/https/ftp scheme,
      and on a 'w' that starts 'www.'. Backslash escapes are handled first, so the
      escaped character never reaches that matcher: '\\://' and 'www\\.' render as plain
      '://' and 'www.' (':' and '.' are ASCII punctuation, so the escape is valid
      CommonMark and the backslash is not shown). Every '://' is broken, whatever the
      scheme, which also covers 'HTTP://'.
    - after parsing, by scanning text nodes for 'local@domain' emails (plus 'mailto:'
      and 'xmpp:'). That pass first merges adjacent text nodes, so a backslash or an
      entity before '@' would be undone; a one-character code span around '@' is a
      separate node, so no text node holds both halves of the address.
    No zero-width characters or raw HTML are used. Must run after the backslash and
    backtick escaping, so every inserted backslash or backtick is unescaped itself.
    """
    s = _one_line(value)
    for ch in ("\\", "`", "[", "]"):
        s = s.replace(ch, "\\" + ch)
    s = _SCHEME_COLON.sub(r"\\:", s)
    s = _WWW_DOT.sub(r"\\.", s)
    s = _AT_RUN.sub(lambda m: f"`{m.group(0)}`", s)
    return s.replace("<", "&lt;")


def code(value: Any) -> str:
    """An identifier as an inline code span (literal text); '-' when empty."""
    s = _one_line(value)
    if not s.strip():
        return "-"
    fence = "`" * (_longest_backtick_run(s) + 1)
    if s[0] == "`" or s[-1] == "`" or (s[0] == " " and s[-1] == " "):
        s = f" {s} "
    return f"{fence}{s}{fence}"


def link(url: Any) -> str:
    """An autolink for https URLs only; anything else is shown as literal code."""
    if not url:
        return "-"
    s = str(url)
    if s[:8].lower() == "https://":
        return "<" + quote(s, safe=_URL_SAFE) + ">"
    return code(s)


def fenced(content: str, info: str = "") -> str:
    """A fenced code block whose fence is longer than any backtick run in the content."""
    fence = "`" * max(3, _longest_backtick_run(content) + 1)
    body = content if content.endswith("\n") else content + "\n"
    return f"{fence}{info}\n{body}{fence}"


def _row(cells: Iterable[str]) -> str:
    return "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return [_row(header), _row(["---"] * len(header)), *(_row(r) for r in rows)]


def _iso(dt: Optional[datetime]) -> str:
    if dt is None:
        return "-"
    return _utc(dt).isoformat().replace("+00:00", "Z")


def _evidence_md(ev: Optional[Evidence]) -> str:
    if ev is None:
        return "no evidence record"
    return f"{code(ev.source.value)} {link(ev.url)} fetched {_iso(ev.fetched_at)}"


def _allowed_by(spec: Optional[str]) -> str:
    """'newest allowed by `>=2.0`', or 'newest allowed by any version' when no specifier."""
    return f"newest allowed by {code(spec)}" if spec and spec.strip() else "newest allowed by any version"


def _assumed_organ_md(o: ReportOrgan) -> str:
    """The organs table's Assumed cell: 'no', or 'yes (newest allowed by ...)' plus the version evidence."""
    if not o.assumed:
        return "no"
    out = f"yes ({_allowed_by(o.assumed_spec)})"
    if o.version_evidence is not None:
        out += f"; versions from {_evidence_md(o.version_evidence)}"
    return out


def _assumed_osv_md(p: ReportPackageOSV) -> str:
    return f"yes ({_allowed_by(p.assumed_spec)})" if p.assumed else "no"


# --- Markdown rendering ---------------------------------------------------------------


def _summary_md(s: ReportSummary) -> list[str]:
    out = [
        "## Patient summary",
        "",
        f"- Patient id: {code(s.patient_id)}",
        f"- Generated at: {_iso(s.generated_at)} (UTC)",
        f"- Target environment: {text(s.target_environment_label)}",
        f"- Graph kind: {text(s.graph_kind)} graph. {text(s.graph_label)}",
        f"- Requirement lines accepted: {s.requirement_count}",
        f"- Organs (nodes): {s.node_count}; declared vessels (edges): {s.edge_count}",
        "",
        *_table(
            ["Status", "Count", "Meaning"],
            [[text(k), str(v), text(STATUS_MEANING.get(k, ""))] for k, v in s.status_counts.items()],
        ),
        "",
        text(s.assumed_definition or ASSUMED_DEFINITION),
        "",
        "### Refused lines",
        "",
    ]
    if s.refused_lines:
        for e in s.refused_lines:
            where = f"Line {e.line_number}" if e.line_number is not None else "Whole file"
            out.append(f"- {where}: {text(e.message)} (reason {code(e.reason)})")
    else:
        out.append("None.")
    out += ["", "### Lines not installed on the target", ""]
    if s.not_applicable:
        for x in s.not_applicable:
            where = f"Line {x.line_number}" if x.line_number is not None else "Line ?"
            out.append(f"- {where}: {code(x.id)} with marker {code(x.marker)}. {text(x.reason)}")
    else:
        out.append("None.")
    return out


def _organs_md(organs: list[ReportOrgan]) -> list[str]:
    out = ["## Organs (declared graph)", ""]
    if not organs:
        return out + ["No organs."]
    rows = [
        [code(o.id), code(o.version), "yes" if o.is_root else "no", _assumed_organ_md(o), _status_md(o),
         _evidence_md(o.evidence)]
        for o in organs
    ]
    out += _table(["Package", "Version", "In manifest", "Assumed", "Status", "Metadata evidence"], rows)
    no_wheel = [o for o in organs if o.target_wheel is False]
    if no_wheel:
        out += ["", "### No wheel for the target", "", text(NO_WHEEL_MEANING), ""]
        out += [f"- {text(no_wheel_text(o.id, o.version) + '.')} File list: {_evidence_md(o.target_wheel_evidence)}"
                for o in no_wheel]
    return out


def no_wheel_text(package: str, version: Optional[str]) -> str:
    """R2.13: 'No wheel for the target: pip cannot install numpy 1.21.0 there'."""
    return f"No wheel for the target: pip cannot install {package}{' ' + version if version else ''} there"


def _status_md(o: ReportOrgan) -> str:
    status = text(o.status.value)
    return f"{status}; no wheel for the target" if o.target_wheel is False else status


def assumed_conflict_text(c: Conflict) -> str:
    """
    R4.3: the conflicts table's Assumed cell, naming the assumed side, e.g. 'yes: the
    requirer is at an assumed version (pandas 2.3.2): pip may pick an older pandas
    that accepts numpy 1.21.0'.
    """
    side = c.assumed_side
    if side is None:
        return "no"
    parts = []
    if side in ("required", "both"):
        parts.append(f"the required package is at an assumed version ({c.required} {c.pinned_version}): "
                     f"pip may pick another {c.required}")
    if side in ("requirer", "both"):
        at = f"{c.requirer} {c.requirer_version}" if c.requirer_version is not None else c.requirer
        parts.append(f"the requirer is at an assumed version ({at}): pip may pick an older {c.requirer} "
                     f"that accepts {c.required} {c.pinned_version}")
    return "yes: " + "; ".join(parts)


def _conflicts_md(conflicts: list[Conflict]) -> list[str]:
    out = ["## Conflicts (torn arteries)", ""]
    if not conflicts:
        return out + ["No conflicts detected in the declared graph."]
    rows = [
        [
            code(c.requirer),
            code(c.required),
            code(c.specifier),
            code(str(c.pinned_version)),
            text(assumed_conflict_text(c)),
            code(c.evidence.source.value),
            link(c.evidence.url),
            _iso(c.evidence.fetched_at),
        ]
        for c in conflicts
    ]
    return out + _table(
        ["Requirer", "Required", "Requires", "Version (pin or assumed)", "Assumed", "Evidence source",
         "Evidence URL", "Fetched at"],
        rows,
    )


def _finding_md(n: int, f: ReportFinding) -> list[str]:
    ids = ", ".join(f"{code(i)} ({link(u)})" for i, u in zip(f.ids, f.links))
    out = [
        f"- Finding {n}: severity {text(f.severity_label)} (source {code(f.severity_source)})",
        f"  - Ids: {ids or '-'}",
    ]
    for a in f.advisories:
        out.append(
            f"  - Record {code(a.id)}: severity {text(a.severity_label)} (source {code(a.severity_source)}), "
            f"modified {text(a.modified_at or '-')}, page {link(a.url)}, evidence {_evidence_md(a.evidence)}"
        )
    return out


def _osv_md(report: SurgeryReport) -> list[str]:
    out = ["## Known OSV findings", "", text(report.osv_disclaimer), ""]
    checked = [p for p in report.osv if not p.is_unknown]
    unknown = [p for p in report.osv if p.is_unknown]
    if checked:
        out += _table(
            ["Package", "Version", "Assumed", "Raw records", "After alias dedup", "Status", "Lookup evidence"],
            [
                [code(p.package), code(p.version), _assumed_osv_md(p), str(p.raw_count), str(p.dedup_count),
                 text(p.label), _evidence_md(p.evidence)]
                for p in checked
            ],
        )
    else:
        out.append("No package had a completed OSV check.")
    for p in checked:
        if not p.findings:
            continue
        on_assumed = " (assumed version, not pinned)" if p.assumed else ""
        out += ["", f"### {code(p.package)} {code(p.version)}{on_assumed}", "",
                f"{p.raw_count} raw OSV records, {p.dedup_count} after alias dedup. "
                f"Lookup evidence: {_evidence_md(p.evidence)}", ""]
        for n, f in enumerate(p.findings, 1):
            out += _finding_md(n, f)
    out += ["", "### OSV status unknown", ""]
    if unknown:
        out += [f"- {code(p.package)} {code(p.version)}{' (assumed version)' if p.assumed else ''}: "
                f"{text(p.unknown_reason or p.label)}" for p in unknown]
    else:
        out.append("None.")
    return out


def _unknowns_md(unknowns: list[ReportUnknown]) -> list[str]:
    out = ["## Unknowns (fog)", "", text(UNKNOWN_DEFINITION), ""]
    if not unknowns:
        return out + ["No unknown nodes."]
    # The full stop goes inside text(): a reason ending in "www" plus "." would autolink (R11.6).
    return out + [f"- {code(u.id)}: {text((u.reason or 'no reason recorded') + '.')} Evidence: {_evidence_md(u.evidence)}"
                  for u in unknowns]


def _osv_count_md(c: Optional[ReportOSVCount], missing: str) -> str:
    if c is None:
        return missing
    if c.is_unknown:
        return f"{code(c.version)} unknown: {text(c.unknown_reason or c.label)}"
    return f"{code(c.version)}: {c.raw_count} raw, {c.dedup_count} after dedup"


def _surgery_md(s: Optional[ReportSurgery]) -> list[str]:
    out = ["## Last surgery", ""]
    if s is None:
        return out + [NO_SURGERY]
    out += [
        f"Verdict: **{text(s.verdict)}**",
        "",
        text(s.honesty),
        "",
        f"Manifest changed: {'yes' if s.changed else 'no'}",
        "",
        "### Operations",
        "",
    ]
    if s.operations:
        out += _table(["#", "Kind", "Package", "New specifier"],
                      [[str(i), code(op.kind), code(op.package), code(op.new_spec)]
                       for i, op in enumerate(s.operations, 1)])
    else:
        out.append("No operations: the manifest as uploaded (baseline).")
    out += ["", "### Exact manifest diff", ""]
    out.append(fenced(s.unified_diff, "diff") if s.unified_diff else "No lines changed.")
    if s.notes:
        out += ["", "### Notes", "", *(f"- {text(n)}" for n in s.notes)]

    r = s.resolution
    # R7.6: an inconclusive run (timeout, no start, network or index error) is not a "no".
    satisfied = "yes" if r.ok else "unknown (the resolver did not finish)" if r.inconclusive else "no"
    out += ["", "### Resolver", "", f"- Constraints satisfied: {satisfied}", f"- Label: {text(r.label)}"]
    if r.environment:
        out.append("- Environment: " + ", ".join(f"{code(k)}={code(v)}" for k, v in sorted(r.environment.items())))
    if r.error:
        out += ["", "Resolver error:", "", fenced(r.error)]
    if r.resolved:
        out += ["", *_table(["Package", "Resolved version"],
                            [[code(k), code(v)] for k, v in sorted(r.resolved.items())])]

    for impact in s.force_remove:
        out += ["", f"### Force remove of {code(impact.package)} (hypothetical)", "",
                text(impact.label), "",
                "- Declared as a requirement by: "
                + (", ".join(f"{code(d.package)} ({code(d.specifier)})" for d in impact.impacted) or "none"),
                "- May be orphaned: " + (", ".join(code(x) for x in impact.orphaned) or "none"),
                "- Kept because another root needs them: " + (", ".join(code(x) for x in impact.retained_shared) or "none")]
        if impact.incomplete:
            out.append("- Incomplete: Unknown nodes involved: " + ", ".join(code(x) for x in impact.unknown_involved))

    out += ["", "### OSV before vs after", ""]
    if s.osv_after is None:
        out.append("No after set: the resolver did not produce a package selection.")
    names = sorted(set(s.osv_before) | set(s.osv_after or {}))
    if names:
        after_missing = "not in the resolved set" if s.osv_after is not None else "-"
        out += ["", *_table(["Package", "Before", "After"],
                            [[code(n), _osv_count_md(s.osv_before.get(n), "not pinned before"),
                              _osv_count_md((s.osv_after or {}).get(n), after_missing)] for n in names])]
    if s.timing:
        out += ["", "### Timing", "", *(f"- {text(k)}: {v} s" for k, v in s.timing.items())]
    return out


def render_markdown(report: SurgeryReport) -> str:
    lines = [
        f"# {text(report.title)}",
        "",
        *_summary_md(report.summary),
        "",
        *_organs_md(report.organs),
        "",
        *_conflicts_md(report.conflicts),
        "",
        *_osv_md(report),
        "",
        *_unknowns_md(report.unknowns),
        "",
        *_surgery_md(report.surgery),
    ]
    return "\n".join(lines) + "\n"


def render_json(report: SurgeryReport) -> str:
    return report.model_dump_json(indent=2)


def export_report(
    payload: dict[str, Any],
    surgery: Optional[dict[str, Any]] = None,
    generated_at: Optional[datetime] = None,
    *,
    requirement_count: Optional[int] = None,
    patient_name: Optional[str] = None,
) -> tuple[str, str]:
    """Return (markdown, json) rendered from one SurgeryReport instance."""
    report = build_report(
        payload, surgery, generated_at, requirement_count=requirement_count, patient_name=patient_name
    )
    return render_markdown(report), render_json(report)
