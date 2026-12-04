# Implementation Plan: PostMortem 2.0

## Overview

PostMortem 2.0 is an interactive dependency surgery lab for Python projects, built as a single-process FastAPI application with a gothic autopsy-table UI. The P0 build implements R1–R6 and R9: input validation, metadata recovery, declared graph construction, conflict detection, vulnerability discovery, force-remove, and the data-driven gothic frontend. R7 (Simulation) and R8 (Surgical Report) are P1-deferred and included as optional tasks at the end.

Implementation follows the design in `.kiro/specs/postmortem/design.md` and the requirements in `.kiro/specs/postmortem/requirements.md`. The stack is Python 3.12, FastAPI, Jinja2, `packaging`, `networkx`, `httpx`, SQLite cache, Cytoscape.js, pytest + Hypothesis. Dependencies are managed with `uv`.

The domain layer (`validate.py`, `graph.py`, pure parsing in `metadata.py`/`osv.py`) is pure and is the target of property-based tests (P1–P6, P8, P9–P14). The adapter layer isolates all network/filesystem I/O so failures never escape as exceptions (R2.10).

## Tasks

- [x] 1. Set up project scaffold and core data models
  - [x] 1.1 Create project structure, pyproject.toml with uv, and directory layout
    - Create `app/`, `app/surgery/`, `app/templates/`, `app/static/`, `tests/unit/`, `tests/property/` directories per the design module layout
    - Create `pyproject.toml` with uv, declaring dependencies: fastapi, uvicorn, jinja2, packaging, networkx, httpx, pydantic; dev dependencies: pytest, hypothesis
    - Set up pytest configuration with `tests/unit` and `tests/property` as test paths
    - _Requirements: infrastructure — enables all_

  - [x] 1.2 Implement models.py with all Pydantic models and enums from the design
    - Implement `EvidenceSource` enum (pypi-json, wheel-metadata, osv, pip-report, unknown)
    - Implement `NodeStatus` enum (healthy, conflict, vulnerable, unknown) — the closed enum that makes "Unknown is never healthy" a structural guarantee (R2.11, R3.3)
    - Implement `Evidence`, `PackageNode`, `DependencyEdge`, `Conflict`, `Advisory`, `Finding`, `Operation`, `ResolutionResult`, `SurgeryReport` models with the fields and types specified in the design's Data Models section
    - _Requirements: R2.4, R2.11, R3.3, R4.1, R5.1–R5.3, R7.1, R8.1_

  - [x]* 1.3 Write unit tests verifying models import, load, and enum invariants
    - Test all models import correctly and can be instantiated with valid data
    - Test `NodeStatus.UNKNOWN != NodeStatus.HEALTHY` (structural invariant for R2.11)
    - Test `EvidenceSource` is a closed set of exactly five values
    - _Requirements: R2.4, R2.11, R3.3_

- [x] 2. Implement R1 input validation — validate.py
  - [x] 2.1 Implement strict PEP 508 subset parser, dangerous-construct rejection, normalization, duplicate detection, and unpinned detection
    - Implement `validate_manifest(text: str) -> ValidationResult` as a pure function (no I/O)
    - Processing order: byte size check >64 KB → reject (R1.3); line count >200 non-comment lines → reject (R1.3)
    - Per-line: strip inline comments at first `#`; reject lines starting with `-` as pip options (R1.2); parse with `packaging.requirements.Requirement.parse`; reject if parsed `.url` is non-None (URL/VCS/path) (R1.2); accept only `name[extras] specifier [; marker]` grammar (R1.1)
    - Normalize names with `canonicalize_name` (R1.4); detect duplicates by canonical name (R1.5); mark unpinned (non-`==` specifier) with `pinned = False` (R1.6)
    - Return `ValidationResult` with `requirements: list[ParsedRequirement]`, `errors: list[ValidationError]`, `rejected: bool`
    - _Requirements: R1.1, R1.2, R1.3, R1.4, R1.5, R1.6_

  - [x]* 2.2 Write property test P1: name normalization is idempotent
    - **Property 1: Name normalization is idempotent** — `norm(norm(x)) == norm(x)` for any package-name string
    - **Validates: Requirements 1.4**
    - Generator: random package-name strings with case variations, `_`, `-`, `.`, repeated separators

  - [x]* 2.3 Write property test P2: the validator never accepts a dangerous line
    - **Property 2: The validator never accepts a dangerous line** — any line containing a pip option, URL, VCS reference, or local path is rejected with the offending line number
    - **Validates: Requirements 1.1, 1.2**
    - Generator: random lines embedding URLs, VCS prefixes (`git+…`), pip options (`-r`, `-c`, `-e`, `--…`), local paths

  - [x]* 2.4 Write property test P9: the narrow-grammar parser round-trips
    - **Property 9: The narrow-grammar parser round-trips** — for any valid `name[extras] specifier [; marker]` line, parsing and re-serializing yields an equivalent requirement
    - **Validates: Requirements 1.1**
    - Generator: random valid narrow-grammar lines (name, optional extras, `==` specifier, optional marker)

  - [x]* 2.5 Write property test P10: duplicate detection keys on canonical names
    - **Property 10: Duplicate detection keys on canonical names** — two lines normalizing to the same PEP 503 name are duplicates; distinct canonical names are never duplicates
    - **Validates: Requirements 1.4, 1.5**
    - Generator: random pairs normalizing to one key + distinct-key pairs

  - [x]* 2.6 Write unit tests for R1.3 size and line limit boundaries
    - Boundary tests at 64 KB ±1 byte and 200 ±1 requirement lines
    - _Requirements: R1.3_

- [x] 3. Checkpoint — R1 input validation complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement R2 metadata recovery — metadata.py and cache.py
  - [x] 4.1 Implement cache.py SQLite caching for PyPI and OSV responses
    - Create SQLite schema: `pypi_metadata`, `osv_batch`, `osv_detail` tables per the design
    - TTL-based freshness (default 24h); cache key uses canonical name (R1.4)
    - Never cache failures as success: 404 cached as durable Unknown; timeout cached with short TTL
    - _Requirements: R2.5_

  - [x] 4.2 Implement PyPI JSON → wheel METADATA → Unknown fallback chain
    - Implement `recover_dependencies(req: ParsedRequirement, cache: Cache) -> MetadataResult`
    - R2.1: for pinned `name==version`, GET PyPI JSON, read `info.requires_dist`; each becomes a `DependencyEdge` with `evidence.source = "pypi-json"`
    - R2.2: if `requires_dist` missing/empty, find `bdist_wheel` in `releases[version]`, download wheel, read `.dist-info/METADATA` `Requires-Dist` headers without executing package code; `evidence.source = "wheel-metadata"`
    - R2.3: if no wheel exists → dependencies Unknown, `evidence.source = "unknown"`
    - R2.4: every edge records `Evidence` with source, url, fetched_at
    - Wheel METADATA parsed with `packaging.requirements.Requirement` for consistent semantics
    - _Requirements: R2.1, R2.2, R2.3, R2.4_

  - [x] 4.3 Implement failure handling for all external service failures
    - R2.6: skip metadata and OSV fetching for unpinned nodes (short-circuit, return Unknown)
    - R2.7: PyPI unreachable/timeout → `status = UNKNOWN`, `unknown_reason = "PyPI unreachable"/"PyPI timeout"`
    - R2.9: package/version not on PyPI (404) → `status = UNKNOWN`, `unknown_reason = "not found on PyPI"`
    - R2.10: all network/parse failures caught in adapter layer, converted to Unknown results; no exception ever propagates to caller
    - R2.11: Unknown node status is the `UNKNOWN` enum value, distinct from `HEALTHY` by construction
    - _Requirements: R2.6, R2.7, R2.9, R2.10, R2.11_

  - [x]* 4.4 Write property test P14: any external-service failure yields a result without raising
    - **Property 14: Any external-service failure yields a result without raising** — for any failure (PyPI/OSV unreachable, timeout, HTTP error, malformed JSON, wheel unzip error, not found), the system returns a result with Unknown status and does not raise
    - **Validates: Requirements 2.7, 2.8, 2.9, 2.10**
    - Generator: random failure modes injected via mock adapters

  - [x]* 4.5 Write integration tests for R2.1–R2.3 metadata recovery with recorded fixtures
    - Test PyPI JSON path with recorded fixture (including `flask 0.12.2` empty-`requires_dist` fallback to wheel METADATA)
    - Test no-wheel Unknown case (`markupsafe 1.0` sdist-only from Known Limitations)
    - Test 404 not-found case
    - _Requirements: R2.1, R2.2, R2.3, R2.9_

- [x] 5. Checkpoint — R2 metadata recovery complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Implement R3 declared graph and R4 conflict detection — graph.py
  - [x] 6.1 Implement declared graph builder with marker evaluation and Unknown status assignment
    - Implement `build_declared_graph(roots, metadata_lookup) -> DeclaredGraph` using `networkx.DiGraph`
    - R3.1: evaluate environment markers against the fixed `TARGET_ENV` (CPython 3.12, Linux x86_64) via `Marker.evaluate(env)`; display target environment in UI
    - R3.2: drop edges guarded by unrequested extras (P0 requests no extras; `extra == ""` evaluates False for non-empty extras)
    - R3.3: assign `NodeStatus` per node — UNKNOWN for unrecoverable/unpinned metadata; HEALTHY for pinned with recovered metadata and no conflicts/findings; CONFLICT and VULNERABLE set later
    - Recurse into pinned transitives; unpinned/Unknown transitives become leaf Unknown nodes
    - _Requirements: R3.1, R3.2, R3.3, R2.11_

  - [x]* 6.2 Write property test P6: an Unknown node never receives a healthy status
    - **Property 6: An Unknown node never receives a healthy status** — for any node whose metadata is Unknown (unpinned, not found, unreachable, no wheel), status is UNKNOWN, never HEALTHY
    - **Validates: Requirements 1.6, 2.11, 3.3**
    - Generator: random graphs injecting each Unknown reason

  - [x]* 6.3 Write property test P11: edge inclusion reflects the target environment
    - **Property 11: Edge inclusion reflects the target environment** — an edge is included iff its marker evaluates true against the fixed target environment and its extra (if any) was requested; unrequested extras are dropped
    - **Validates: Requirements 3.1, 3.2**
    - Generator: random edges with markers and extra guards

  - [x] 6.4 Implement conflict detector using SpecifierSet.contains
    - Implement `detect_conflicts(graph: DeclaredGraph) -> list[Conflict]`
    - R4.1: for each edge `A -> B` with specifier `S`, if B is pinned to version `V` and `V` does not satisfy `S` (`not S.contains(V)`), create a `Conflict(requirer=A, required=B, specifier=S, pinned_version=V, evidence=edge.evidence)`
    - R4.2: conflict record emitted by graph.py; torn artery rendering is a frontend concern (task 12.2)
    - _Requirements: R4.1, R4.2_

  - [x]* 6.5 Write property test P5: conflict detection agrees with reference specifier semantics
    - **Property 5: Conflict detection agrees with the reference specifier semantics** — conflict flagged iff `packaging.specifiers.SpecifierSet.contains(S, V)` is False; record carries requirer, required, specifier, pinned version, evidence
    - **Validates: Requirements 4.1**
    - Generator: random `(SpecifierSet, Version)` pairs

- [x] 7. Checkpoint — Gate 1: R3/R4 declared graph and conflict detection complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Implement R5 vulnerability discovery — osv.py
  - [x] 8.1 Implement OSV batch query, per-id details, alias dedup, severity derivation, and "no OSV record ≠ safe" label
    - Implement `query_vulnerabilities(packages, cache) -> OSVResult`
    - R5.1: build `querybatch` request with ≤1000 queries per batch; follow pagination; fetch per-id detail via `GET /v1/vulns/{id}`
    - R5.2: alias deduplication via union-find over all IDs (record id + aliases); `raw_count` = total records, `dedup_count` = connected components; every raw id maps to exactly one finding
    - R5.3: severity from `database_specific.severity` if present, else CVSS score mapped to LOW/MODERATE/HIGH/CRITICAL bands
    - R5.5: no severity and no CVSS → label `"severity unknown"`, never `"critical"`
    - R5.6: severity read only from `database_specific.severity` or CVSS; `severity_source` records which; no inference from other fields
    - R5.4: empty OSV result labeled "No known OSV records found — no OSV record does not mean safe", never "safe"
    - R2.8: OSV unreachable/timeout → vulnerability status Unknown with reason; caught in adapter, no exception propagates
    - _Requirements: R5.1, R5.2, R5.3, R5.4, R5.5, R5.6, R2.8, R2.10_

  - [x]* 8.2 Write property test P8: OSV deduplication is sound and complete over aliases
    - **Property 8: OSV dedup count ≤ raw count, and every raw id maps to exactly one deduplicated finding** — records sharing any alias id collapse into one finding; no id is dropped or appears in two findings
    - **Validates: Requirements 5.2**
    - Generator: random OSV record sets with overlapping alias ids

  - [x]* 8.3 Write property test P12: severity is derived only from documented fields with documented precedence
    - **Property 12: Severity derived only from documented fields** — `database_specific.severity` if present, else CVSS, else `"severity unknown"` (never `"critical"`); severity_source is one of exactly `database_specific.severity`, `cvss`, or `none`
    - **Validates: Requirements 5.3, 5.5, 5.6**
    - Generator: random records with/without `database_specific.severity` and CVSS

- [x] 9. Checkpoint — R5 vulnerability discovery complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Implement R6 force remove — graph.py
  - [x] 10.1 Implement force remove: highlight dependents, retain shared deps, mark incomplete on Unknown
    - Implement `force_remove(graph: DeclaredGraph, package: str) -> ForceRemoveResult`
    - R6.1: `impacted` = exactly the set of nodes with a direct edge to P (the dependents); highlight them
    - R6.2: remove only node P; retain every dependency still reachable from a remaining root (never orphan shared transitive deps)
    - R6.3: if any impacted dependent or node in P's subtree is Unknown → `incomplete = True` with list of unknown nodes
    - _Requirements: R6.1, R6.2, R6.3_

  - [x]* 10.2 Write property test P3: force remove of P affects only packages with an edge to P
    - **Property 3: Force Remove of P affects only packages with an edge to P** — impacted set is exactly the direct dependents of P; no other node's membership changes
    - **Validates: Requirements 6.1**
    - Generator: random `networkx` DiGraphs; pick random node P

  - [x]* 10.3 Write property test P4: removing one root never removes a dependency still required by another root
    - **Property 4: Removing one root never removes a dep still required by another root** — shared transitive dependencies are retained
    - **Validates: Requirements 6.2**
    - Generator: random graphs with shared transitive deps; remove a root

  - [x]* 10.4 Write property test P13: force-remove impact is marked incomplete when Unknown nodes are involved
    - **Property 13: Force-remove impact marked incomplete when Unknown nodes involved** — incomplete iff at least one impacted dependent or node in P's subtree is Unknown
    - **Validates: Requirements 6.3**
    - Generator: random graphs with Unknown nodes in impact set

- [x] 11. Checkpoint — R6 force remove complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 12. Implement P0 API and frontend — main.py, templates, static
  - [x] 12.1 Implement main.py P0 API routes and orchestration
    - `POST /api/patients`: accept multipart file or JSON text; call `validate_manifest`; create in-memory patient store; return patient_id, requirements, errors, rejected, summary
    - `GET /api/patients/{id}`: build declared graph (metadata + OSV), detect conflicts, serialize nodes/edges/conflicts/unknowns/vulnerabilities as JSON per the API design
    - `POST /api/patients/{id}/force-remove`: call `force_remove`; return impacted, retained_shared, incomplete, unknown_involved
    - Sample loader: serve `samples/legacy_flask_requests.txt` as a demo patient
    - In-memory patient store maps `patient_id -> DeclaredGraph` for session life only (no persistence)
    - _Requirements: R1.1–R1.6 (via validate), R2.1–R2.11 (via metadata), R3.1–R3.3, R4.1–R4.2, R5.1–R5.6, R6.1–R6.3_

  - [x] 12.2 Implement Cytoscape.js graph rendering with data-driven visual classes and evidence drawer
    - Server-rendered HTML (Jinja2) with Cytoscape.js graph; no SPA framework
    - R9.1: map node status to CSS classes per the Visual Language table — `node-healthy` (calm pale organ), `node-conflict` (red artery), `node-vuln` (green infection glow, pulse speed from severity; unknown severity = grey, never "critical"), `node-unknown` (fog/mist, label "Unknown: no evidence")
    - R9.1: map edge types — `edge-conflict` (torn red artery), `edge-unknown` (dotted amber); overall state as heartbeat monitor
    - Evidence drawer: click/keyboard-activate node or edge → side drawer showing Evidence (source, url, fetched_at), Conflict details, Advisory/Finding records with severity and source; Unknown node shows `unknown_reason` and "Unknown: no evidence"; empty OSV shows "No known OSV records found — no OSV record does not mean safe" (R5.4)
    - Every CSS class derived from data fields; no visual state hard-coded
    - _Requirements: R9.1, R4.2, R5.4_

  - [x] 12.3 Implement keyboard-only navigation, prefers-reduced-motion, and contrast
    - R9.3: graph container is focusable; Tab moves between nodes in document order; Enter/Space activates drawer; Escape closes; upload form, force-remove control, and drawer reachable without pointer; skip-to-graph link and visible focus rings
    - R9.2: `prefers-reduced-motion` media query disables pulse/heartbeat animations, replacing with static states that preserve information (severity via static glow color + text label; overall state via static icon); all text contrast ≥ 4.5:1 against charcoal background; status never conveyed by color alone (paired with text label/icon)
    - _Requirements: R9.2, R9.3_

  - [x]* 12.4 Write end-to-end integration test with sample patient
    - Test `samples/legacy_flask_requests.txt` end-to-end: upload → validate → build graph → assert known conflict detected (`requests==2.19.0` requires `urllib3<1.24` vs pinned `urllib3==1.24.1`)
    - Assert graph + evidence render with correct status classes
    - _Requirements: R1.1–R1.6, R2.1–R2.4, R3.1–R3.3, R4.1–R4.2, R9.1_

- [x] 13. Checkpoint — P0 complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. [P1 Optional] Implement R7 simulation engine — surgery/
  - [x] 14.1 Implement surgery/operations.py: build edited manifest and exact line diff
    - Implement `build_edited_manifest(original, op) -> EditedManifest` for `remove_pin` (delete line), `set_pin` (replace specifier), `force_remove` (no manifest change)
    - Implement `compute_diff(original, edited) -> list[DiffLine]` with exact line-level diff (added/removed/unchanged, with line numbers)
    - R7.5: comparison view composes up to three Operation results side by side
    - _Requirements: R7.1, R7.5_

  - [x] 14.2 Implement surgery/worker.py: isolated pip dry-run resolver
    - Implement `run_resolver(edited_manifest, timeout=60) -> ResolutionResult`
    - R7.2: run `pip install --dry-run --ignore-installed --only-binary=:all: --python-version 3.12 --platform manylinux2014_x86_64 --target <tmpdir> --report -` as subprocess with `shell=False`, cleared environment, fixed PyPI index, hard timeout
    - R7.3: on failure, extract resolver conflict message into `error`
    - R7.4: on success, return resolved versions, OSV before/after, and label "Constraints satisfied - runtime not tested"
    - Security: argument list built from parsed/allowlisted objects, never raw text; `--only-binary=:all:` prevents sdist execution; temp dir cleaned up; no secrets in logs
    - _Requirements: R7.2, R7.3, R7.4_

  - [x]* 14.3 Write property test P7: operation diff application is exact
    - **Property 7: Operation diff application is exact** — applying the computed line diff to the original manifest yields the edited manifest exactly
    - **Validates: Requirements 7.1**
    - Generator: random operations and original manifests

  - [x] 14.4 Implement P1 API endpoint: POST /api/patients/{id}/operations
    - Accept `Operation` request; call `build_edited_manifest` + `compute_diff` + `run_resolver`; return diff, resolution, osv_before, osv_after per the API design
    - _Requirements: R7.1–R7.5_

- [x] 15. [P1 Optional] Implement R8 surgical report — report.py
  - [x] 15.1 Implement report.py Markdown and JSON export
    - Implement `export_report(patient, operations) -> tuple[str, str]` returning (markdown, json)
    - R8.1: report contains every finding with its evidence and all unknowns; Markdown and JSON produced from the same `SurgeryReport` model so they cannot diverge
    - _Requirements: R8.1_

  - [x] 15.2 Implement P1 API endpoints: GET /api/patients/{id}/report.md and /report.json
    - Return Markdown and JSON report respectively, per the API design
    - _Requirements: R8.1_

- [x] 16. UTC timestamps everywhere (R2.12)
  - [x] 16.1 Replace naive datetime.now() with timezone-aware UTC
    - In app/cache.py, app/metadata.py, app/osv.py, app/graph.py and any other app module: use `datetime.now(timezone.utc)`; grep for `datetime.now(`, `utcnow`, `fromtimestamp`
    - Cache read: a stored `fetched_at` without a timezone is a cache miss (re-fetch), never reinterpreted
    - Tests: new cache rows are aware UTC; a naive legacy row is a miss; every `fetched_at` in a report (Markdown and JSON) is timezone-aware UTC and not later than `generated_at`
    - _Requirements: R2.12, R8.1_

- [x] 17. Assumed-latest versions (R10, fog reduction)
  - [x] 17.1 Measure the baseline before any R10 change
    - Add `scripts/measure_fog.py`: analyse a manifest in-process with a fresh temp cache (cold) and again (warm), print seconds and status counts (unknown count) as JSON
    - Add `samples/unpinned_30.txt` (30 unpinned or ranged popular packages)
    - Record the cold and warm times and unknown counts for the demo sample and unpinned_30.txt in `docs/fog-baseline.md`
    - _Requirements: R10.6_

  - [x] 17.2 Implement assumed version selection (pure) and document the Simple API shape
    - Add the PyPI Simple API JSON (PEP 691) shape to `.kiro/steering/apis.md`, verified against PEP 691 and the response `fetch_versions` already reads
    - Implement `app/assumed.py`: `choose_assumed_version(index, specifiers)` and the caps `MAX_ASSUMED_DEPTH = 3`, `MAX_ASSUMED_PACKAGES = 60`
    - _Requirements: R10.1_

  - [x]* 17.3 Write property test P16: an assumed version satisfies its specifiers and is the newest eligible
    - **Property 16** - **Validates: Requirements 10.1**
    - Generator: random version indexes (target_wheel, yanked, pre-releases) and specifier sets

  - [x] 17.4 Expand the graph with assumed versions; status, OSV and conflicts
    - `NodeStatus.UNPINNED_OK`; node fields `version_source`, `assumed_spec`, `version_evidence`; conflict field `assumed`
    - Breadth-first expansion with the depth and count caps in `build_declared_graph_async`; Unknown with a reason beyond the caps
    - Second OSV batch for assumed versions in `app.main.analyse`; status rules from design.md (never HEALTHY); payload fields in `graph_json`
    - _Requirements: R1.6, R2.6, R10.1, R10.3, R10.4, R10.5_

  - [x]* 17.5 Write property tests P15 (assumed never healthy) and P17 (depth and count caps)
    - **Property 15** - **Validates: Requirements 10.4**; **Property 17** - **Validates: Requirements 10.5**
    - Generator: random graphs / dependency trees through fake metadata and versions lookups

  - [x] 17.6 UI and report for assumed organs
    - Visual Language: node kind `unpinned-ok` (between healthy and unknown), marker `assumed` (dashed border); JS mirror parity; heart monitor treats unpinned-ok like Unknown
    - Drawer label "Assumed: newest version allowed by <specifier>, not pinned"; organ list status text; legend entries; contrast >= 4.5:1 and reduced motion kept
    - Report: "Assumed" column in organs, conflicts and OSV tables
    - _Requirements: R9.1, R9.2, R10.2, R10.4, R8.1_

  - [x] 17.7 Measure after, tune if needed, and record before/after
    - Run `scripts/measure_fog.py` on both inputs; if a cold run exceeds 10 s, tune concurrency or caps and re-measure
    - Add the after numbers next to the baseline in `docs/fog-baseline.md`
    - _Requirements: R10.6_

- [x] 18. Round-2 review fixes (all 47 items in docs/reviews/round2/priority-list.md)
  - [x] 18.1 Public deployment hardening in main.py and metadata.py
    - P0-01 client address from the proxy-appended X-Forwarded-For hop; global resolver cap (R11.1, R11.2)
    - P0-05 analysis semaphore and per-address upload limit (R11.3); P2-12 security headers (R11.5)
    - P3-01, P3-02 wheel host allowlist, streamed byte cap, METADATA size cap (R11.4)
    - _Requirements: R11.1, R11.2, R11.3, R11.4, R11.5_
  - [x] 18.2 Surgery correctness: exact diff, duplicates, inconclusive outcome
    - P0-02 diff from the original-line mapping, P7 counterexample as a regression test
    - P0-04 set_pin on a package listed twice; P0-03 inconclusive result, no false hint, never memoized; P2-05 worker comment
    - _Requirements: R7.1, R7.3, R7.6_
  - [x] 18.3 Report: no autolinked non-https URLs
    - P3-03 break bare URLs in report text
    - _Requirements: R8.1, R11.6_
  - [x] 18.4 Graph hierarchy, severity as text, layout
    - P1-01 red glow on infected conflicts; P1-02 worst severity in labels and organ list; P1-07 legend collapsed after load, graph fit
    - P2-01 hide zero chips; P2-02 favicon; P2-03 legend copy; P2-04 graph accessible name; P3-05 infection colour test
    - _Requirements: R9.1, R9.2, R9.4_
  - [x] 18.5 Journey and copy
    - P1-03 honest Compare copy; P1-04 verdict states findings left; P1-05 call to action after summon
    - P1-06 conflict drawer points to Set pin and the theatre, evidence first; P1-08 notes and report link; P2-13 modal drawer on phones
    - _Requirements: R7.4, R7.5, R9.3_
  - [x] 18.6 Plan C and the after-state overlay
    - P3-07 a modernising Plan C, verified live with the pip dry-run; Compare A, B and C with a one-line difference
    - P3-06 after-state overlay on the graph after Operate, labelled as a simulation
    - _Requirements: R7.5, R7.7_
  - [x] 18.7 Missing tests
    - P3-09 property tests P9, P10, P14; P2-08 R7.5 citations in theatre tests and a timed R10.6 check
    - _Requirements: R1.1, R1.4, R1.5, R2.7, R2.8, R2.9, R2.10, R7.5, R10.6_
  - [x] 18.8 Upgrade the app's own vulnerable dependencies
    - P1-12 fastapi/starlette and jinja2 to releases with no known OSV findings; full suite; P1-11 regenerate docs/self-autopsy.md
    - _Requirements: R5.1_
  - [x] 18.9 Kiro evidence: steering, hooks, extras
    - P1-10 structure.md, tech.md, task ticks, requirements intro; P1-09 hook descriptions say agent saves
    - P3-08 /live-smoke manual steering, PostTaskExecution hook, fileMatch inclusion for apis.md, faster hook fallback
    - _Requirements: R9.1_
  - [x] 18.10 Documentation and submission text
    - P0-07 hero image; P0-08 KIRO_LOG and README true and complete; P0-09 trailer explained; P0-10 render.yaml line 1; P1-14 limitations; P2-06, P2-07, P2-10; P3-04 sandbox note
    - P0-11 docs/DEVPOST.md write-up draft; P0-06 video script docs/VIDEO_SCRIPT.md
    - _Requirements: R8.1_
  - [x] 18.11 Enforce model invariants found by task 1.3
    - A PackageNode with an unknown_reason can never be HEALTHY (construction and assignment); recorded timestamps must be timezone-aware UTC; update tests that build naive datetimes
    - _Requirements: R2.11, R2.12, R3.3_

- [x] 19. Round-3 review fixes (docs/reviews/round3/summary.md)
  - [x] 19.1 Header logo and front-end polish
    - Coffin icon before the "PostMortem 2.0" title; folded legend states the colours; after-surgery banner stacks on phones
    - Compare shows each plan as it finishes; readable UTC timestamps; target named once; "Report (JSON)" label; header counts match the summary
    - _Requirements: R9.1, R9.2, R9.3_
  - [x] 19.2 Server robustness and limits
    - Malformed or deeply nested bodies answer 4xx; security headers on every 500; per-address limits on /suggest and /versions; wheel download semaphore; pip resource limits where supported; one retry on transient PyPI and OSV failures
    - _Requirements: R2.14, R11.7, R11.8_
  - [x] 19.3 Honest conflicts and wheels
    - assumed flag from either side of a conflict, named in drawer and report; pinned versions with no target wheel flagged in Diagnose
    - _Requirements: R2.13, R4.3_
  - [x] 19.4 After-surgery overlay shows the after state
    - Changed organs show closed conflicts and the known OSV findings for the version pip picked; pre-surgery status not shown as current
    - _Requirements: R7.7, R7.8_
  - [x] 19.5 Kiro evidence and docs
    - Hook passes the saved path; KIRO_LOG hashes for the new commits and no "uncommitted" rows; true counts; trailer, task-runner and R10-date wording; freeze note; MCP browsing and favicon story; screenshots retaken
    - _Requirements: R8.1_
- [x] 20. Round-4 review fixes (docs/reviews/round4/summary.md)
  - [x] 20.1 Small UI fixes in the theatre and header
    - Header conflict count labelled "as uploaded" during the after-surgery overlay; Compare summary rendered once; result card scrolled into view after Operate (respecting reduced motion); hint explaining "2 Conflict" vs "1 torn artery"
    - _Requirements: R7.4, R7.5, R7.8, R9.2, R9.4_
  - [x] 20.2 Submission text made exact
    - Video link in README and DEVPOST; one identical Claude statement with the true commit count; KIRO_LOG stale lines and commit count; P1-P17 in tasks.md notes; three DEVPOST lines made exact; the 4 Dec live smoke check in KIRO_LOG and README
    - _Requirements: R8.1_
## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP; core implementation tasks are never optional
- Each task references specific requirements (R-IDs) and properties (P-IDs) for traceability
- Checkpoints ensure incremental validation between phases; the Gate 1 checkpoint (task 7) validates R3/R4 before proceeding to R5
- Property tests validate universal correctness properties (P1–P17) with Hypothesis; unit/integration tests validate specific examples and edge cases
- P1 tasks (14–15) are deferred and build on the P0 foundation; property P7 is P1-deferred because it depends on R7
- All external-service failures are caught in the adapter layer and converted to Unknown results (R2.10) — the system never crashes from an external failure
- The closed `NodeStatus` enum makes "Unknown as healthy" unrepresentable (R2.11, P6) — this is a structural guarantee, not a runtime check
- Integration tests use recorded golden fixtures (PyPI JSON, wheel METADATA, OSV responses) for reproducibility; property tests use mocked adapters for determinism

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3", "2.1"] },
    { "id": 3, "tasks": ["2.2", "2.3", "2.4", "2.5", "2.6"] },
    { "id": 4, "tasks": ["3"] },
    { "id": 5, "tasks": ["4.1"] },
    { "id": 6, "tasks": ["4.2"] },
    { "id": 7, "tasks": ["4.3"] },
    { "id": 8, "tasks": ["4.4", "4.5"] },
    { "id": 9, "tasks": ["5"] },
    { "id": 10, "tasks": ["6.1"] },
    { "id": 11, "tasks": ["6.2", "6.3"] },
    { "id": 12, "tasks": ["6.4"] },
    { "id": 13, "tasks": ["6.5"] },
    { "id": 14, "tasks": ["7"] },
    { "id": 15, "tasks": ["8.1"] },
    { "id": 16, "tasks": ["8.2", "8.3"] },
    { "id": 17, "tasks": ["9"] },
    { "id": 18, "tasks": ["10.1"] },
    { "id": 19, "tasks": ["10.2", "10.3", "10.4"] },
    { "id": 20, "tasks": ["11"] },
    { "id": 21, "tasks": ["12.1"] },
    { "id": 22, "tasks": ["12.2"] },
    { "id": 23, "tasks": ["12.3"] },
    { "id": 24, "tasks": ["12.4"] },
    { "id": 25, "tasks": ["13"] },
    { "id": 26, "tasks": ["14.1"] },
    { "id": 27, "tasks": ["14.2", "14.3"] },
    { "id": 28, "tasks": ["14.4", "15.1"] },
    { "id": 29, "tasks": ["15.2"] },
    { "id": 30, "tasks": ["16.1"] },
    { "id": 31, "tasks": ["17.1"] },
    { "id": 32, "tasks": ["17.2"] },
    { "id": 33, "tasks": ["17.3", "17.4"] },
    { "id": 34, "tasks": ["17.5", "17.6"] },
    { "id": 35, "tasks": ["17.7"] },
    { "id": 36, "tasks": ["18.1", "18.3", "18.7", "18.9"] },
    { "id": 37, "tasks": ["18.2", "18.4"] },
    { "id": 38, "tasks": ["18.5"] },
    { "id": 39, "tasks": ["18.6"] },
    { "id": 40, "tasks": ["18.8"] },
    { "id": 41, "tasks": ["18.10"] },
    { "id": 42, "tasks": ["18.11"] },
    { "id": 43, "tasks": ["19.1", "19.2"] },
    { "id": 44, "tasks": ["19.3"] },
    { "id": 45, "tasks": ["19.4"] },
    { "id": 46, "tasks": ["19.5"] },
    { "id": 47, "tasks": ["20.1"] },
    { "id": 48, "tasks": ["20.2"] }
  ]
}
```
