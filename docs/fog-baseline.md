# Fog baseline (before R10)

Measured with `scripts/measure_fog.py` before any R10 (assumed-latest versions) code existed, so that task 17.7 can compare. R10.6: a cold analysis of the demo sample or a 30-line unpinned manifest SHOULD finish in under 10 s.

- **Date:** 2026-12-01, about 14:45 UTC
- **Machine:** Windows, local run (not Render), live PyPI and OSV over the network
- **Command:** `python -m uv run python scripts/measure_fog.py <manifest> --runs-warm 3`, run twice per input
- **Cold:** a brand-new SQLite cache in a temp directory, nothing cached. **Warm:** median of 3 more analyses on the same cache.
- Times cover `app.main.analyse` only (metadata, graph, conflicts, OSV), not HTTP upload or rendering. Counts come from `app.main.graph_json`, as `GET /api/patients/{id}` reports them. The OSV total is the sum of node `finding_count` (deduplicated findings).

## Before R10

### `samples/legacy_flask_requests.txt` (demo, 11 lines, all pinned)

| Run | Cold s | Warm s | Nodes | Unknown | Conflicts | OSV findings |
|---|---|---|---|---|---|---|
| 1 | 3.967 | 0.021 | 11 | 2 | 1 | 45 |
| 2 | 2.905 | 0.018 | 11 | 2 | 1 | 45 |

Status counts (both runs, cold and warm identical): unknown 2, healthy 2, conflict 2, vulnerable 5.
Unknown reasons: `markupsafe` and `itsdangerous`, "No wheel found on PyPI" (sdist-only releases).

### `samples/unpinned_30.txt` (30 lines, none pinned)

| Run | Cold s | Warm s | Nodes | Unknown | Conflicts | OSV findings |
|---|---|---|---|---|---|---|
| 1 | 0.002 | 0.000 | 30 | 30 | 0 | 0 |
| 2 | 0.003 | 0.001 | 30 | 30 | 0 | 0 |

Status counts (both runs, cold and warm identical): unknown 30, healthy 0, conflict 0, vulnerable 0.
Unknown reason for all 30 nodes: "Unpinned requirement: version not determined".

### What the baseline shows

Before R10, metadata and OSV are fetched only for roots pinned with `==` (R2.6). Every unpinned line is an Unknown node with no edges, and no transitive dependency of it is discovered, so `unpinned_30.txt` is 30 of 30 Unknown with no conflicts and no OSV findings. Its near-zero time means no network request was made, not that the analysis is fast. A transitive dependency that the manifest does not pin is also Unknown, with no version and no OSV query. The demo sample has none: every dependency its pinned roots declare is itself pinned in the file. Its 2 Unknowns are pinned sdist-only releases, which R10 does not address. The 10 s budget of R10.6 therefore matters mainly for `unpinned_30.txt`, where R10 will add PyPI and OSV requests that do not exist today.

## After R10

Measured by task 17.7 with the same command and inputs, after the two fixes of that task: an Assumed package reached by other packages is re-chosen against all its specifiers (no false conflicts on bare lines), and OSV for Assumed versions starts level by level while the graph is still expanding.

- **Date:** 2026-12-01, evening UTC. Same machine, same kind of connection, live PyPI and OSV.
- **Command:** `python -m uv run python scripts/measure_fog.py <manifest> --runs-warm 3`, run twice per input. The script now also prints `assumed_conflict_count` (conflicts on an Assumed version).
- "Cold" means a new local SQLite cache. PyPI's and OSV's own CDNs may already hold the pages from earlier runs, so a first request from a new machine can be slower than these numbers.

### `samples/legacy_flask_requests.txt` (demo, 11 lines, all pinned)

| Run | Cold s | Warm s | Nodes | Unknown | Conflicts (assumed) | OSV findings |
|---|---|---|---|---|---|---|
| 1 | 4.168 | 0.043 | 11 | 2 | 1 (0) | 45 |
| 2 | 3.201 | 0.034 | 11 | 2 | 1 (0) | 45 |

Status counts (both runs, cold and warm identical): unknown 2, healthy 2, unpinned-ok 0, conflict 2, vulnerable 5.
Unknown: 2 before R10, 2 after. Reasons unchanged: `markupsafe` and `itsdangerous`, "No wheel found on PyPI" (pinned sdist-only releases; R10 does not change pins).

### `samples/unpinned_30.txt` (30 lines, none pinned)

| Run | Cold s | Warm s | Nodes | Unknown | Conflicts (assumed) | OSV findings |
|---|---|---|---|---|---|---|
| 1 | 9.532 | 0.874 | 73 | 13 | 0 (0) | 56 |
| 2 | 10.573 | 1.035 | 73 | 13 | 0 (0) | 56 |

Status counts (both runs, cold and warm identical): unknown 13, healthy 0, unpinned-ok 59, conflict 0, vulnerable 1.
Unknown: 30 of 30 before R10, 13 of 73 after. All 13 remaining reasons are "Not expanded: assumed-latest limit of 60 packages reached" (`markdown-it-py`, `pygments`, `contourpy`, `cycler`, `fonttools`, `kiwisolver`, `packaging`, `pyparsing`, `joblib`, `threadpoolctl`, `six`, `amqp`, `prompt-toolkit`). No node is Unknown for lack of a version or of metadata.
The 56 OSV findings (88 raw records) are all on `pillow` at its Assumed version 12.2.0, as OSV reports them; a known OSV finding is not proof of exploitability.

For comparison, the task 17.4 build (before the two fixes of task 17.7), one run: cold 20.199 s, warm 0.664 s, 72 nodes, 12 Unknown, 2 conflict records, both on an Assumed version (`celery` and `botocore` against `python-dateutil` 4.0.0, which the bare line had assumed). Re-choice now picks `python-dateutil` 2.9.0.post0, which satisfies every declared specifier, so no torn artery is drawn. Its new dependency `six` is the 13th Unknown (count cap).

### What dominates cold time

The numbers depend on the network and vary widely between runs on the same connection. Profiles of single cold runs (request timing from the shared httpx client):

- `unpinned_30.txt`, about 11 s: 60 Simple API release lists, 8.4 MB on the wire (46 MB decoded; the Simple API has no version filter, so each Assumed package costs its whole file list, for example `sqlalchemy` 0.74 MB and `boto3` 0.56 MB gzipped). On this connection the large lists take 3-4.5 s each and even small PyPI requests 1-3.7 s, so each of the 4 levels costs about 2-4 s and the graph is complete after about 9-10 s. OSV runs 3 querybatch requests (1.4-2.4 s each) and 88 detail fetches; the first batch now starts at 3.9-5.5 s, while level 1 is still expanding, and OSV adds about 1-2 s after the graph is complete. In a slow moment of the same connection, single release lists took up to 11.8 s and the whole run 25.7 s.
- `legacy_flask_requests.txt`, 3-4 s: PyPI metadata is done after 0.3-0.8 s. OSV dominates: 1 querybatch request (0.9-4.5 s) and then 87 detail fetches (1.8-2.9 s).

Tuning tried and not kept (no measurable gain on this connection):
- `DETAIL_CONCURRENCY` (app/osv.py), the 87 detail fetches of the demo, median of 3 runs: 24 at a time 2.33 s, 32 at a time 2.26 s, 48 at a time 2.22 s. It stays 24.
- `VERSIONS_CONCURRENCY` (app/graph.py), the 30 root release lists, median of 3 runs: 20 at a time 1.18 s, 32 at a time 1.41 s. It stays 20.
- The caps (3 levels, 60 Assumed packages) are unchanged.

### R10.6 verdict

- Demo sample: cold 3.2-4.2 s, under 10 s.
- `unpinned_30.txt`: cold 9.5 and 10.6 s in the two recorded runs, 10.7-11.9 s in profiled runs, and up to 25 s when the connection is slow. On this connection the 10 s target (a SHOULD) is met only some of the time. The remaining time is mostly release-list downloads and per-request latency at PyPI, which the app cannot shorten without downloading less.
- Warm runs take 0.03-0.04 s (demo) and 0.9-1.0 s (`unpinned_30.txt`). The hosted demo shows warm numbers once it has been warmed up: open the demo patient once before judging (Render free instances also sleep when idle).
