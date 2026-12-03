# Judge C (technical) - PostMortem 2.0, round 2

Scope: technical quality, correctness, security, tests, performance, and whether the code keeps the four principles in `.kiro/steering/principles.md`. Reviewed at `3f99a61` (HEAD of `main`) plus the uncommitted working tree (`Dockerfile`, `README.md` modified, `README_HF.md` deleted). I did not read other judges' reports; I looked only at the screenshots in `docs/reviews/round2/screens/`. I sent 9 HTTP requests to the live demo.

## Scores

The rubric is reconstructed (my guess at the Devpost wording). The weights are equal, 25 % each.

| Criterion | Score | Reasoning |
|---|---|---|
| 1. Potential value | 3.9 | It solves a real legacy-Python pain: you can rehearse a pin change with a real `pip --dry-run` and get an exact diff, before and after OSV counts, and Unknowns stated openly. Value is capped by the single fixed target and by public-demo fragility (see the DoS and rate-limit findings). |
| 2. Implementation of Kiro | 4.1 | Spec R1-R10 with 17 tasks and properties traced into tests, an `apis.md` steering file that records real API shapes, two working hooks, and 1095 tests. The suite is red at the freeze, and the README's description of the specs is out of date. |
| 3. Quality and creativity of the idea | 4.0 | The strict vocabulary is the real idea: declared vs resolved graph, constraint pass vs "runs", known OSV finding vs exploitable. It turns a scanner into a surgery rehearsal. The idea is narrow (pip only, one target). |
| 4. Costume Contest | 4.2 | The decoration encodes data (`visual.py` drives both the CSS and the JS, and parity tests check that they agree). Healthy organs are dim, Unknown is fog, there is a reduced-motion mode and a contrast test. Two weak spots: green means *vulnerable*, the opposite of the usual convention, and the big "The patient survives" headline says more than the evidence does. |
| **Overall** | **4.05** | Equal weights. |

## Test result

`python -m uv run pytest -q -p no:cacheprovider` gave **1 failed, 1094 passed in 99.6 s**.

The failing test is `tests/property/test_operations_p7.py::test_applying_the_diff_yields_the_edited_manifest_exactly` (Property 7). Hypothesis shrank it to this counterexample:

```
original = Flask; python_version >= '3.6'  # pinned in 2018          (line 1)
           requests[socks,security]; sys_platform == "win32"  # ...  (line 2)
           urllib3                                                   (line 3)
           Flask; ...  (4)   requests[...]; ...  (5)   Flask; ...  (6)
ops      = [remove_pin urllib3]
```

The edit itself is correct: only line 3 is deleted. The diff is wrong. It reports lines 1-3 as removed and two lines as added at the end, so untouched `Flask` and `requests` lines are shown as changed. `apply_diff` still rebuilds the right text, which is why the first assertion passes and the "only named packages are removed" assertion (test line 73) fails.

Flakiness: the P7 file alone failed 3 of 3 runs (about 0.9 s each), but only because the gitignored Hypothesis example database (`.hypothesis/`) replays the stored counterexample. I re-ran the same property 3 times with `database=None` and random seeds (400 examples each), and all 3 passed. The bug is deterministic, but the test that finds it is intermittent: a clean checkout or CI run will usually pass, and a run that does hit it fails.

**Root cause.** `compute_diff` (`app/surgery/operations.py:230-245`) recomputes the alignment with `difflib.SequenceMatcher` (line 235). SequenceMatcher is not a minimal diff. It anchors on the longest contiguous matching block, here old lines 4-6 against new lines 1-3, and everything outside that block becomes removed or added. The operations already know exactly which lines they delete, rewrite or append, but that information is thrown away.

**Can real users hit it? Yes.** A duplicated name is only a per-line error (`app/validate.py:158`, reason `duplicate`). It does not cause a file-level rejection, so `_create_patient` creates the patient and keeps the full original text (`app/main.py:621-646`). Legacy files that list a block twice (say a "web" section and a copied "worker" section) are realistic. Not every duplicate layout triggers the wrong diff: my own two-section repro with `remove_pin urllib3` diffed correctly. The trigger is a long repeated block that matches out of position. When it fires, the Operating theatre's "N lines changed" list names lines that did not change. That breaks the product rule "any after scenario must state exactly which lines changed".

**Minimal fix (about 1.5 h).**
1. Track where each line came from while the edits are applied. `apply_operation` and `build_edited_manifest` keep `origin: list[int | None]` parallel to the lines: the original index for a kept line, `None` for a rewritten or appended line.
2. `compute_diff` walks that list. Original indices that were skipped become `removed`, lines with an origin become `unchanged`, and `None` lines become `added`, with each rewritten line's `removed` placed just before its `added`.
3. Keep the shrunk example as an explicit `@example` regression test.

A 15-minute stopgap is to strip the common prefix and suffix before calling SequenceMatcher. That alone fixes this counterexample and every single-operation edit, but it does not fix the general case.

## Strengths (with evidence)

- **pip boundary is done properly.** The pip argument list is only constants and paths the worker created itself (`app/surgery/worker.py:99-119`). The requirement file is re-serialized from `ParsedRequirement` objects and re-parsed, and it refuses `\r \n \0 # \` and a leading `-` (`worker.py:82-96`). The subprocess runs with `shell=False`, stdin closed, a cleared environment and a 60 s timeout (`worker.py:121-134`), inside `TemporaryDirectory`. `--only-binary=:all:`, `--isolated` and a fixed `--index-url` are all set. The README says plainly that this is not a sandbox.
- **Upload boundary is capped before the body is read.** `Content-Length` is checked, then the stream is cut off at the cap (`app/main.py:555-570`). Multipart is limited to `max_files=1, max_fields=10`. Uploads are never written to disk. The patient store is capped at 200 (`main.py:126`, `179-189`). There is one global resolver slot that returns 429 instead of queueing (`main.py:866`). The stored report drops the server temp path (`main.py` near 903).
- **Front end treats all data as untrusted.** No `innerHTML`, `insertAdjacentHTML` or `outerHTML` appears in any `app/static/js/*.js`. Links are https-only, with `rel="noopener noreferrer"` (`drawer.js:102-108`), and OSV ids are checked by regex and URL-encoded (`drawer.js:114-118`).
- **Markdown report escaping is deliberate.** Code spans and fences are longer than any backtick run inside them, and backslash, backtick, brackets and `<` are escaped (`app/report.py:21-26`, `245-250`). Pipes are escaped in table cells (`report.py:282`).
- **OSV handling follows `apis.md`.** Pagination re-sends only the queries that returned `next_page_token`, with a `MAX_PAGE_ROUNDS` guard (`app/osv.py:405-440`). Severity is `database_specific` first, then a CVSS v3 base score computed with the correct Roundup (`osv.py:104-108`, `176-210`), else "severity unknown". Dedup is union-find over record ids and aliases (`osv.py:220-250`). Batch failures become Unknown and are never propagated.
- **Metadata recovery is evidence-first.** PEP 658 `.metadata` is used only when its sha256 matches (`app/metadata.py:351-360`). Wheel URLs come only from the PyPI response and must be https (`metadata.py:315`). httpx does not follow redirects by default.
- **Cache stores aware UTC times and rejects naive ones** (`app/cache.py:31-37`, `203`).
- **Principle 3 is enforced in the visual model, not just in copy.** Assumed organs are "unpinned-ok" and never healthy, and the heart monitor is "steady" only if *every* node is healthy (`app/visual.py:13-16`, `416-429`). In the screenshots, Unknown shows as fog and healthy organs are dim grey.
- **`docs/fog-baseline.md` is honest.** It reports that the 10 s target for `unpinned_30.txt` is met "only some of the time" (9.5-25 s cold), and it records tuning that did not help.
- **Assumed-latest expansion is bounded**: 3 levels, 60 packages and 2 re-choice rounds (`app/assumed.py:41-44`), with a memoized lookup per rebuild (`app/graph.py:555-560`). Each cap hit is a named Unknown reason, not silence.

## Bugs and problems

### Must fix before 4 Dec (bugfix work, allowed during the freeze)

**B1. High (red suite, wrong diff). P7 fails, and `compute_diff` can mark untouched lines as changed.** Evidence, reproduction and fix are above. This matters because the exact diff is a core promise, and a red suite at submission undercuts the "property-based tests" story the README tells. Effort: about 1.5 h for the proper fix, or 15 min for the stopgap.

**B2. High (security claim false on the live site). The per-IP limit on `/operations` can be bypassed by sending a fake `X-Forwarded-For`.**
- Code: Render starts uvicorn with `--proxy-headers --forwarded-allow-ips "*"` (`render.yaml` startCommand; also `Dockerfile:28`). With `"*"`, uvicorn 0.34 returns the *leftmost* X-Forwarded-For entry (`.venv/.../uvicorn/middleware/proxy_headers.py:132-133`), and the client controls that entry. `main.py:830` keys the limiter on it.
- Live reproduction: I posted 7 invalid bodies (they never reach pip, because the limiter runs before body parsing) with `X-Forwarded-For: 203.0.113.7`. The results were 422 ×6, then **429** on the 7th. The next request with `X-Forwarded-For: 198.51.100.99` got **422**, so the limit had reset.
- Why it matters: the README states "each IP gets 6 requests per minute". An attacker can rotate the header and keep the one global resolver slot busy, so every visitor gets "theatre occupied". Even without spoofing, 6 runs a minute of up to 60 s each from one address can nearly saturate the slot.
- Fix (about 45 min): key the limiter on the right-most X-Forwarded-For hop (the one Render's proxy appends; verify which hop that is on Render) instead of trusting `*`. Also add a global cap on resolver runs, for example 20 per minute in total, independent of address.

**B3. Medium (principles 1 and 2). An infrastructure failure is reported as "The patient dies on the table / Constraints not satisfied", and the result is cached for an hour.**
- `main.py:897` sets `verdict` to `DOES_NOT_SURVIVE` for *any* `ok=False`, and `honesty` to "Constraints not satisfied ..." (`main.py:794`). That includes a timeout, "the resolver could not start", `UnsafeRequirement`, and pip failing because PyPI was unreachable.
- A PyPI outage makes pip print "No matching distribution found". `conflict_message` then adds the hint "no wheel of X exists for the target; it is sdist-only ..." (`worker.py:141`, `174`), which is a factual claim with no evidence behind it.
- The memo treats only two error prefixes as transient (`worker.py:286`). A network-caused failure is therefore remembered as a conflict for `MEMO_SECONDS=3600` (`worker.py:289`).
- Fix (about 1 h): add `ResolutionResult.inconclusive`, set it for timeouts, start failures and pip output containing connection errors (`Could not fetch URL`, `Max retries exceeded`, `NewConnectionError`, `ConnectionError`, `ReadTimeout`). Show "Surgery inconclusive: the resolver could not finish. Not a verdict." Never memoize it, and reword the hint to "pip found no matching distribution (no wheel for the target, or PyPI was unreachable)".

**B4. Medium (real user path). `set_pin` on a package that appears twice returns 422.**
- Reproduction: `flask==0.12.2\nrequests==2.19.0\nurllib3==1.24.1\n\nflask==0.12.2\nrequests==2.19.0\n` with `set_pin requests ==2.20.0` raises `OperationError: The edit would add a refused line: duplicate of line 3: requests`.
- Cause: `apply_operation` rewrites both lines. `build_edited_manifest` compares refusals by `(reason, line text)` (`operations.py:205-223`), and the rewritten duplicate has new text, so it counts as a "fresh" refusal.
- Why it matters: the drawer offers Set pin on an organ that the user then cannot operate on, and "Suggest a cure" can propose exactly this.
- Fix (20 min): key `duplicate` refusals by `(reason, canonical name)`, not by line text.

**B5. Medium (DoS on the public URL). Uploading and analysing patients has no rate limit and no concurrency limit.**
- `POST /api/patients` and `GET /api/patients/{id}` are unthrottled. The per-patient lock does not limit *different* patients.
- One cold analysis can fan out to 200 PyPI JSON lookups, 60 Simple-API lists and OSV batch plus detail calls. `docs/fog-baseline.md` measured 46 MB decoded for one 30-line unpinned patient.
- On a Render free instance (512 MB, which I assume), roughly ten concurrent cold uploads with varied versions are a likely out-of-memory or stall during judging. Confidence: likely, not load-tested.
- Fix (about 1 h): a global `asyncio.Semaphore(2)` around cold `_ensure_analysis` work, returning 429 or queueing briefly, plus a per-address upload limit using the B2 client key.

**B6. Low (claims hygiene).** The README hero image `docs/screenshots/autopsy-table.png` does not exist, so the image is broken, and the video is a placeholder. The README also says "P1-P14" and "15 tasks", but `tasks.md` has 17 tasks and the tests include P15-P17. It says "P7 found two line-ending bugs ... now regression tests", while P7 is currently red. Effort: 20 min plus recording time.

### After the hackathon

**A1. Medium. Wheel download has no size cap.** `metadata.py:362` runs `await http_client.get(wheel_url)` and holds the whole wheel in memory. It also reads `METADATA` from the zip without checking `ZipInfo.file_size`. Anyone can publish a package to PyPI, so a release with an empty `requires_dist`, no `core-metadata` and a huge wheel (or a METADATA zip bomb) is attacker-reachable. It is rare in practice, because PyPI backfilled PEP 658 metadata. Fix (45 min): stream the download with a 50 MB cap, check `Content-Length`, and refuse members over 1 MB.

**A2. Low. Wheel URLs are checked only for `https://`, not for the host** (`metadata.py:315`). Trust rests on PyPI's response. Fix (10 min): allow only `files.pythonhosted.org`, which also covers the derived `.metadata` URL.

**A3. Low. Bare URLs in OSV summaries become links in GFM renderers.** `report.text()` (`report.py:245-250`) escapes brackets and `<`, but GFM autolinks bare `http(s)://` and `www.` text, so an `http:` link can appear despite "only https URLs become links". Fix: escape `:` after a scheme, or break the pattern with a zero-width joiner.

**A4. Low. The resolver is a process, not a sandbox.** pip runs with the app's network and filesystem rights. This is documented honestly. Run it in a container or under a separate user.

**A5. Low. Green means "vulnerable"** (screenshot `02-patient.png`: green hexagons on vulnerable organs). Most developers read green as OK, and the legend has to override that. Consider a sickly yellow-green with the ☣ glyph always visible, which is already partly done.

**A6. Low. The security headers are missing.** The app sends no CSP or `X-Content-Type-Options`. Add `Content-Security-Policy: default-src 'self'` (Cytoscape is vendored), so the textContent discipline has a second line of defence.

## Claims stronger than the evidence (corrected wording)

| Where | Claim | Corrected |
|---|---|---|
| README, Security notes | "each IP gets 6 requests per minute" | "6 requests per minute per client address, as reported by the proxy (best effort; not a hard security boundary)", after B2 is fixed. Until then the claim is false. |
| README, Security notes | (implied) abuse limits protect the service | "Uploads and analysis are not rate-limited" (until B5 is fixed). |
| README, How Kiro was used | "P7 found two line-ending bugs ... both counterexamples are now regression tests" | Add "P7 also found a diff-alignment bug with duplicated lines (fixed in <commit>)", or fix B1 first. |
| README | "properties P1-P14", "15 tasks", tests "P1-P8, P11-P13" | "P1-P17", "17 tasks", tests "P1-P8, P11-P13, P15-P17". |
| UI verdict on any failure | "The patient dies on the table", "Constraints not satisfied" | For a timeout or network failure: "Surgery inconclusive: resolver did not finish - not a verdict" (B3). |
| Resolver hint | "no wheel of X exists for the target; it is sdist-only or built for older Pythons" | "pip found no matching wheel of X for the target (or could not reach PyPI)". |
| Status label | "Unpinned, assumed OK" | "Unpinned: no conflict or known OSV record at the assumed version". "OK" reads as a health claim. |
| UI headline | "The patient survives" (large type) | Keep the costume, but put "constraints satisfied" in the headline itself, e.g. "The patient survives the rehearsal", with the honesty line kept next to it as now. |
| README, Security notes | "Uploads are capped at 64 KB and 200 lines" | "64 KB and 200 requirement lines (comments and blank lines are not counted)". |

## Top 5 actions (ordered by risk reduction per hour)

1. **Fix B2, the spoofable rate limit, and add a global resolver cap** (45 min). The README's security claim is false on the live site, and judges can trivially lock the theatre.
2. **Fix B1, P7 and `compute_diff`** (1.5 h, or 15 min for the stopgap first). This turns the suite green and keeps the exact-diff promise. Add the counterexample as `@example`.
3. **Fix B4, `set_pin` on duplicated packages** (20 min). It is a visible 422 on a normal path, with a one-line cause.
4. **Fix B3, inconclusive vs conflict** (1 h). Without it, principles 1 and 2 are broken on the most likely demo-day failure, a slow or flaky PyPI from Render, and the wrong verdict is cached for an hour.
5. **Fix B5 (analysis semaphore and upload limit) and B6 (README fixes, the missing hero screenshot, and the video)** (1.5 h). This protects the 512 MB instance while judges use it and removes the visible placeholders.

Total: about 5 h. **Estimated score after these actions:** value 4.0, Kiro 4.4, idea 4.0, costume 4.3, so **overall about 4.2**.

## Method notes

- The full suite ran once, with the result above. P7 alone ran 3 times with the database (failed 3 of 3) and 3 times with fresh seeds and no database (passed 3 of 3). The scratch script was `%TEMP%\judgeC_p7.py`, outside the repo.
- Live requests: 1 sample patient and 8 operations probes with invalid bodies, so no pip run was started.
- Not checked: the KIRO_LOG history in depth, a load test of B5 (marked likely), and Render's exact X-Forwarded-For hop order.

