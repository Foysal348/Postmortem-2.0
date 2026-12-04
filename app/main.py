"""
FastAPI routes and orchestration for PostMortem 2.0 (P0 API).

Endpoints (P0, plus the P1 operating theatre and report routes):
- GET  /                                 the autopsy table page (templates/index.html)
- GET  /api                              JSON index of the API
- GET  /static/...                       CSS, JS and vendored Cytoscape for the page
- POST /api/patients                      upload a manifest (multipart "file" or JSON {"text"})
- POST /api/patients/sample               create the demo patient from samples/legacy_flask_requests.txt
- GET  /api/patients/{id}                 declared graph + conflicts + OSV, as JSON
- POST /api/patients/{id}/force-remove    blast radius of a hypothetical removal (R6)
- GET  /api/patients/{id}/versions/{pkg}  release versions, marked by target wheel (Set pin list)
- POST /api/patients/{id}/suggest         "Suggest a cure": candidate operations
- GET  /api/patients/{id}/plans           built-in candidate plans (demo patient only)
- POST /api/patients/{id}/operations      simulate remove_pin / set_pin / force_remove:
                                          edited manifest, exact diff, pip dry-run (R7)
- GET  /api/patients/{id}/report.md       surgical report as a Markdown download (R8)
- GET  /api/patients/{id}/report.json     the same report as a JSON download (R8)
                                          Both include the last successful /operations
                                          result for this patient, if any.

Orchestration of GET /api/patients/{id} (built once per patient, then memoized):
  metadata (R2) + Assumed versions (R10) -> declared graph (R3)
  -> query_vulnerabilities for the manifest pins (alongside the graph) and for the
     Assumed versions (one batch per expansion level, started as soon as that level
     is chosen, so it overlaps the next level) (R5, R10.3, R10.6)
  -> detect_conflicts + mark_conflicts (R4) -> OSV status.

Assumed nodes (version_source "assumed-latest") follow the same OSV rules as pinned
ones, with UNPINNED_OK in place of HEALTHY: conflict -> CONFLICT, a known finding ->
VULNERABLE, OSV unknown -> UNKNOWN, otherwise UNPINNED_OK. Never HEALTHY (R10.4).

How OSV outcomes map onto NodeStatus (applied after mark_conflicts):
- UNKNOWN stays UNKNOWN. OSV never relabels a node with missing metadata (R2.11).
  Its OSV data (if it has a pinned version, it is still queried) is exposed on the node.
- CONFLICT stays CONFLICT. Precedence: CONFLICT > VULNERABLE, because a conflict
  blocks any install. Neither fact is lost: the node also carries `vulnerable`,
  `finding_count` and an `osv` block.
- HEALTHY + at least one known OSV finding -> VULNERABLE.
- HEALTHY + OSV check did not complete (unreachable, timeout, invalid response, or not
  queried) -> UNKNOWN with unknown_reason "Vulnerability status unknown: <reason>".
  A node is healthy only if its OSV check actually ran and returned no records
  ("No known OSV records found - no OSV record does not mean safe", R5.4).
  The node's `metadata` block still says its metadata was recovered. Side effect:
  force-remove counts such a node as Unknown, so the impact may be marked incomplete.
  That is deliberately conservative.

Upload decisions:
- The request body is read with a hard byte cap before parsing (64 KB manifest plus
  envelope slack). Bodies over the cap get 413 without being fully read.
- File-level rejection by the validator (R1.3: >64 KB or >200 lines) -> 400, no patient.
- No acceptable requirement line at all (empty file, or every line rejected) -> 422,
  no patient. Otherwise 200: the patient is created from the accepted lines and the
  per-line errors are returned so the UI can name the offending lines (R1.2).
- Uploaded content is never written to disk (multipart parts stay in memory because
  the body is capped far below Starlette's spool threshold) and never logged.

State: an in-memory, size-capped patient store on app.state (session life only, no
persistence). One shared Cache and one shared httpx.AsyncClient live on app.state;
tests inject their own through create_app(cache=..., http_client=...).
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
import uuid
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from packaging.utils import canonicalize_name
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError
from starlette.datastructures import MutableHeaders, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.cache import Cache, get_cache
from app.graph import (
    DeclaredGraph,
    _pinned_version,
    root_applies,
    PackageNotInGraph,
    build_declared_graph_async,
    detect_conflicts,
    force_remove,
    mark_conflicts,
)
from app.models import (
    Operation,
    ParsedRequirement,
    ResolutionResult,
    Conflict,
    NodeStatus,
    OSVResult,
    PackageNode,
    PackageVulns,
    ValidationResult,
)
from app.osv import OSV_QUERYBATCH_URL, query_vulnerabilities
from app.osv import _unknown as osv_unknown
from app.report import export_report
from app.surgery.operations import OperationError, build_edited_manifest, compute_diff, unified_diff
from app.surgery.plans import DEMO_PLANS
from app.surgery.suggest import suggest_cure
from app.surgery.versions import VersionsUnavailable, fetch_versions
from app.surgery.worker import FAIL_LABEL, OK_LABEL, TARGET_LABEL, run_resolver
from app.validate import validate_manifest
from app.visual import VISUAL_LANGUAGE, worst_severity_label

# --- limits and constants ---------------------------------------------------

MAX_MANIFEST_BYTES = 64 * 1024  # R1.3; enforced exactly by validate_manifest
# Hard caps on the raw request body, checked before the body is fully read.
MAX_MULTIPART_BODY_BYTES = MAX_MANIFEST_BYTES + 16 * 1024  # boundary + headers slack
MAX_JSON_BODY_BYTES = MAX_MANIFEST_BYTES * 6 + 1024  # worst-case JSON escaping (\uXXXX)
MAX_PATIENTS = 200  # oldest patients are evicted beyond this (memory bound)
# R11.3: cold analyses fan out to hundreds of PyPI/OSV requests and tens of MB.
UPLOADS_PER_MINUTE = 10  # per client address, POST /api/patients and /api/patients/sample
ANALYSIS_CONCURRENCY = 2  # cold analyses running at once, whole app
ANALYSIS_WAIT_SECONDS = 15.0  # how long a cold analysis waits for a slot before 429
ANALYSIS_RETRY_AFTER_SECONDS = 5
ANALYSIS_BUSY = "Two autopsies are already underway; try again in a few seconds."

SAMPLE_NAME = "legacy_flask_requests"
SAMPLE_PATH = Path(__file__).resolve().parent.parent / "samples" / f"{SAMPLE_NAME}.txt"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
STATIC_DIR = Path(__file__).resolve().parent / "static"
# Legend sections, in display order: (VISUAL_LANGUAGE key, heading).
LEGEND_SECTIONS = [
    ("nodes", "Organs"),
    ("markers", "Markers"),
    ("edges", "Vessels"),
    ("ecg", "Heart monitor"),
    ("surgery", "Force remove (what-if)"),
    ("after", "After the surgery (simulation)"),
]

TARGET_ENV_LABEL = "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"
GRAPH_LABEL = (
    "Declared graph from the manifest and package metadata, evaluated for one target "
    "environment. Not a resolver result and not proof that the app runs."
)
CACHE_DB_ENV_VAR = "POSTMORTEM_CACHE_DB"
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)  # within the 60 s contract bound
USER_AGENT = "PostMortem/0.1 (dependency surgery lab)"

OSV_NOT_QUERIED_REASON = "OSV not queried: no pinned version"


# --- patient store ------------------------------------------------------------


@dataclass
class Analysis:
    """Memoized result of the GET pipeline for one patient."""

    graph: DeclaredGraph
    conflicts: list[Conflict]
    osv: dict[str, Optional[PackageVulns]]  # node id -> OSV outcome (None = not queried)
    metadata_status: dict[str, dict[str, Optional[str]]]  # node id -> status before OSV


@dataclass
class Patient:
    id: str
    validation: ValidationResult
    text: str = ""  # the uploaded manifest, in memory for the session only (R7.1 diff)
    analysis: Optional[Analysis] = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Body of the last successful POST /operations (no server temp path), for the report.
    last_surgery: Optional[dict] = None


class PatientStore:
    """In-memory patient store (session life only, no persistence, size-capped)."""

    def __init__(self, max_patients: int = MAX_PATIENTS) -> None:
        self._max = max_patients
        self._items: OrderedDict[str, Patient] = OrderedDict()

    def create(self, validation: ValidationResult, text: str = "") -> Patient:
        patient = Patient(id=uuid.uuid4().hex, validation=validation, text=text)
        self._items[patient.id] = patient
        while len(self._items) > self._max:
            self._items.popitem(last=False)
        return patient

    def get(self, patient_id: str) -> Optional[Patient]:
        return self._items.get(patient_id)

    def __len__(self) -> int:
        return len(self._items)


# --- shared resources -----------------------------------------------------------


def _default_cache() -> Cache:
    path = os.environ.get(CACHE_DB_ENV_VAR)
    return Cache(path, keep_open=True) if path else get_cache()


# Enough keep-alive connections for the concurrent PyPI and OSV requests of one patient.
HTTP_LIMITS = httpx.Limits(max_connections=64, max_keepalive_connections=48)


def _new_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, limits=HTTP_LIMITS, headers={"User-Agent": USER_AGENT})


def _cache(app: FastAPI) -> Cache:
    if app.state.cache is None:
        app.state.cache = _default_cache()
    return app.state.cache


def _client(app: FastAPI) -> httpx.AsyncClient:
    # Normally created by the lifespan; created lazily if the app runs without it.
    if app.state.http_client is None:
        app.state.http_client = _new_http_client()
        app.state.owns_http_client = True
    return app.state.http_client


# --- orchestration ------------------------------------------------------------------


def _osv_reason(pv: Optional[PackageVulns]) -> Optional[str]:
    if pv is None:
        return OSV_NOT_QUERIED_REASON
    return pv.unknown_reason


def _apply_osv_status(node: PackageNode, pv: Optional[PackageVulns]) -> None:
    """
    Map the OSV outcome onto NodeStatus (see module docstring for the rules).

    HEALTHY (pinned) and UNPINNED_OK (Assumed) follow the same rules; an Assumed node
    with no finding stays UNPINNED_OK, never HEALTHY (R10.4).
    """
    if node.status not in (NodeStatus.HEALTHY, NodeStatus.UNPINNED_OK):
        return  # UNKNOWN and CONFLICT are kept; VULNERABLE cannot occur yet
    if pv is None or pv.is_unknown:
        # Status first: PackageNode refuses an unknown_reason on a HEALTHY node (R2.11).
        node.status = NodeStatus.UNKNOWN
        node.unknown_reason = f"Vulnerability status unknown: {_osv_reason(pv)}"
    elif pv.findings:
        node.status = NodeStatus.VULNERABLE


def _node_version(node: PackageNode) -> Optional[str]:
    """The version the node was judged at: the pin, else the Assumed version."""
    return str(node.version) if node.version is not None else None


async def _guarded_osv(
    pairs: list[tuple[str, str]], cache: Cache, client: httpx.AsyncClient
) -> OSVResult:
    """query_vulnerabilities, with any escaping exception turned into Unknown results."""
    try:
        return await query_vulnerabilities(pairs, cache, client)
    except Exception as exc:  # query_vulnerabilities is not expected to raise
        now = datetime.now(timezone.utc)
        reason = str(exc) or type(exc).__name__
        return OSVResult(per_package={p: osv_unknown(p[0], p[1], reason, OSV_QUERYBATCH_URL, now) for p in pairs})


async def analyse(
    validation: ValidationResult, cache: Cache, client: httpx.AsyncClient
) -> Analysis:
    """
    Run metadata -> graph -> conflicts, and OSV, for one patient.

    The versions pinned in the manifest are known up front, so their OSV lookup runs
    at the same time as metadata recovery and graph expansion instead of after it.
    Assumed versions (R10) are reported level by level by the expansion
    (`on_assumed_versions`); each level's new (name, version) pairs start their own
    OSV batch at once, so OSV overlaps the expansion of the next level (R10.6). A
    pair is queried at most once; a re-chosen version is a new pair, and the result
    for an abandoned version is simply not used. Any final Assumed pair that was not
    reported (for example a graph builder without the callback) is queried in one
    last batch. Everything shares one httpx client and the cache, and nothing here
    raises.
    """
    keys = list(dict.fromkeys(
        (r.canonical_name, str(v))
        for r in validation.requirements
        if root_applies(r) and (v := _pinned_version(r)) is not None
    ))

    async def vulnerabilities() -> OSVResult:
        return await query_vulnerabilities(keys, cache, client) if keys else OSVResult()

    assumed_tasks: dict[tuple[str, str], asyncio.Future] = {}

    def start_assumed(pairs: list[tuple[str, str]]) -> None:
        new = [p for p in dict.fromkeys(pairs) if p not in assumed_tasks]
        if new:
            task = asyncio.ensure_future(_guarded_osv(new, cache, client))
            for pair in new:
                assumed_tasks[pair] = task

    try:
        graph, result = await asyncio.gather(
            build_declared_graph_async(
                validation.requirements, cache, client, on_assumed_versions=start_assumed,
            ),
            vulnerabilities(),
        )
        metadata_status = {
            n.id: {
                "status": "unknown" if n.status == NodeStatus.UNKNOWN else "recovered",
                "reason": n.unknown_reason,
            }
            for n in graph.nodes()
        }

        start_assumed([
            (n.id, str(n.assumed_version))
            for n in graph.nodes()
            if n.is_assumed and n.assumed_version is not None
        ])
        assumed_per_package: dict[tuple[str, str], PackageVulns] = {}
        for batch in await asyncio.gather(*dict.fromkeys(assumed_tasks.values())):
            assumed_per_package.update(batch.per_package)
    finally:
        for task in assumed_tasks.values():
            if not task.done():
                task.cancel()

    conflicts = detect_conflicts(graph)
    mark_conflicts(graph, conflicts)

    osv: dict[str, Optional[PackageVulns]] = {}
    for node in graph.nodes():
        pv = None
        if node.pinned_version is not None:
            pv = result.per_package.get((node.id, str(node.pinned_version)))
        elif node.is_assumed and node.assumed_version is not None:
            pv = assumed_per_package.get((node.id, str(node.assumed_version)))
        osv[node.id] = pv
        _apply_osv_status(node, pv)

    return Analysis(graph=graph, conflicts=conflicts, osv=osv, metadata_status=metadata_status)


async def _ensure_analysis(app: FastAPI, patient: Patient) -> Analysis:
    """
    The memoized analysis of a patient. Only cold work takes a slot of the app-wide
    analysis semaphore (R11.3); a memoized patient never waits. If no slot frees up
    within app.state.analysis_wait_seconds, the request gets a 429 with Retry-After.
    """
    if patient.analysis is None:
        async with patient.lock:
            if patient.analysis is None:
                gate: asyncio.Semaphore = app.state.analysis_gate
                try:
                    await asyncio.wait_for(gate.acquire(), app.state.analysis_wait_seconds)
                except asyncio.TimeoutError:
                    raise _too_many(ANALYSIS_BUSY, ANALYSIS_RETRY_AFTER_SECONDS)
                try:
                    patient.analysis = await analyse(patient.validation, _cache(app), _client(app))
                finally:
                    gate.release()
    return patient.analysis


# --- serialization ----------------------------------------------------------------


def _requirement_json(req) -> dict[str, Any]:
    return {
        "canonical_name": req.canonical_name,
        "extras": sorted(req.extras),
        "specifier": req.specifier,
        "marker": req.marker,
        "pinned": req.pinned,
        "line_number": req.line_number,
    }


def _upload_summary(validation: ValidationResult) -> dict[str, int]:
    reqs = validation.requirements
    pinned = sum(1 for r in reqs if r.pinned)
    return {
        "requirement_count": len(reqs),
        "pinned_count": pinned,
        "unpinned_count": len(reqs) - pinned,
        "error_count": len(validation.errors),
    }


def _osv_node_view(pv: Optional[PackageVulns]) -> dict[str, Any]:
    if pv is None or pv.is_unknown:
        reason = _osv_reason(pv)
        return {
            "status": "unknown",
            "reason": reason,
            "raw_count": None,
            "dedup_count": None,
            "label": pv.label if pv is not None else f"Vulnerability status unknown: {reason}",
        }
    return {
        "status": "checked",
        "reason": None,
        "raw_count": pv.raw_count,
        "dedup_count": pv.dedup_count,
        "label": pv.label,
    }


def _vulnerability_json(node: PackageNode, pv: Optional[PackageVulns]) -> dict[str, Any]:
    if pv is None:
        reason = OSV_NOT_QUERIED_REASON
        return {
            "version": _node_version(node),
            "raw_count": None,
            "dedup_count": None,
            "label": f"Vulnerability status unknown: {reason}",
            "is_unknown": True,
            "unknown_reason": reason,
            "evidence": None,
            "findings": [],
        }
    return {
        "version": pv.version,
        "raw_count": pv.raw_count,
        "dedup_count": pv.dedup_count,
        "label": pv.label,
        "is_unknown": pv.is_unknown,
        "unknown_reason": pv.unknown_reason,
        "evidence": pv.evidence.model_dump(mode="json"),
        "findings": [
            {
                "ids": list(f.ids),
                "severity_label": f.severity_label,
                "severity_source": f.severity_source,
                "advisories": [
                    {
                        "id": a.osv_id,
                        "aliases": list(a.aliases),
                        "url": a.url,
                        "modified_at": a.modified_at.isoformat() if a.modified_at else None,
                        "severity_label": a.severity_label,
                        "severity_source": a.severity_source,
                        "evidence": a.evidence.model_dump(mode="json"),
                    }
                    for a in f.advisories
                ],
            }
            for f in pv.findings
        ],
    }


def graph_json(patient: Patient) -> dict[str, Any]:
    """Serialize a patient's analysis for GET /api/patients/{id}."""
    analysis = patient.analysis
    assert analysis is not None
    graph = analysis.graph
    conflict_nodes = {n for c in analysis.conflicts for n in (c.requirer, c.required)}
    conflict_edges = {(c.requirer, c.required, c.specifier) for c in analysis.conflicts}

    nodes = []
    status_counts = {s.value: 0 for s in NodeStatus}
    for node in graph.nodes():
        pv = analysis.osv.get(node.id)
        status_counts[node.status.value] += 1
        pinned_version = str(node.pinned_version) if node.pinned_version is not None else None
        finding_count = len(pv.findings) if pv is not None and not pv.is_unknown else 0
        nodes.append(
            {
                "id": node.id,
                "canonical_name": node.canonical_name,
                # The pin, or the Assumed version (R10.2): check version_source.
                "version": _node_version(node),
                "pinned_version": pinned_version,
                "requested_spec": node.requested_spec,
                "pinned": node.pinned,
                "is_root": node.is_root,
                "status": node.status.value,
                "unknown_reason": node.unknown_reason,
                "evidence": node.evidence.model_dump(mode="json") if node.evidence else None,
                "version_source": node.version_source,
                "assumed_spec": node.assumed_spec,
                "version_evidence": (
                    node.version_evidence.model_dump(mode="json") if node.version_evidence else None
                ),
                # R2.13: False = the pinned version has no wheel for the target; None = not known.
                "target_wheel": node.target_wheel,
                # Evidence only where it backs a shown claim (the missing wheel).
                "target_wheel_evidence": (
                    node.target_wheel_evidence.model_dump(mode="json")
                    if node.target_wheel is False and node.target_wheel_evidence else None
                ),
                "metadata": analysis.metadata_status.get(
                    node.id, {"status": "unknown", "reason": None}
                ),
                "osv": _osv_node_view(pv),
                "vulnerable": finding_count > 0,
                "finding_count": finding_count,
                "in_conflict": node.id in conflict_nodes,
            }
        )

    edges = []
    for edge in graph.edges():
        data = edge.model_dump(mode="json")
        data["conflict"] = (edge.source, edge.target, edge.specifier) in conflict_edges
        edges.append(data)

    unknowns = [
        {"id": n.id, "reason": n.unknown_reason}
        for n in graph.nodes()
        if n.status == NodeStatus.UNKNOWN
    ]

    return {
        "patient_id": patient.id,
        "graph_kind": "declared",
        "graph_label": GRAPH_LABEL,
        "target_environment": dict(graph.target_env),
        "target_environment_label": TARGET_ENV_LABEL,
        "nodes": nodes,
        "edges": edges,
        "conflicts": [c.model_dump(mode="json") for c in analysis.conflicts],
        "unknowns": unknowns,
        "not_applicable": list(graph.not_applicable),
        "vulnerabilities": {n.id: _vulnerability_json(n, analysis.osv.get(n.id)) for n in graph.nodes()},
        "errors": [e.model_dump(mode="json") for e in patient.validation.errors],
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "conflict_count": len(analysis.conflicts),
            "unknown_count": len(unknowns),
            "status_counts": status_counts,
        },
    }


# --- upload helpers ---------------------------------------------------------------


class _UploadError(Exception):
    def __init__(self, status: int, reason: str, message: str, rejected: bool = False):
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message
        self.rejected = rejected

    def response(self) -> JSONResponse:
        return JSONResponse(
            status_code=self.status,
            content={
                "patient_id": None,
                "rejected": self.rejected,
                "errors": [
                    {"line_number": None, "message": self.message, "reason": self.reason}
                ],
            },
        )


def _too_large(cap: int) -> _UploadError:
    return _UploadError(
        413,
        "byte_size_exceeded",
        f"Request body exceeds {cap} bytes; manifests are limited to {MAX_MANIFEST_BYTES} bytes",
        rejected=True,
    )


async def _read_capped_body(request: Request, cap: int) -> bytes:
    """Read the body, refusing as soon as it exceeds `cap` bytes."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > cap:
                raise _too_large(cap)
        except ValueError:
            raise _UploadError(400, "bad_request", "Invalid Content-Length header")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > cap:
            raise _too_large(cap)
    return bytes(buf)


def _replay_request(request: Request, body: bytes) -> Request:
    """A Request over the already-read (capped) body, so Starlette can parse the form."""
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return Request(request.scope, receive)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _UploadError(400, "encoding", "Manifest must be UTF-8 text")


async def _manifest_text(request: Request) -> str:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type == "multipart/form-data":
        body = await _read_capped_body(request, MAX_MULTIPART_BODY_BYTES)
        try:
            form = await _replay_request(request, body).form(max_files=1, max_fields=10)
        except StarletteHTTPException as exc:  # R11.8: Starlette's 400 for a malformed body
            raise _UploadError(400, "bad_request", f"Malformed multipart body: {exc.detail}")
        try:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise _UploadError(400, "bad_request", 'Multipart upload needs a file field named "file"')
            return _decode(await upload.read())
        finally:
            await form.close()
    if content_type == "application/json":
        body = await _read_capped_body(request, MAX_JSON_BODY_BYTES)
        try:
            payload = json.loads(_decode(body))
        except (ValueError, RecursionError):  # R11.8: too deeply nested is RecursionError
            raise _UploadError(400, "bad_request", "Body is not valid JSON")
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise _UploadError(400, "bad_request", 'JSON body must be {"text": "<requirements>"}')
        return payload["text"]
    raise _UploadError(
        415, "unsupported_media_type", "Send multipart/form-data (field \"file\") or application/json"
    )


def _create_patient(app: FastAPI, text: str, extra: Optional[dict[str, Any]] = None) -> JSONResponse:
    validation = validate_manifest(text)
    errors = [e.model_dump(mode="json") for e in validation.errors]
    summary = _upload_summary(validation)

    if validation.rejected:  # R1.3 file-level rejection
        return JSONResponse(
            status_code=400,
            content={"patient_id": None, "rejected": True, "errors": errors, "requirements": [], "summary": summary},
        )
    if not validation.requirements:
        errors.append(
            {
                "line_number": None,
                "message": "No acceptable requirement lines; no patient was created",
                "reason": "no_valid_requirements",
            }
        )
        return JSONResponse(
            status_code=422,
            content={"patient_id": None, "rejected": True, "errors": errors, "requirements": [], "summary": summary},
        )

    patient = app.state.patients.create(validation, text)
    content = {
        "patient_id": patient.id,
        "requirements": [_requirement_json(r) for r in validation.requirements],
        "errors": errors,
        "rejected": False,
        "summary": summary,
    }
    if extra:
        content.update(extra)
    return JSONResponse(status_code=200, content=content)


def _get_patient(app: FastAPI, patient_id: str) -> Patient:
    patient = app.state.patients.get(patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="patient not found")
    return patient


def client_address(request: Request) -> str:
    """
    The client address every per-address limit keys on (R11.1).

    Assumes exactly one trusted proxy in front of the app (Render). That proxy appends
    the address it saw to X-Forwarded-For, so the RIGHT-MOST entry is the one the
    client cannot set; everything to its left is whatever the client sent. uvicorn
    runs with --proxy-headers --forwarded-allow-ips "*" (render.yaml, Dockerfile) and
    then reports the LEFTMOST entry as request.client, so request.client is not used
    while the header is present. Those flags stay: without them request.client would
    be the proxy for every visitor. Without the header (local runs, tests) the socket
    peer is used.
    """
    entries = [
        part.strip()
        for value in request.headers.getlist("x-forwarded-for")
        for part in value.split(",")
    ]
    entries = [e for e in entries if e]
    if entries:
        return entries[-1][:100]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _check_upload_limit(request: Request) -> None:
    """R11.3: per-address limit on creating patients (upload and demo sample)."""
    limiter: RateLimiter = request.app.state.uploads_limiter
    wait = limiter.retry_after(client_address(request))
    if wait is not None:
        raise _too_many(
            f"Easy, doctor: {limiter.limit} patients from your address in the last minute and the "
            f"slab needs to cool. Wait {int(wait + 0.999)} s, then try again.",
            wait,
        )


# --- routes ---------------------------------------------------------------------

router = APIRouter()


class ForceRemoveRequest(BaseModel):
    package: str = Field(..., min_length=1, max_length=200)


APP_NAME = "PostMortem 2.0"
TAGLINE = "Don't just scan your dependencies. Perform surgery before you change them."


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index_page(request: Request) -> HTMLResponse:
    """The autopsy table page."""
    return TEMPLATES.TemplateResponse(
        request,
        "index.html",
        {
            "name": APP_NAME,
            "tagline": TAGLINE,
            "target_environment": TARGET_ENV_LABEL,
            "visual_language": VISUAL_LANGUAGE,
            "legend_sections": LEGEND_SECTIONS,
        },
    )


@router.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    """Browsers ask for /favicon.ico whatever the page links; answer with the SVG icon, not a 404."""
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@router.get("/api")
async def api_index() -> dict[str, Any]:
    """JSON index of the API (served at GET / until task 12.2)."""
    return {
        "name": APP_NAME,
        "tagline": TAGLINE,
        "target_environment": TARGET_ENV_LABEL,
        "endpoints": [
            "POST /api/patients",
            "POST /api/patients/sample",
            "GET /api/patients/{id}",
            "POST /api/patients/{id}/force-remove",
            "GET /api/patients/{id}/versions/{package}",
            "POST /api/patients/{id}/suggest",
            "GET /api/patients/{id}/plans",
            "POST /api/patients/{id}/operations",
            "GET /api/patients/{id}/report.md",
            "GET /api/patients/{id}/report.json",
        ],
    }


@router.post("/api/patients")
async def create_patient(request: Request) -> JSONResponse:
    _check_upload_limit(request)  # before the body is read
    try:
        text = await _manifest_text(request)
    except _UploadError as exc:
        return exc.response()
    return _create_patient(request.app, text)


@router.post("/api/patients/sample")
async def create_sample_patient(request: Request) -> JSONResponse:
    _check_upload_limit(request)
    text = SAMPLE_PATH.read_text(encoding="utf-8")
    return _create_patient(request.app, text, extra={"sample": SAMPLE_NAME})


@router.get("/api/patients/{patient_id}")
async def get_patient(patient_id: str, request: Request) -> dict[str, Any]:
    patient = _get_patient(request.app, patient_id)
    await _ensure_analysis(request.app, patient)
    return graph_json(patient)


MAX_FORCE_REMOVE_BODY_BYTES = 1024  # {"package": "<name>"}: a name is at most 200 characters


@router.post("/api/patients/{patient_id}/force-remove")
async def force_remove_route(patient_id: str, request: Request) -> dict[str, Any]:
    # The body is read with a cap and validated here, not by FastAPI, which would read
    # a body of any size before validating it.
    try:
        raw = await _read_capped_body(request, MAX_FORCE_REMOVE_BODY_BYTES)
    except _UploadError as exc:  # 413 over the cap, 400 for a bad Content-Length
        detail = f"The body is over {MAX_FORCE_REMOVE_BODY_BYTES} bytes" if exc.status == 413 else exc.message
        raise HTTPException(status_code=exc.status, detail=detail)
    try:
        body = ForceRemoveRequest.model_validate_json(raw)
    except (PydanticValidationError, RecursionError):
        raise HTTPException(status_code=422, detail='The body must be JSON: {"package": "<name>"}')
    patient = _get_patient(request.app, patient_id)
    analysis = await _ensure_analysis(request.app, patient)
    try:
        result = force_remove(analysis.graph, body.package)
    except PackageNotInGraph as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return result.model_dump(mode="json")


# --- P1: simulate operations (R7) --------------------------------------------------

MAX_OPERATIONS = 10
MAX_OPERATIONS_BODY_BYTES = 8 * 1024
OPERATIONS_PER_MINUTE = 6  # per client address; each one may start a pip dry-run
RESOLVER_RUNS_PER_MINUTE = 20  # whole app, all addresses together (R11.2)
GLOBAL_KEY = "*"  # the one shared key of the global resolver limiter
RATE_WINDOW_SECONDS = 60.0
THEATRE_BUSY = (
    "The operating theatre is occupied: another surgery (a pip dry-run) is running. "
    "Wait a few seconds, then click Operate again."
)


class RateLimiter:
    """
    Sliding-window limit per key (a client address from client_address(), or one
    shared key for a global cap), in memory (one process).
    """

    def __init__(self, limit: int, window: float = RATE_WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic,
                 max_clients: int = 10_000) -> None:
        self.limit, self.window, self.clock, self.max_clients = limit, window, clock, max_clients
        self._hits: OrderedDict[str, deque] = OrderedDict()

    def retry_after(self, client: str) -> Optional[float]:
        """None and the request is counted, or the seconds to wait."""
        now = self.clock()
        hits = self._hits.pop(client, None) or deque()
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        self._hits[client] = hits
        while len(self._hits) > self.max_clients:
            self._hits.popitem(last=False)
        if len(hits) >= self.limit:
            return max(1.0, self.window - (now - hits[0]))
        hits.append(now)
        return None


def _too_many(detail: str, seconds: float) -> HTTPException:
    return HTTPException(status_code=429, detail=detail, headers={"Retry-After": str(int(seconds + 0.999))})
SURVIVES = "The patient survives"
DOES_NOT_SURVIVE = "The patient dies on the table"
INCONCLUSIVE = "The surgery was inconclusive"
# Always shown with the verdict (principle 2: a constraint pass is not "the app runs").
HONESTY_OK = OK_LABEL
HONESTY_FAIL = f"Constraints not satisfied for {TARGET_LABEL} - runtime not tested"
# R7.6: a run that did not finish is no verdict on the constraints at all.
HONESTY_INCONCLUSIVE = ("The resolver did not finish for CPython 3.12, Linux x86_64 (manylinux2014 / "
                        "glibc 2.17): nothing is known about these constraints")


def _verdict(resolution: ResolutionResult) -> tuple[str, str]:
    """(verdict, honesty line) for a resolver outcome; inconclusive is never "dies"."""
    if resolution.ok:
        return SURVIVES, HONESTY_OK
    if resolution.inconclusive:
        return INCONCLUSIVE, HONESTY_INCONCLUSIVE
    return DOES_NOT_SURVIVE, HONESTY_FAIL


def _osv_counts(pv: Optional[PackageVulns], version: Optional[str]) -> dict[str, Any]:
    """
    OSV counts for one package of a surgery. worst_severity is the worst known severity
    label among its findings, chosen like app/visual.worst_severity (None when there
    are no findings, none gives a known severity, or the status is Unknown), so the
    after-surgery overlay names it without guessing (R7.8).
    """
    if pv is None:
        return {"version": version, "raw_count": None, "dedup_count": None, "is_unknown": True,
                "unknown_reason": OSV_NOT_QUERIED_REASON, "label": f"Vulnerability status unknown: {OSV_NOT_QUERIED_REASON}",
                "worst_severity": None}
    worst = None if pv.is_unknown else worst_severity_label(f.severity_label for f in pv.findings)
    return {"version": pv.version, "raw_count": pv.raw_count, "dedup_count": pv.dedup_count,
            "is_unknown": pv.is_unknown, "unknown_reason": pv.unknown_reason, "label": pv.label,
            "worst_severity": worst}


def _parse_operations(body: Any) -> list[Operation]:
    """Accept {"operations": [...]} or a single operation object (design.md example)."""
    if isinstance(body, dict) and "kind" in body:
        items = [body]
    elif isinstance(body, dict) and isinstance(body.get("operations", []), list):
        items = body.get("operations", [])
    else:
        raise HTTPException(status_code=422, detail='Send {"operations": [{"kind": ..., "package": ...}]}')
    if len(items) > MAX_OPERATIONS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_OPERATIONS} operations per request")
    try:
        return [Operation.model_validate(item) for item in items]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid operation: {exc.errors()[0]['msg'] if hasattr(exc, 'errors') else exc}")


@router.post("/api/patients/{patient_id}/operations")
async def operations_route(patient_id: str, request: Request) -> dict[str, Any]:
    """
    Simulate operations on the manifest (R7.1-R7.4): edited manifest, exact diff, pip
    dry-run for the fixed target, OSV before vs after. Nothing changes on the server.
    An empty list resolves the manifest as uploaded (the baseline). The client compares
    up to three candidates by calling this once per candidate (R7.5).
    """
    patient = _get_patient(request.app, patient_id)
    wait = request.app.state.operations_limiter.retry_after(client_address(request))
    if wait is not None:
        limit = request.app.state.operations_limiter.limit
        raise _too_many(
            f"Easy, doctor: {limit} operations from your address in the last minute and the ghosts need "
            f"to rest. Wait {int(wait + 0.999)} s, then click Operate again.",
            wait,
        )
    try:
        raw = await _read_capped_body(request, MAX_OPERATIONS_BODY_BYTES)
    except _UploadError:
        raise HTTPException(status_code=413, detail=f"The operation list is over {MAX_OPERATIONS_BODY_BYTES} bytes")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):  # R11.8: too deeply nested is RecursionError
        raise HTTPException(status_code=422, detail="The body must be JSON")
    operations = _parse_operations(body)
    started = time.perf_counter()
    analysis = await _ensure_analysis(request.app, patient)

    impacts = []
    for op in operations:
        if op.kind == "force_remove":
            try:
                impacts.append(force_remove(analysis.graph, op.package).model_dump(mode="json"))
            except PackageNotInGraph as exc:
                raise HTTPException(status_code=404, detail=str(exc))
    try:
        edited = build_edited_manifest(patient.text, operations)
    except OperationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # One resolver run at a time for the whole app: a second request gets a 429
    # instead of queueing pip processes (each takes 3-12 s and up to 60 s).
    slot: asyncio.Lock = request.app.state.resolver_slot
    if slot.locked():
        raise _too_many(THEATRE_BUSY, 5)
    # R11.2: the global cap counts only runs that really start (checked after the
    # per-address limit and the busy check; no await between here and the acquire).
    resolver_limiter: RateLimiter = request.app.state.resolver_limiter
    wait = resolver_limiter.retry_after(GLOBAL_KEY)
    if wait is not None:
        raise _too_many(
            f"The theatre is exhausted: {resolver_limiter.limit} surgeries from all visitors in the "
            f"last minute, and the ghosts need to rest. Wait {int(wait + 0.999)} s, then click "
            "Operate again.",
            wait,
        )
    async with slot:
        resolver_started = time.perf_counter()
        resolution = await request.app.state.resolver(edited.requirements)
        resolver_seconds = time.perf_counter() - resolver_started

    osv_before = {
        node.id: _osv_counts(analysis.osv.get(node.id), str(node.pinned_version))
        for node in analysis.graph.nodes()
        if node.pinned_version is not None
    }
    osv_after = None
    if resolution.ok and resolution.resolved:
        after = await query_vulnerabilities(list(resolution.resolved.items()), _cache(request.app), _client(request.app))
        osv_after = {name: _osv_counts(after.per_package.get((name, version)), version)
                     for name, version in resolution.resolved.items()}

    diff = compute_diff(patient.text, edited)  # from the edit's origin mapping (P7)
    verdict, honesty = _verdict(resolution)
    response = {
        "patient_id": patient.id,
        "operations": [op.model_dump() for op in operations],
        "notes": edited.notes,
        "changed": edited.changed,
        "edited_manifest": edited.text,
        "diff": [
            {**d.model_dump(), "line": d.new_line if d.type == "added" else d.old_line}
            for d in diff
        ],
        "unified_diff": unified_diff(patient.text, edited),
        "resolution": resolution.model_dump(mode="json"),
        "verdict": verdict,
        "honesty": honesty,
        "osv_before": osv_before,
        "osv_after": osv_after,
        "force_remove": impacts,
        "timing": {
            "resolver_seconds": round(resolver_seconds, 2),
            "total_seconds": round(time.perf_counter() - started, 2),
        },
    }
    # Only a 200 reaches this point; every refusal above raised before it. An
    # inconclusive run is stored too, with its own verdict and resolution.inconclusive,
    # so the report names the surgery the user last ran and says nothing is known,
    # instead of silently showing an older verdict as if it were current (R7.6, R8).
    stored = copy.deepcopy(response)
    stored["resolution"]["raw_report_path"] = None  # a server temp file, never reported
    patient.last_surgery = stored
    return response

# --- P1: the operating theatre helpers (versions, suggest a cure, demo plans) ----------

VERSIONS_CONCURRENCY = 10
# R11.7, per client address. The drawer asks /versions once per organ it opens (the
# demo patient has about a dozen organs), so 30 leaves room for clicking through all of
# them. A cold /suggest fans out up to about 200 Simple API fetches, so it gets 10.
VERSIONS_PER_MINUTE = 30
SUGGEST_PER_MINUTE = 10


def _check_address_limit(request: Request, limiter: RateLimiter, what: str) -> None:
    """429 + Retry-After once this client address has made `limiter.limit` calls this minute."""
    wait = limiter.retry_after(client_address(request))
    if wait is not None:
        raise _too_many(
            f"Easy, doctor: {limiter.limit} {what} from your address in the last minute and the "
            f"archive needs to rest. Wait {int(wait + 0.999)} s, then try again.",
            wait,
        )


@router.get("/api/patients/{patient_id}/versions/{package}")
async def versions_route(patient_id: str, package: str, request: Request) -> dict[str, Any]:
    """Release versions of an organ in this patient, newest first, marked by whether each
    has a wheel for the target (for the drawer's "Set pin" list)."""
    patient = _get_patient(request.app, patient_id)
    _check_address_limit(request, request.app.state.versions_limiter, "version lists")
    analysis = await _ensure_analysis(request.app, patient)
    name = canonicalize_name(package)
    if name not in analysis.graph.graph:
        raise HTTPException(status_code=404, detail=f"{name} is not an organ of this patient")
    try:
        index = await fetch_versions(name, _cache(request.app), _client(request.app))
    except VersionsUnavailable as exc:
        raise HTTPException(status_code=502, detail=f"The versions of {name} could not be listed: {exc}")
    return index.as_json()


@router.post("/api/patients/{patient_id}/suggest")
async def suggest_route(patient_id: str, request: Request) -> dict[str, Any]:
    """Suggested operations ("Suggest a cure"); see app/surgery/suggest.py for the rules."""
    patient = _get_patient(request.app, patient_id)
    _check_address_limit(request, request.app.state.suggest_limiter, "cure suggestions")
    analysis = await _ensure_analysis(request.app, patient)
    wanted = list(dict.fromkeys(
        [c.required for c in analysis.conflicts]
        + [n.id for n in analysis.graph.nodes() if n.is_root and n.pinned_version is not None]
    ))
    sem = asyncio.Semaphore(VERSIONS_CONCURRENCY)
    errors: dict[str, str] = {}

    async def one(name: str):
        async with sem:
            try:
                return await fetch_versions(name, _cache(request.app), _client(request.app))
            except VersionsUnavailable as exc:
                errors[name] = str(exc)
                return None

    indexes = dict(zip(wanted, await asyncio.gather(*(one(n) for n in wanted))))
    return {"patient_id": patient.id, **suggest_cure(analysis.graph, analysis.conflicts, indexes, errors)}


@router.get("/api/patients/{patient_id}/plans")
async def plans_route(patient_id: str, request: Request) -> dict[str, Any]:
    """Built-in candidate plans: only for the demo patient (the manifest as shipped)."""
    patient = _get_patient(request.app, patient_id)
    is_demo = patient.text == SAMPLE_PATH.read_text(encoding="utf-8")
    return {"patient_id": patient.id, "demo": is_demo, "plans": DEMO_PLANS if is_demo else []}

# --- P1: surgical report (R8) ------------------------------------------------------------

DEMO_PATIENT_NAME = f"{SAMPLE_NAME}.txt (demo patient)"


async def _report(request: Request, patient_id: str) -> tuple[Patient, str, str]:
    patient = _get_patient(request.app, patient_id)
    await _ensure_analysis(request.app, patient)
    is_demo = patient.text == SAMPLE_PATH.read_text(encoding="utf-8")
    markdown, json_text = export_report(
        graph_json(patient),
        patient.last_surgery,
        requirement_count=len(patient.validation.requirements),
        patient_name=DEMO_PATIENT_NAME if is_demo else None,
    )
    return patient, markdown, json_text


def _attachment(patient: Patient, extension: str) -> dict[str, str]:
    # Built in code only: the id is our own uuid hex, the extension a literal.
    return {"Content-Disposition": f'attachment; filename="postmortem-report-{patient.id[:8]}.{extension}"'}


@router.get("/api/patients/{patient_id}/report.md")
async def report_markdown_route(patient_id: str, request: Request) -> Response:
    """The surgical report as Markdown (R8.1), sent as a download."""
    patient, markdown, _ = await _report(request, patient_id)
    return Response(content=markdown, media_type="text/markdown; charset=utf-8",
                    headers=_attachment(patient, "md"))


@router.get("/api/patients/{patient_id}/report.json")
async def report_json_route(patient_id: str, request: Request) -> Response:
    """The same report as JSON (R8.1), from the same SurgeryReport, sent as a download."""
    patient, _, json_text = await _report(request, patient_id)
    return Response(content=json_text, media_type="application/json", headers=_attachment(patient, "json"))

# --- app factory --------------------------------------------------------------------


Resolver = Callable[[list[ParsedRequirement]], Awaitable[ResolutionResult]]

# R11.5. The page loads only its own scripts and styles plus the Google Fonts CSS and
# font files. The <script type="application/json"> data block is never executed, so
# script-src 'self' allows it. Cytoscape inserts one <style> element with exactly
# ".__________cytoscape_container { position: relative; }"; its sha256 is allowed so
# the browser does not report a violation (app.css already sets position: relative on
# the graph container, so nothing breaks either way). No 'unsafe-inline'.
# The FastAPI /docs and /redoc pages load CDN scripts and do not render under it.
CYTOSCAPE_STYLE_HASH = "'sha256-pgvDUBa4IjFA2yuSJ2cqcyxmNYJMborsd0ORcRv9vw8='"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    f"style-src 'self' https://fonts.googleapis.com {CYTOSCAPE_STYLE_HASH}; "
    "font-src https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


INTERNAL_ERROR = "Internal error: the autopsy table slipped. Nothing was changed; try again."
_log = logging.getLogger("postmortem")


class SecurityHeadersMiddleware:
    """Pure ASGI middleware: adds SECURITY_HEADERS to every HTTP response (R11.5),
    including static files, 404s and 429s, without buffering the body.

    R11.8: it also answers an unhandled exception itself, with a JSON 500 that carries
    the headers and no traceback. Starlette's own 500 comes from ServerErrorMiddleware,
    which sits outside every user middleware, so it would skip the headers. The
    traceback goes to the server log only. An exception after the response started
    cannot be answered any more and is re-raised."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_with_headers(message: dict) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if started:
                raise
            _log.exception("Unhandled error on %s %s", scope.get("method"), scope.get("path"))
            response = JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR})
            await response(scope, receive, send_with_headers)


def create_app(
    cache: Optional[Cache] = None,
    http_client: Optional[httpx.AsyncClient] = None,
    resolver: Optional[Resolver] = None,
    operations_per_minute: int = OPERATIONS_PER_MINUTE,
    resolver_runs_per_minute: int = RESOLVER_RUNS_PER_MINUTE,
    uploads_per_minute: int = UPLOADS_PER_MINUTE,
    analysis_concurrency: int = ANALYSIS_CONCURRENCY,
    analysis_wait_seconds: float = ANALYSIS_WAIT_SECONDS,
    versions_per_minute: int = VERSIONS_PER_MINUTE,
    suggest_per_minute: int = SUGGEST_PER_MINUTE,
) -> FastAPI:
    """
    Build the FastAPI app. Tests pass an in-memory Cache and an httpx client on a
    MockTransport; at runtime both are created here / in the lifespan. A client passed
    in is owned by the caller and is not closed on shutdown. Tests pass a fake
    `resolver` instead of running pip, and smaller limits (R11.1-R11.3, R11.7).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        _cache(app)
        _client(app)
        try:
            yield
        finally:
            if app.state.owns_http_client and app.state.http_client is not None:
                await app.state.http_client.aclose()
                app.state.http_client = None
                app.state.owns_http_client = False

    app = FastAPI(
        title="PostMortem 2.0",
        description="Dependency surgery lab: declared graph, conflicts, OSV findings, force remove.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.cache = cache
    app.state.http_client = http_client
    app.state.owns_http_client = False
    app.state.patients = PatientStore()
    app.state.resolver = resolver or run_resolver
    app.state.resolver_slot = asyncio.Lock()
    app.state.operations_limiter = RateLimiter(operations_per_minute)
    app.state.resolver_limiter = RateLimiter(resolver_runs_per_minute)
    app.state.uploads_limiter = RateLimiter(uploads_per_minute)
    app.state.versions_limiter = RateLimiter(versions_per_minute)
    app.state.suggest_limiter = RateLimiter(suggest_per_minute)
    app.state.analysis_gate = asyncio.Semaphore(analysis_concurrency)
    app.state.analysis_wait_seconds = analysis_wait_seconds
    app.add_middleware(SecurityHeadersMiddleware)
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


app = create_app()
