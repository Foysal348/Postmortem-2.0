"""
Vulnerability discovery via OSV (R5) with failure handling (R2.8, R2.10).

Flow:
1. POST /v1/querybatch with <=1000 queries per request. Results align
   positionally with the queries (no query echo, only {id, modified} per vuln).
   Queries whose result carries next_page_token are re-sent with page_token.
2. GET /v1/vulns/{id} once per distinct id for the full record.
3. Alias dedup per package with union-find over record ids + aliases (R5.2).
4. Severity only from database_specific.severity, else a CVSS v3 base score
   computed from the vector string, else "severity unknown" (R5.3, R5.5, R5.6).

Every network/parse failure is converted into an Unknown PackageVulns with a
reason; no exception leaves query_vulnerabilities (R2.8, R2.10). A timeout,
connection error or HTTP 5xx is retried once first (R2.14, app.metadata.retry_once).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Iterable, Optional
from urllib.parse import quote

import httpx
from packaging.utils import canonicalize_name

from app.cache import Cache
from app.metadata import is_server_error, retry_once
from app.models import (
    Advisory,
    Evidence,
    EvidenceSource,
    Finding,
    OSVResult,
    PackageVulns,
)


OSV_API_BASE = "https://api.osv.dev/v1"
OSV_QUERYBATCH_URL = f"{OSV_API_BASE}/querybatch"
OSV_WEB_BASE = "https://osv.dev/vulnerability"

# Service limit: at most 1000 queries per querybatch request.
MAX_BATCH_SIZE = 1000

# Network timeout (seconds); within the 60 s bound in the API contract.
HTTP_TIMEOUT = 30

# Guard against a server that never stops returning page tokens.
MAX_PAGE_ROUNDS = 100

# Concurrent detail fetches (per query_vulnerabilities call). OSV answers each
# GET /v1/vulns/{id} in roughly 0.5-2.5 s, and a legacy manifest can match a few
# hundred records: measured on 222 ids, 10 at a time took 16-28 s and 24 at a time
# about 5 s. Task 17.7 (87 ids of the demo sample, median of 3): 24 at a time 2.33 s,
# 32 at a time 2.26 s, 48 at a time 2.22 s, so 24 is kept.
DETAIL_CONCURRENCY = 24

SEVERITY_UNKNOWN = "severity unknown"
NO_OSV_RECORDS_LABEL = "No known OSV records found — no OSV record does not mean safe"

SOURCE_DATABASE_SPECIFIC = "database_specific.severity"
SOURCE_CVSS = "cvss"
SOURCE_NONE = "none"

# Ranking used to pick a deduplicated finding's severity. Anything not listed
# (including "severity unknown") ranks lowest, so it can never outrank or be
# shown as CRITICAL.
_SEVERITY_RANK = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}

_OSV_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,127}$")


class _OSVFailure(Exception):
    """Internal: a failed OSV call, carrying the user-facing reason."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Pure helpers (domain layer)
# ---------------------------------------------------------------------------

_CVSS3_WEIGHTS = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
    "AC": {"L": 0.77, "H": 0.44},
    "UI": {"N": 0.85, "R": 0.62},
    "S": {"U": None, "C": None},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0},
    "I": {"H": 0.56, "L": 0.22, "N": 0.0},
    "A": {"H": 0.56, "L": 0.22, "N": 0.0},
    "PR": {"N": None, "L": None, "H": None},
}
_PR_UNCHANGED = {"N": 0.85, "L": 0.62, "H": 0.27}
_PR_CHANGED = {"N": 0.85, "L": 0.68, "H": 0.5}


def _roundup(value: float) -> float:
    """CVSS v3.1 Roundup: smallest 1-decimal number >= value, float-safe."""
    int_input = round(value * 100000)
    if int_input % 10000 == 0:
        return int_input / 100000.0
    return (math.floor(int_input / 10000) + 1) / 10.0


def cvss3_base_score(vector: str) -> Optional[float]:
    """
    Compute the CVSS v3.0/v3.1 base score from a vector string.

    Returns None for anything that is not a complete, well-formed v3 vector
    (including CVSS v2 and v4 vectors). We do not guess scores we cannot compute.
    """
    if not isinstance(vector, str):
        return None
    parts = vector.strip().split("/")
    if not parts or parts[0] not in ("CVSS:3.0", "CVSS:3.1"):
        return None

    metrics: dict[str, str] = {}
    for part in parts[1:]:
        key, sep, val = part.partition(":")
        if not sep or not key or not val:
            return None
        if key in metrics:
            return None  # duplicated metric: malformed
        metrics[key] = val

    for key, allowed in _CVSS3_WEIGHTS.items():
        if metrics.get(key) not in allowed:
            return None

    changed = metrics["S"] == "C"
    av = _CVSS3_WEIGHTS["AV"][metrics["AV"]]
    ac = _CVSS3_WEIGHTS["AC"][metrics["AC"]]
    ui = _CVSS3_WEIGHTS["UI"][metrics["UI"]]
    pr = (_PR_CHANGED if changed else _PR_UNCHANGED)[metrics["PR"]]
    c = _CVSS3_WEIGHTS["C"][metrics["C"]]
    i = _CVSS3_WEIGHTS["I"][metrics["I"]]
    a = _CVSS3_WEIGHTS["A"][metrics["A"]]

    iss = 1 - (1 - c) * (1 - i) * (1 - a)
    if changed:
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
    else:
        impact = 6.42 * iss
    exploitability = 8.22 * av * ac * pr * ui

    if impact <= 0:
        return 0.0
    if changed:
        return _roundup(min(1.08 * (impact + exploitability), 10))
    return _roundup(min(impact + exploitability, 10))


def cvss_band(score: float) -> Optional[str]:
    """Map a CVSS base score to a label; 0.0 (or out of range) is not usable."""
    if score is None or score <= 0 or score > 10:
        return None
    if score < 4.0:
        return "LOW"
    if score < 7.0:
        return "MODERATE"
    if score < 9.0:
        return "HIGH"
    return "CRITICAL"


def derive_severity(record: dict) -> tuple[str, str]:
    """
    Derive (label, source) from an OSV record, using only documented fields (R5.6).

    1. database_specific.severity, if a non-empty string (R5.3).
    2. Else the highest CVSS v3 base score among severity[] entries of type
       CVSS_V3, mapped to LOW/MODERATE/HIGH/CRITICAL (R5.3).
    3. Else ("severity unknown", "none") (R5.5).

    Limitation: CVSS_V2 and CVSS_V4 vectors are not scored. If a record only has
    those (or an unparseable v3 vector), the result is "severity unknown" rather
    than a guess.
    """
    if not isinstance(record, dict):
        return SEVERITY_UNKNOWN, SOURCE_NONE

    db_specific = record.get("database_specific")
    if isinstance(db_specific, dict):
        sev = db_specific.get("severity")
        if isinstance(sev, str) and sev.strip():
            return sev.strip().upper(), SOURCE_DATABASE_SPECIFIC

    best: Optional[float] = None
    severities = record.get("severity")
    if isinstance(severities, list):
        for entry in severities:
            if not isinstance(entry, dict) or entry.get("type") != "CVSS_V3":
                continue
            score = cvss3_base_score(entry.get("score"))
            if score is not None and (best is None or score > best):
                best = score
    if best is not None:
        label = cvss_band(best)
        if label is not None:
            return label, SOURCE_CVSS

    return SEVERITY_UNKNOWN, SOURCE_NONE


def severity_rank(label: str) -> int:
    """Rank for choosing a finding's severity; unknown labels rank 0."""
    return _SEVERITY_RANK.get(label, 0)


def dedup_advisories(advisories: list[Advisory]) -> list[Finding]:
    """
    Collapse advisories sharing any id (record id or alias) into findings (R5.2).

    Union-find over all ids; each connected component containing at least one
    record becomes one Finding. Every advisory lands in exactly one finding.
    Findings keep the order of their first advisory.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:  # path compression
            parent[x], x = root, parent[x]
        return root

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for adv in advisories:
        find(adv.osv_id)
        for alias in adv.aliases:
            union(adv.osv_id, alias)

    groups: dict[str, list[Advisory]] = {}
    for adv in advisories:
        groups.setdefault(find(adv.osv_id), []).append(adv)

    findings: list[Finding] = []
    for members in groups.values():
        ids: list[str] = []
        for adv in members:
            for id_ in [adv.osv_id, *adv.aliases]:
                if id_ not in ids:
                    ids.append(id_)
        best = members[0]
        for adv in members[1:]:
            if severity_rank(adv.severity_label) > severity_rank(best.severity_label):
                best = adv
        if severity_rank(best.severity_label) == 0:
            # No member has a recognised label: report unknown, never critical.
            label, source = SEVERITY_UNKNOWN, SOURCE_NONE
            for adv in members:
                if adv.severity_source != SOURCE_NONE:
                    label, source = adv.severity_label, adv.severity_source
                    break
        else:
            label, source = best.severity_label, best.severity_source
        findings.append(
            Finding(ids=ids, advisories=members, severity_label=label, severity_source=source)
        )
    return findings


def _parse_timestamp(value: object) -> Optional[datetime]:
    """Parse an OSV RFC 3339 timestamp (may end in Z, may have >6 fractional digits)."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None  # RFC 3339 requires an offset; a naive time is not guessed (R2.12)
    return parsed.astimezone(timezone.utc)


def build_advisory(osv_id: str, record: dict, fetched_at: datetime) -> Advisory:
    """Build an Advisory from a full OSV record (pure)."""
    aliases_raw = record.get("aliases") if isinstance(record, dict) else None
    aliases: list[str] = []
    if isinstance(aliases_raw, list):
        for alias in aliases_raw:
            if isinstance(alias, str) and alias and alias != osv_id and alias not in aliases:
                aliases.append(alias)
    label, source = derive_severity(record)
    return Advisory(
        osv_id=osv_id,
        aliases=aliases,
        modified_at=_parse_timestamp(record.get("modified")) if isinstance(record, dict) else None,
        severity_label=label,
        severity_source=source,
        url=f"{OSV_WEB_BASE}/{quote(osv_id, safe='')}",
        evidence=Evidence(
            source=EvidenceSource.OSV,
            url=_detail_url(osv_id),
            fetched_at=fetched_at,
        ),
    )


def found_label(raw_count: int, dedup_count: int) -> str:
    """Label for a package with OSV records (R5.2, R5.4)."""
    if raw_count == 0:
        return NO_OSV_RECORDS_LABEL
    return (
        f"{dedup_count} known OSV finding(s) after alias dedup ({raw_count} raw record(s)) "
        "— a known OSV finding is not proof of exploitability"
    )


# ---------------------------------------------------------------------------
# Adapter layer (HTTP + cache)
# ---------------------------------------------------------------------------


def _detail_url(osv_id: str) -> str:
    return f"{OSV_API_BASE}/vulns/{quote(osv_id, safe='')}"


def _query_item(name: str, version: str) -> dict:
    return {"package": {"name": name, "ecosystem": "PyPI"}, "version": version}


def _query_hash(name: str, version: str) -> str:
    payload = json.dumps(_query_item(name, version), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _failure_reason(exc: Exception) -> str:
    if isinstance(exc, _OSVFailure):
        return exc.reason
    if isinstance(exc, httpx.TimeoutException):
        return "OSV timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"OSV unreachable (HTTP {exc.response.status_code})"
    if isinstance(exc, (httpx.RequestError, httpx.HTTPError)):
        return "OSV unreachable"
    if isinstance(exc, ValueError):
        return "invalid response from OSV"
    return "OSV lookup failed"


async def _post_batch(client: httpx.AsyncClient, items: list[dict]) -> list[dict]:
    """POST one querybatch request; return results aligned with items."""
    # One retry after a timeout, connection error or HTTP 5xx (R2.14).
    response = await retry_once(lambda: client.post(OSV_QUERYBATCH_URL, json={"queries": items}), is_server_error)
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise _OSVFailure("invalid response from OSV")
    results = body.get("results")
    if not isinstance(results, list) or len(results) != len(items):
        raise _OSVFailure("invalid response from OSV")
    for result in results:
        if not isinstance(result, dict):
            raise _OSVFailure("invalid response from OSV")
    return results


def _extract_ids(result: dict) -> list[str]:
    """Vuln ids from one batch result; a result without "vulns" is empty."""
    vulns = result.get("vulns", [])
    if vulns is None:
        return []
    if not isinstance(vulns, list):
        raise _OSVFailure("invalid response from OSV")
    ids: list[str] = []
    for vuln in vulns:
        if not isinstance(vuln, dict):
            raise _OSVFailure("invalid response from OSV")
        vid = vuln.get("id")
        if not isinstance(vid, str) or not _OSV_ID_RE.match(vid):
            raise _OSVFailure("invalid response from OSV")
        ids.append(vid)
    return ids


async def _batch_lookup(
    client: httpx.AsyncClient, keys: list[tuple[str, str]]
) -> tuple[dict[int, list[str]], dict[int, str]]:
    """
    Run querybatch for keys (index-aligned), following pagination.

    Returns (ids per index, failure reason per index).
    """
    ids: dict[int, list[str]] = {i: [] for i in range(len(keys))}
    failures: dict[int, str] = {}
    # (index, page_token or None)
    pending: list[tuple[int, Optional[str]]] = [(i, None) for i in range(len(keys))]

    rounds = 0
    while pending:
        rounds += 1
        if rounds > MAX_PAGE_ROUNDS:
            for idx, _ in pending:
                failures[idx] = "OSV pagination did not terminate"
            break
        next_pending: list[tuple[int, Optional[str]]] = []
        for start in range(0, len(pending), MAX_BATCH_SIZE):
            chunk = pending[start : start + MAX_BATCH_SIZE]
            items = []
            for idx, token in chunk:
                item = _query_item(*keys[idx])
                if token:
                    item["page_token"] = token
                items.append(item)
            try:
                results = await _post_batch(client, items)
            except Exception as exc:  # R2.10: never propagate
                reason = _failure_reason(exc)
                for idx, _ in chunk:
                    failures[idx] = reason
                continue
            for (idx, _), result in zip(chunk, results):
                try:
                    ids[idx].extend(_extract_ids(result))
                except Exception as exc:
                    failures[idx] = _failure_reason(exc)
                    continue
                token = result.get("next_page_token")
                if isinstance(token, str) and token:
                    next_pending.append((idx, token))
        pending = [(i, t) for i, t in next_pending if i not in failures]
    return ids, failures


async def _fetch_detail(
    client: httpx.AsyncClient, cache: Cache, osv_id: str, sem: asyncio.Semaphore
) -> tuple[dict, datetime]:
    """(full OSV record, when it was fetched) for osv_id, cache first. Raises on failure."""
    entry = cache.get_osv_details_entry(osv_id)
    if entry is not None and isinstance(entry[0], dict):
        return entry
    async with sem:
        response = await retry_once(lambda: client.get(_detail_url(osv_id)), is_server_error)  # R2.14
    response.raise_for_status()
    record = response.json()
    if not isinstance(record, dict):
        raise _OSVFailure("invalid response from OSV")
    return record, cache.set_osv_details(osv_id, record)


def _unknown(name: str, version: str, reason: str, url: Optional[str], now: datetime) -> PackageVulns:
    return PackageVulns(
        package_name=name,
        version=version,
        unknown_reason=reason,
        label=f"Vulnerability status unknown: {reason}",
        evidence=Evidence(source=EvidenceSource.UNKNOWN, url=url, fetched_at=now),
    )


def _dedupe_keys(packages: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    for pkg in packages:
        key = (pkg[0], pkg[1])
        if key not in seen:
            seen.append(key)
    return seen


async def query_vulnerabilities(
    packages: list[tuple[str, str]],
    cache: Cache,
    http_client: Optional[httpx.AsyncClient] = None,
) -> OSVResult:
    """
    Look up known OSV records for (canonical_name, version) pairs.

    Implements R5.1-R5.6. Any failure yields an Unknown PackageVulns with a
    reason (R2.8); no exception propagates (R2.10).
    """
    keys: list[tuple[str, str]] = []
    try:
        keys = _dedupe_keys(packages)
    except Exception:
        return OSVResult(per_package={})
    if not keys:
        return OSVResult(per_package={})

    should_close = False
    try:
        if http_client is None:
            http_client = httpx.AsyncClient(timeout=HTTP_TIMEOUT)
            should_close = True
        return await _query(keys, cache, http_client)
    except Exception as exc:  # R2.10: last-resort guard
        now = datetime.now(timezone.utc)
        reason = _failure_reason(exc)
        return OSVResult(
            per_package={k: _unknown(k[0], k[1], reason, OSV_QUERYBATCH_URL, now) for k in keys}
        )
    finally:
        if should_close and http_client is not None:
            try:
                await http_client.aclose()
            except Exception:
                pass


async def _query(
    keys: list[tuple[str, str]], cache: Cache, client: httpx.AsyncClient
) -> OSVResult:
    now = datetime.now(timezone.utc)
    per_package: dict[tuple[str, str], PackageVulns] = {}
    ids_by_key: dict[tuple[str, str], list[str]] = {}

    # Normalise names for the query; skip anything without a version (R2.6:
    # an unversioned OSV query would return every record for the package).
    query_keys: dict[tuple[str, str], tuple[str, str]] = {}
    for key in keys:
        name, version = key
        if not isinstance(name, str) or not name or not isinstance(version, str) or not version.strip():
            per_package[key] = _unknown(
                str(name), str(version), "Unpinned: OSV not queried", None, now
            )
            continue
        query_keys[key] = (canonicalize_name(name), version.strip())

    # Batch ids: cache first, then querybatch for the rest (R2.5, R5.1).
    to_fetch: list[tuple[str, str]] = []
    queried_at: dict[tuple[str, str], datetime] = {}  # real time of each batch lookup
    for key, qkey in query_keys.items():
        entry = cache.get_osv_query_entry(_query_hash(*qkey))
        cached = entry[0] if entry is not None else None
        if isinstance(cached, dict) and isinstance(cached.get("ids"), list):
            ids_by_key[key] = [i for i in cached["ids"] if isinstance(i, str)]
            queried_at[key] = entry[1]
        else:
            to_fetch.append(key)

    if to_fetch:
        ids, failures = await _batch_lookup(client, [query_keys[k] for k in to_fetch])
        for idx, key in enumerate(to_fetch):
            if idx in failures:
                per_package[key] = _unknown(
                    key[0], key[1], failures[idx], OSV_QUERYBATCH_URL, now
                )
                continue
            unique = list(dict.fromkeys(ids[idx]))
            ids_by_key[key] = unique
            queried_at[key] = cache.set_osv_query(_query_hash(*query_keys[key]), {"ids": unique})

    # Per-id details, once per distinct id (R5.1).
    distinct_ids = list(dict.fromkeys(i for ids in ids_by_key.values() for i in ids))
    sem = asyncio.Semaphore(DETAIL_CONCURRENCY)
    outcomes = await asyncio.gather(
        *(_fetch_detail(client, cache, i, sem) for i in distinct_ids),
        return_exceptions=True,
    )
    records: dict[str, dict] = {}
    record_times: dict[str, datetime] = {}
    detail_failures: dict[str, str] = {}
    for osv_id, outcome in zip(distinct_ids, outcomes):
        if isinstance(outcome, BaseException):
            if not isinstance(outcome, Exception):
                raise outcome  # e.g. CancelledError: do not swallow
            detail_failures[osv_id] = _failure_reason(outcome)
        else:
            records[osv_id], record_times[osv_id] = outcome

    for key, ids in ids_by_key.items():
        name, version = query_keys[key]
        failed = [i for i in ids if i in detail_failures]
        if failed:
            # Without the full record we cannot dedup aliases or read severity.
            reason = (
                f"{detail_failures[failed[0]]} while fetching OSV record(s) "
                f"{', '.join(failed)}"
            )
            per_package[key] = _unknown(key[0], key[1], reason, _detail_url(failed[0]), now)
            continue
        advisories = [build_advisory(i, records[i], record_times[i]) for i in ids]
        findings = dedup_advisories(advisories)
        per_package[key] = PackageVulns(
            package_name=name,
            version=version,
            raw_count=len(advisories),
            dedup_count=len(findings),
            advisories=advisories,
            findings=findings,
            unknown_reason=None,
            label=found_label(len(advisories), len(findings)),
            evidence=Evidence(source=EvidenceSource.OSV, url=OSV_QUERYBATCH_URL, fetched_at=queried_at.get(key, now)),
        )

    # Preserve input order.
    return OSVResult(per_package={k: per_package[k] for k in keys})
