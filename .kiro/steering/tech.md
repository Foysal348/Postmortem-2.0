# PostMortem 2.0 - Tech

## Runtime
- Python 3.12, FastAPI, Jinja2, `uv` for dependencies.
- Tests run with: `python -m uv run pytest`
- Analysis target environment (R3.1): CPython 3.12 Linux x86_64 (what we analyze, not what we run on)
- Target platform decision: CPython 3.12, Linux x86_64 **manylinux2014 / glibc 2.17**. The resolver runs with `--platform manylinux2014_x86_64 --implementation cp --python-version 3.12`, and "wheel for the target" (versions.py, assumed.py) means a tag pip accepts there. On glibc 2.28+ pip may pick newer releases (with different findings); say so wherever a target is named.

## Stack
- `packaging` (requirements, specifiers, markers, versions), `networkx` (graph), `httpx` (HTTP).
- Version source: PyPI Simple API in JSON (PEP 691, `Accept: application/vnd.pypi.simple.v1+json`) for release lists, yanked flags and target wheels. Metadata for one version: the versioned PyPI JSON endpoint, then wheel METADATA. Shapes in `apis.md`.
- SQLite cache.
- Timestamps: always timezone-aware UTC (`datetime.now(timezone.utc)`), and label shown times as UTC. A cached entry without a timezone is a cache miss (R2.12). No naive datetimes.
- Frontend: HTML/CSS + minimal JS, Cytoscape.js for the graph (organs/arteries styled via data classes).
- Tests: pytest + Hypothesis.
- Hosting: Render free web service (sleeps when idle; warm it before judging). Resolver worker only if isolation is possible; otherwise ship curated, clearly labelled recorded cases.

## Key models
- `Evidence(source: Literal["pypi-json","wheel-metadata","osv","pip-report","unknown"], url, fetched_at)`
- `DependencyEdge(from_pkg, to_pkg, specifier, marker, evidence)`
- `Conflict(requirer, required, specifier, pinned_version, evidence)`
- `Operation(kind: remove_pin | force_remove | set_pin, package, new_spec)`
- `ResolutionResult(ok, resolved: dict[str,str] | None, error: str | None, environment, raw_report_path)`

## API
- `POST /api/patients` (upload) -> patient id
- `GET /api/patients/{id}` -> graph JSON (nodes with status classes, edges, conflicts, unknowns)
- `POST /api/patients/{id}/force-remove` -> affected nodes
- `POST /api/patients/{id}/operations` -> diff + resolution result (P1)
- `GET /api/patients/{id}/report.md`

## Security
- Never run `pip` with user-controlled options; build the argument list in code.
- `--only-binary=:all:` so no `setup.py` runs; `--dry-run`, `--ignore-installed`, fixed `--python-version`/`--platform`, `--target` temp dir, timeout 60 s.
- Do not store uploaded files beyond the session; no secrets in logs.

## Public deployment limits (R11)
Constants live in `app/main.py`, `app/metadata.py` and `app/surgery/worker.py`; change them there, not here.
- Client address (R11.1): the right-most `X-Forwarded-For` entry (the one Render's proxy appended), never a value the client sets.
- `OPERATIONS_PER_MINUTE = 6` per client address on `/operations` (each may start a pip dry-run).
- `RESOLVER_RUNS_PER_MINUTE = 20` for the whole app, all addresses together (R11.2).
- `UPLOADS_PER_MINUTE = 10` per client address on `POST /api/patients` and `/api/patients/sample`; `ANALYSIS_CONCURRENCY = 2` cold analyses at once, waiting up to 15 s for a slot (R11.3).
- `VERSIONS_PER_MINUTE = 30` per client address on `GET /api/patients/{id}/versions/{pkg}`, `SUGGEST_PER_MINUTE = 10` on `POST /api/patients/{id}/suggest` (R11.7).
- Every limit answers 429 with `Retry-After`.
- Downloads (R11.4): `ALLOWED_DOWNLOAD_HOST = "files.pythonhosted.org"` (https, port 443 only); `MAX_WHEEL_BYTES` = 64 MiB per wheel, `MAX_METADATA_FILE_BYTES` = 2 MiB for a PEP 658 `.metadata` file, and the same 2 MiB cap on the `.dist-info/METADATA` zip entry before it is read. Each refusal becomes an Unknown reason.
- `WHEEL_DOWNLOAD_CONCURRENCY = 3` full wheel downloads at once for the whole app (R11.7); PEP 658 `.metadata` files (2 MiB cap each) are not gated.
- One retry (R2.14): PyPI JSON, Simple API, wheel and `.metadata` downloads, OSV batch and detail retry once after a timeout, connection error or HTTP 5xx, after `RETRY_PAUSE_SECONDS = 0.5` (`app/metadata.py`, `retry_once`); never after a 4xx or a cap refusal; failures are not cached.
- pip child (R11.7, Linux only): `CHILD_MEMORY_LIMIT_BYTES` = 1 GiB (`RLIMIT_AS`) and `CHILD_CPU_LIMIT_SECONDS = 60` (`RLIMIT_CPU`), set with `resource.prlimit` right after start (not `preexec_fn`: unsafe with threads). Windows and macOS: no limit, only the 60 s timeout.
- Bodies (R11.8): malformed, too deeply nested (`RecursionError`) or broken multipart bodies answer 400 (upload) / 422 (`/operations`).
- Security headers (R11.5, R11.8) on every response, including an unhandled-error JSON 500 (no traceback): `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, no `'unsafe-inline'`, Google Fonts allowed, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- Reports (R11.6): never turn a non-https URL into a link.
