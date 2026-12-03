# Judge C (technical) - PostMortem 2.0, round 3

Scope: the current working tree, read on 3 Dec 2026. I did not read earlier reviews. The only screenshot I looked at was `docs/reviews/round3/screens/05-after-plan-c.png`. I sent no requests to the local server. Every runtime check below ran in-process with `TestClient(create_app())`.

## Test suite

`python -m uv run pytest -q -p no:cacheprovider`: **1266 passed in 226.66 s**, with no failures, errors or skips reported. This matches the organiser's last run. Because nothing failed, there is no failure to analyse. One gap: no test sends a deeply nested JSON body (see B3).

## Scores

The rubric is reconstructed from the Kiroween 2026 Devpost categories. The weights are my guess.

| Criterion | Score | One line |
|---|---|---|
| 1. Potential value (20%) | 3.8 | Rehearsing a change with a bounded pip dry-run, plus an exact diff, is something pip-audit and Dependabot do not offer. It reads only `requirements.txt`, and the curated plans exist only for the demo. |
| 2. Implementation of Kiro (30%) | 4.5 | A full spec (requirements 257 lines, design 931, tasks 402), seven steering files including a real `apis.md`, three hook files, Playwright MCP, and Hypothesis coverage of P1-P17. Tests cite requirement ids. |
| 3. Quality and creativity of the idea (20%) | 4.2 | The autopsy metaphor maps onto the data, and the honesty vocabulary is enforced in code. Not one per-module review found a crash on normal input. |
| 4. Costume Contest (30%) | 4.1 | The costume encodes status, severity and uncertainty, and the overlay is labelled. During the after-surgery overlay, though, stale pre-surgery status text sits next to the new version (B2), which goes against principle 4. |
| **Overall (weighted)** | **4.2** | 0.2·3.8 + 0.3·4.5 + 0.2·4.2 + 0.3·4.1 = 4.18 |

## Strengths (with evidence)

- **pip cannot see user input.** `app/surgery/worker.py:95-110` (`requirement_lines`) re-serializes each validated requirement and checks it again. It refuses CR/LF/NUL/`#`/`\`, a leading `-`, URLs and name drift. `pip_arguments` (`worker.py:113-133`) holds only constants and paths the module created: `--isolated`, `--only-binary=:all:`, `--dry-run`, a fixed index, platform and Python version. `clean_environment` passes an allowlist of variables, and the 60 s timeout comes from `subprocess.run(timeout=...)`.
- **Inconclusive is a separate outcome from "dies".** In `resolve` (`worker.py`, the `proc.returncode != 0 or not isinstance(report, dict)` branch), a network failure, a timeout, a failed start or a missing report each become `inconclusive=True`. `run_resolver` never memoizes those results. `_verdict` (`app/main.py`, around line 870) maps inconclusive to its own wording. This applies principle 2 properly.
- **The resolver cap has no race.** In `operations_route`, `slot.locked()`, the global `retry_after` and `async with slot` run with no `await` in between, so the 20-per-minute global cap counts only runs that actually start. The per-address check runs before the body is read (`main.py` ~902-960).
- **Downloads are refused at the trust boundary.** `_check_download_url` (`app/metadata.py:71-87`) allows only https, `files.pythonhosted.org`, port 443 or none, and no userinfo. `_download_capped` (`metadata.py:89-118`) checks both the declared and the streamed size. `read_capped` (`metadata.py:552-563`) checks `ZipInfo.file_size` and then reads at most cap+1 bytes, which also stops zip bombs that lie in their headers. The client is not configured to follow redirects, so a redirect cannot leave the allowlist.
- **"Unknown is never green" is enforced by the model.** The `PackageNode` field and model validators (`app/models.py:230-270`) refuse HEALTHY for an assumed-latest node or a node with an `unknown_reason`, both at construction and on assignment. `_apply_osv_status` (`main.py`) downgrades a node to UNKNOWN when OSV is unknown or was not queried.
- **Report escaping is built for GFM.** `text()` (`app/report.py:252-277`) escapes the characters that can build links or code (`\`, backtick, `[`, `]`, `<`). It breaks `://` and `www.` autolinks and puts `@` in a code span to defeat the email autolinker. `link()` (`report.py:291-299`) makes a link only from an https URL, percent-encoded. The front end matches: no `innerHTML` in `app/static/js/*.js`, and `httpsLink` (`drawer.js:115-127`) checks `parsed.protocol === "https:"` and sets `rel="noopener noreferrer"`.
- **The diff comes from line origins, not difflib.** `build_edited_manifest` (`app/surgery/operations.py`) tracks where each output line came from, so a repeated line cannot be matched to the wrong copy. It re-validates the edited text and refuses only refusals the edit introduced, keyed by origin. P7 guards this.
- **The CSP is tight.** `script-src 'self'` with no `unsafe-inline`, a hash for Cytoscape's single `<style>` element, `base-uri 'none'` and `frame-ancestors 'none'` (`main.py` ~1110-1126).

## Bugs and problems

### Must fix before 4 Dec (bugfix allowed)

**B1. High: a conflict whose *requirer* is at an assumed version is labelled as definite.** Confidence: confirmed.
- **Evidence.** `detect_conflicts` (`app/graph.py:303-309`) sets `assumed` only from the target node (`node = graph.node(target)`; `assumed=True` only when that target `is_assumed`). The requirer's `version_source` is never checked. Re-choice (`graph.py`, `recheck`, ~718-745) re-picks only nodes that other packages reach, so an unpinned root is never re-chosen to avoid its children's pins. The drawer (`app/static/js/drawer.js:235-238`) and the report's Assumed column (`app/report.py:409`) read only `c.assumed`.
- **Real case.** Take `flask` (unpinned) and `werkzeug==0.14.1`. Flask is assumed at 3.1.x, which declares `Werkzeug>=3.1`. The result is a torn artery labelled "no" in the report's Assumed column, with no "pip may pick another" caveat in the drawer. pip would pick an older Flask and pass.
- **Why it matters.** This breaks principle 1 on the product's core claim, the torn artery. Legacy manifests often mix unpinned frameworks with pinned transitives. The dashed border on the requirer organ is the only hint.
- **Fix.** Set `assumed = target_assumed or graph.node(edge.source).is_assumed`. Add a `requirer_assumed` field, or reword the card: "the assumed version of {requirer} declares ...; pip may pick another {requirer}". Update report line 409 and drawer 235-238. Add a unit test for the flask/werkzeug shape. **Effort: 1-1.5 h.**

**B2. Medium: the after-surgery overlay shows the new version next to the old status.** Confidence: confirmed.
- **Evidence.** `after_node_classes` (`app/visual.py:596-602`) and `graph.js:784-789` only *add* `after-changed` and rewrite the label to `old → new`. The base `node-conflict` and `has-findings` classes and the status text stay. Screenshot 05 shows "requests 2.19.0 → 2.34.2 ✕ Conflict + findings: HIGH" and "certifi 2018.4.16 → 2026.11.20 Vulnerable: HIGH", while the same surgery reports 0 known findings remaining for Plan C.
- **Mitigation.** The banner says "status lines and findings still describe the uploaded patient".
- **Why it matters.** A screenshot or video frame cropped below the banner shows a 2026 certifi as "Vulnerable: HIGH". Principle 4 says decoration encodes data, and here it encodes data for a version that is no longer shown. The `osv_after` data is already in the same response (`main.py`, `operations_route`).
- **Fix.** While the overlay is on, replace the status suffix of a `changed` organ with its after state from `osv_after[name]`: "after: 0 known OSV findings", "after: OSV unknown", or the dedup count. Dim the old conflict or infection glow, or prefix it with "before:". Mirror the rule in `visual.py` and `visual.js`, and the parity test covers it. **Effort: 1.5-2 h.**

**B3. Low: a deeply nested JSON body returns 500 and skips the security headers.** Confidence: confirmed by running it.
- **Evidence.** `json.loads` in `_manifest_text` (application/json branch) and in `operations_route` catches only `ValueError`. A `RecursionError` is not a `ValueError`. In-process, `POST /api/patients` with `b"[" * 100000` and `POST /operations` with `b"[" * 8000` (under the 8 KB cap) both returned **500**. The 500 response had **no `Content-Security-Policy`**, because Starlette's outermost `ServerErrorMiddleware` builds it outside `SecurityHeadersMiddleware`.
- **Impact.** The worker survives, and the body is plain text, so there is no XSS. It is still an unhandled-exception path on a public endpoint, and it contradicts "every response carries" in the README.
- **Fix.** Use `except (ValueError, RecursionError)` in both places, returning 400 or 422. Optionally add a top-level exception handler inside the middleware stack so error responses get the headers too. **Effort: 20 min with tests.**

**B4. Low: the docs give the wrong test count.** Confidence: confirmed. `docs/DEVPOST.md` says "1240 tests collected in total" and "1240 tests" (lines 45 and 69). The suite has 1266. Submitting a number the judges can disprove costs credibility. **Effort: 5 min.**

### After the hackathon

**B5. Low: memory peak from full wheel downloads.** Confidence: likely. `FETCH_CONCURRENCY = 10` (`graph.py:70`) times `ANALYSIS_CONCURRENCY = 2`, at up to 64 MiB per wheel, buffered as chunks plus `b"".join` (`metadata.py:112-118`), gives a theoretical peak above 1 GiB on a 512 MB Render instance. PyPI serves PEP 658 `.metadata` for most wheels, and those are tried first, so the practical risk is low. **Fix:** put a separate semaphore of 1-2 around full wheel downloads, and collect into a pre-sized `bytearray`. **Effort: 30 min.**

**B6. Low: `/suggest` and `/versions` have no per-address limit.** Confidence: confirmed. `suggest_route` fans out one Simple API fetch per conflict target plus one per pinned root, up to about 200, 10 at a time. That work runs outside the analysis semaphore, and the routes have no limiter (`main.py` ~1029-1048). The versions cache absorbs repeats, but every new patient pays the cold cost again. **Fix:** reuse `uploads_limiter`, or add a small one. **Effort: 20 min.**

**B7. Low: the resolver is process isolation, not a sandbox.** Confidence: confirmed, and documented. pip has no memory or CPU rlimit. On Linux, `preexec_fn` with `resource.setrlimit(RLIMIT_AS, ...)` would be cheap. **Effort: 30 min, plus testing on Render.**

## Claims stronger than the evidence

- **README, Security notes, "Headers. Every response carries `Content-Security-Policy` ..."** An unhandled-exception 500 does not carry it (B3). Corrected wording: "Every response the app produces carries ...; a plain 500 from an unhandled error does not." Better: fix B3, and the claim holds.
- **README, "Client address ... the one Render's proxy appended, never a value the client sets".** This holds only if exactly one proxy hop appends to `X-Forwarded-For` before uvicorn, which the `client_address` docstring itself assumes. I could not verify Render's hop count. Without a proxy (local, Docker), the right-most entry is client-controlled. Corrected wording: "keys on the right-most `X-Forwarded-For` entry, which on Render is the address its proxy saw (assumes one proxy hop); without a proxy, the socket address is used only when no header is sent."
- **DEVPOST, "Every claim on screen links to its evidence".** A conflict whose requirer is assumed shows evidence, but not the assumption it rests on (B1). During the overlay, status text describes versions that are no longer shown (B2). Corrected wording, until fixed: "Every conflict, finding and dependency shows its source, URL and fetch time."
- **DEVPOST, "1240 tests".** The count is 1266 (B4).
- **README, "Front end. Text is set only through `textContent`".** I found no `innerHTML`, `insertAdjacentHTML` or `document.write` in `app/static/js`, so this claim holds.

## Top 5 actions (risk reduction per hour)

1. Fix B3: catch `RecursionError` in both `json.loads` calls and add two tests. About 20 min. This removes the only 500 I could reproduce.
2. Fix B4 and the two wording corrections above in README and DEVPOST. About 15 min.
3. Fix B1: set the `assumed` flag from the requirer too, update the drawer and report wording, and add a unit test. About 1-1.5 h. This closes the one principle-1 gap in the core conflict claim.
4. Fix B2: show `osv_after` status for changed organs during the overlay, mirrored in `visual.py` and `visual.js`. About 1.5-2 h. This matters most for the Costume score, because screenshots and video frames will show the overlay.
5. Fix B5 and B6: add a wheel-download semaphore and a limiter on `/suggest`. About 45 min. These harden the public demo against memory spikes and cold fan-out.

## Estimated score after these actions

| Criterion | Now | After |
|---|---|---|
| Potential value | 3.8 | 3.8 |
| Implementation of Kiro | 4.5 | 4.5 |
| Quality and creativity | 4.2 | 4.3 |
| Costume Contest | 4.1 | 4.4 |
| **Overall** | **4.2** | **4.3** |
