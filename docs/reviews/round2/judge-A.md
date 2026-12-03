# Judge A: PostMortem 2.0 (Kiroween 2026, Costume Contest), round 2

Focus: potential value and submission readiness. Written 2 Dec 2026, the day of the feature freeze.

## How this review was done, and its limits

- I read `README.md`, `docs/KIRO_LOG.md`, `.kiro/steering/product.md` and `principles.md`, `samples/`, `render.yaml`, `Dockerfile`, `docs/fog-baseline.md`, `docs/self-autopsy.md`, `git status`, `git log`, and the code paths behind the main claims (`app/surgery/worker.py`, `plans.py`, `suggest.py`, `operations.py`, `app/main.py`, `app/validate.py`, `app/static/js/app.js`).
- I ran the test suite locally: `python -m uv run pytest` gave **1 failed, 1094 passed in 146 s** (details in W3).
- **My HTTP requests to the live site were blocked by this judge's tool sandbox.** Live behaviour below comes from the organiser's browser observations and the five screenshots in `docs/reviews/round2/screens/`. I did not read anything else under `docs/reviews/`.
- **The rubric is a guess.** The official rules page could not be read. I assume last year's Kiroween structure: every entry is judged on Potential Value, Implementation (of Kiro) and Quality of the Idea, and the Costume Contest category adds "a haunting user interface that is polished and unforgettable". Submission requirements are assumed to be the usual Devpost set: a working URL, a public repo with an OSI license and a `/.kiro` folder that is not git-ignored, a demo video of at most about 3 minutes on YouTube/Vimeo, and a write-up explaining how Kiro was used.

## Scores

Weights (my judgement for a Costume Contest entry): Potential value 25 %, Implementation of Kiro 25 %, Quality and creativity of the idea 20 %, Costume Contest 30 %.

| Criterion | Score | Reason |
|---|---|---|
| Potential value | 3.5 | A real problem with an honest, evidence-labelled answer that no single existing tool gives, but the one demo comparison ends at 45 → 44 findings for both plans, so it does not yet show a user a better decision. |
| Implementation of Kiro | 4.3 | Spec with numbered criteria and properties, five steering files with a real "apis.md was written after a bug" story, two working hooks, Hypothesis properties that caught real bugs, a dated log; held back by stale claims in KIRO_LOG/README and a red property test today. |
| Quality and creativity of the idea | 4.0 | "Rehearse the surgery before you operate" is a distinct and well-bounded idea, and the honesty vocabulary (constraint pass, Unknown is never green) is unusual and well thought out. |
| Costume Contest | 3.8 | The metaphor encodes data (torn artery = conflict, infection glow = OSV, fog = Unknown, "survives / dies on the table" = resolver verdict), but the first screen is heavy on text and the organs are plain geometric shapes, so it is more "clear" than "unforgettable". |
| **Overall** | **3.9** | 0.25·3.5 + 0.25·4.3 + 0.20·4.0 + 0.30·3.8 = 3.89. |

## What a judge sees in 5 minutes

1. **GitHub README.** The first thing under the title is a broken image (`docs/screenshots/autopsy-table.png` does not exist, README:9), then "Video: placeholder: not recorded yet" (README:13). That is the worst possible first 10 seconds and it costs nothing to fix.
2. **Live site.** Render free tier: a cold wake can take 30-60 s before the page appears. Once up, the landing page (screen 01) is clean and the single red call to action, "Summon the demo patient", is obvious. The right-hand legend is a wall of text.
3. **Patient (screen 02).** The heartbeat line reads "Arrhythmia — 1 torn artery", the graph shows requests and urllib3 as red diamonds with a dashed red artery labelled "torn: needs <1.24,>=1.21.1 / pinned 1.24.1", and two grey fogged squares for itsdangerous and markupsafe. This is the moment that convinces: the conflict is found from evidence and drawn where the eye goes.
4. **Drawer (screen 03).** Every claim has a source, a URL and a fetched-at timestamp (`pypi-json`, `https://pypi.org/pypi/requests/2.19.0/json`, `2026-12-02T13:30:23Z`). The flask 0.12.2 wheel-METADATA fallback is the best single proof of "evidence over assumptions".
5. **Compare A vs B (screen 04).** Both plans say "The patient survives", both change 3 lines, both go from 45 to 44 known OSV findings. The judge's likely reaction is "so which one should I pick, and why is the patient still carrying 44 findings?" That is where the value story stops.

## Strengths

- **Evidence on every claim, visible in the UI.** The drawer shows source, URL and fetch time per conflict (screen 03). The flask 0.12.2 case (empty `requires_dist` in PyPI JSON, dependencies recovered from the wheel's METADATA) is a concrete, checkable win over tools that trust PyPI JSON (KIRO_LOG:14, `.kiro/steering/apis.md`).
- **Honest resolver wording.** The verdict is always paired with "Constraints satisfied - runtime not tested" (`app/surgery/worker.py:56`, screen 04), and OSV copy says "A known OSV finding is not proof of exploitability; no OSV record does not mean safe". This differentiates it from Snyk/Dependabot dashboards.
- **Safe pip rehearsal.** The argument list is built from constants (`app/surgery/worker.py:96-117`): `--dry-run --only-binary=:all: --ignore-installed --isolated`, fixed `--python-version/--platform/--implementation`, fixed index URL, requirement lines re-serialised from validated objects and re-checked (`worker.py:79-93`). `/operations` has a body cap, 10-operation cap, 6/min per IP and a single resolver slot (`app/main.py:751-866`). The README is candid that this is process isolation, not a sandbox (README "Security notes").
- **Exact diffs per plan.** Screen 04 shows line-numbered `-`/`+` lines and the "Resolved versions" list per plan, which directly meets the product rule "Any after scenario must state exactly which lines changed" (with the duplicate-line exception in W3).
- **The tool found something its authors did not expect.** The first live resolver run showed that the sdist-only MarkupSafe 1.0 / itsdangerous 0.24 stop pip before the urllib3 conflict (KIRO_LOG:20), and the plans now move them to the first releases with a wheel (`app/surgery/plans.py:12-15`). It is a good, truthful demo beat.
- **Kiro use is real and documented with commits.** Requirements R1-R10 with numbered criteria, design properties, 17 tasks run one at a time (`.kiro/specs/postmortem/`), the `apis.md` story (wrong `/json` latest endpoint and an invented `files` key, then corrected again for OSV; KIRO_LOG:13-16), a related-tests-on-save hook that went from 194 s to targeted runs (`.kiro/hooks/run-related-tests.json`, `scripts/hooks/run_related_tests.py`), and a self-autopsy hook that runs PostMortem on its own `uv.lock` (`docs/self-autopsy.md`).
- **Property tests found real bugs.** P7 caught two CRLF/line-break bugs in manifest editing that unit tests missed, and both counterexamples became regressions (KIRO_LOG:22). 13 property test modules in `tests/property/`.
- **Measured performance with honest caveats.** `docs/fog-baseline.md` records cold/warm times for both samples and admits that the 10 s target for `unpinned_30.txt` is met only some of the time.
- **Mobile works.** At 390 px the organ list is readable and keyboard/touch-friendly (screen 05).

## Weaknesses and problems

### Must fix before 4 Dec

**W1. No video (High).** README:13 says "placeholder: not recorded yet". Devpost entries without a video are usually not judged, and for a Costume Contest entry the video is where motion (breathing, heartbeat, fog) is seen at all. Fix: record and upload the outline below, link it in README and Devpost. Effort: 3-4 h including one retake.

**W2. Broken hero image and no screenshots in the README (High, first impression).** `docs/screenshots/autopsy-table.png` is referenced at README:9 with alt text "(screenshot placeholder)" and does not exist; `docs/screenshots/` does not exist; KIRO_LOG:3 still says "Screenshots are not taken yet". Fix: copy `docs/reviews/round2/screens/02-patient.png` and `04-compare-a-b.png` to `docs/screenshots/`, point the README at them, add one line of caption each, and drop the "placeholder" alt text. Effort: 0.3 h.

**W3. The test suite is red today (High for readiness, Medium for users).** `python -m uv run pytest` → `FAILED tests/property/test_operations_p7.py::test_applying_the_diff_yields_the_edited_manifest_exactly`, 1 failed / 1094 passed. It reproduces every run from the local Hypothesis database. I reproduced it directly: for a manifest with duplicate lines (`Flask; …`, `requests`, `urllib3`, `Flask; …`, `requests`, `Flask; …`) and the operation `remove_pin urllib3`, `build_edited_manifest` produces the correct text, but `compute_diff` (`app/surgery/operations.py:230-245`, `difflib.SequenceMatcher`) reports lines 1 and 2 (`Flask`, `requests`) as removed and re-added as well as line 3. So the displayed "exact diff" claims edits the user did not make. The validator flags duplicates but does not reject the file (`app/validate.py:151-160`, `app/main.py:52-54`: per-line errors, patient still created), so a real upload can reach this path. The README tells judges to run the tests (README "Quick start"). Fix (bug fix, allowed under the freeze): build the diff from the line indices the operation actually touched instead of re-diffing text, or anchor the diff by line position when old and new have the same length except for the edited lines; keep the counterexample as a unit regression, as was done for the earlier P7 bugs. Effort: 1-2 h.

**W4. Kiro documentation is stale and in places now false (Medium-High, directly on the Kiro criterion).** Concrete cases:
- KIRO_LOG:38 says "Task 15 (R8, report export) is not built", but `tasks.md` marks 15 done, commit `9682cb9` ships `report.md`/`report.json`, and the README advertises them.
- KIRO_LOG:3 says screenshots are not taken; they now exist.
- KIRO_LOG:24 marks the hooks row "(uncommitted)"; they were committed in `5afc82a`.
- The KIRO_LOG timeline stops at `a2e59aa` and omits `9682cb9` (report export), `a671889` (R10 assumed-latest versions, the largest late change, measured in `fog-baseline.md`) and `3f99a61` (manylinux2014 target).
- README:86 says "R1-R9" and "15 tasks"; the spec has R1-R10 and 17 tasks. The README Features list never mentions R10 (unpinned lines examined at an assumed newest version), even though the upload box and legend do.
- README:92 and KIRO_LOG:42 say "MCP servers … were not used", while `.kiro/settings/mcp.json` (Playwright MCP, uncommitted) was used today for browser verification and screenshots (`.playwright-mcp/` logs).
A Kiro-criterion judge who spots one false statement will discount the rest of an otherwise strong log. Fix: one KIRO_LOG pass (three new rows, correct the four lines above, update test count to 1095), README counts and an R10 bullet, commit `mcp.json` and describe the MCP use honestly ("Playwright MCP, used at the end to verify the deployed UI and take screenshots"). Add `.playwright-mcp/` to `.gitignore`. Effort: 1 h.

**W5. Compare A vs B does not show a difference (Medium-High, the value story).** Both curated plans change 3 lines, both survive, both go 45 → 44 known OSV findings (screen 04). `app/surgery/plans.py:5-7` says the comparison "shows that fewest edits and fewest known OSV findings are separate objectives", but the numbers on screen show the opposite: the objectives are tied. Plan A also fixes the conflict by *downgrading* urllib3 to 1.23, which a security-minded judge will notice. "Suggest a cure" (`app/surgery/suggest.py:3-12`) only targets conflicts and missing wheels, never findings, so nothing on screen helps the user reduce the 44 findings. Fix options, cheapest first:
- (copy only, 0.3 h) Rewrite the plans docstring and the Compare summary so they state what the result actually shows: "Both cures close the torn artery with three edits and leave 44 known findings; closing a conflict is not the same as healing the patient."
- (curated content, borderline new feature, 1.5-2 h) Add a Plan C, which R7.5 already allows ("up to three candidate operations"): a modernising plan, for example `requests` to a current 2.32.x, `urllib3` to the matching 1.26.x or 2.x line, `idna`/`certifi` to current releases, plus the two fog fixes. It must be verified with a live dry-run first and its OSV count shown. If it survives with, say, 6-7 changed lines and far fewer findings, the Compare screen finally shows a real trade-off (fewest edits vs fewest findings), which is the product's whole pitch. Do not ship it unverified.

**W6. Uncommitted work and stale deployment notes (Medium).** `git status`: modified `README.md` and `Dockerfile`, deleted `README_HF.md`, untracked `.kiro/settings/`, `.playwright-mcp/`, `docs/reviews/round2/`. The live site deploys from `main`, and judges read GitHub, so none of this exists for them yet. `render.yaml:1` still says "Prepared, not yet deployed" although it is live. Fix: commit the README/Dockerfile/HF removal and `mcp.json`, git-ignore `.playwright-mcp/`, fix the `render.yaml` comment. Effort: 0.2 h.

**W7. Cold start risk on the live URL (Medium).** Render free instances sleep after idle time and wipe `/tmp`, so the first judge waits for the wake-up and then for a cold analysis (3-4 s locally per `fog-baseline.md`, more on Render) and the first pip dry-run. Fix (ops, not a feature): set an external uptime ping (for example every 10 minutes to `/api`) for the judging window, and put one sentence in the Devpost text: "If the page takes up to a minute to appear, the free host is waking up." Effort: 0.25 h.

**W8. No Devpost write-up drafted in the repo (Medium).** KIRO_LOG's "Questions the write-up must answer" section is good raw material, but there is no text for "Inspiration / What it does / How we built it / Challenges / Accomplishments / What's next". Fix: draft it from README + KIRO_LOG, lead with the flask 0.12.2 and the sdist-only discoveries. Effort: 1-1.5 h.

### Nice to have

**N1. The app's own self-autopsy shows HIGH findings (Medium, credibility).** `docs/self-autopsy.md` reports starlette 0.41.3 with 7 deduplicated findings (worst HIGH) and jinja2 3.1.5 with 1 MODERATE, and `pyproject.toml` still pins `fastapi[standard]==0.115.6` and `jinja2==3.1.5`. A security tool that ships with known HIGH findings on its own report invites the question. Fix: bump jinja2 and FastAPI (to a release that allows a fixed Starlette), run the tests, let the hook regenerate `self-autopsy.md`, and use the before/after as a 10-second video beat ("PostMortem operated on itself"). This is a dependency change during the freeze; do it only if the suite passes cleanly. Effort: 1-1.5 h.

**N2. README Limitations are thin (Low-Medium).** README "Limitations" lists only the fixed target. Missing: only `requirements.txt` is read (no `pyproject.toml`, `uv.lock`, `poetry.lock`); sdist-only releases stay Unknown; the A/B/C plans exist only for the demo patient (`app/main.py:958-961`); assumed-latest expansion stops at 3 levels / 60 packages (`fog-baseline.md`); OSV coverage is "known records" only. Stating these up front reads as maturity. Effort: 0.3 h.

**N3. First screen is text-heavy (Low-Medium, costume).** The legend on screen 01 is a 13-line paragraph before any organ appears. Collapse it by default to one line per glyph, with the long text behind "Read the full legend". CSS/copy only. Effort: 0.5 h.

**N4. "0 Unpinned, assumed OK" chip at zero (Low).** `renderChips` (`app/static/js/app.js:142-163`) renders every status even at zero, so the demo patient shows a chip for a state it does not have. Hide zero-count chips except Conflict and Unknown (whose zero is information). Effort: 0.2 h.

**N5. favicon 404 (Low).** The only console error. Add a small coffin or skull `favicon.ico`/SVG and a `<link rel="icon">` in `app/templates/index.html`. Effort: 0.15 h.

**N6. Resolver concurrency comment disagrees with the code path (Low).** `app/surgery/worker.py:19` says "At most two resolver runs at a time" (`BoundedSemaphore(2)`, line 69), while `app/main.py:863` allows one at a time via `resolver_slot`. The effective limit is one; align the comment. Effort: 0.1 h.

**N7. KIRO_LOG quotes the earlier AI judges' scores (Low).** KIRO_LOG:21 shows "3.4/5", "3.7/5", "3.3/5". It is honest evidence of the reviewer-agent loop, but it hands human judges an anchor. Keep the reviews linked; consider dropping the numbers or adding the round-2 outcome next to them. Effort: 0.1 h.

## Proposed 3-minute video (target 2:50)

Record against a warmed live site (or local, saying so), at 1440×900, with motion enabled. Cut every wait.

| Time | Show | Say (gist) |
|---|---|---|
| 0:00-0:15 | A real-looking 2018 `requirements.txt` in an editor, then the landing page. | "You inherit a Flask app from 2018. pip-audit gives you a list. PostMortem lets you rehearse the surgery before you touch the repo." |
| 0:15-0:40 | Summon the demo patient. Heartbeat flips to "Arrhythmia — 1 torn artery". Pan the graph. | Decode the costume in one breath: red torn artery = version conflict, green infection = known OSV finding, grey fog = Unknown, breathing speed = urgency. "Every effect is data." |
| 0:40-1:05 | Click the torn artery → drawer on requests: specifier, pinned version, source URL, fetched-at. Then open flask: dependencies from wheel METADATA. Then markupsafe in fog: "No wheel found on PyPI". | "Every claim shows where it came from. PyPI's JSON says Flask 0.12.2 has no dependencies; its wheel says otherwise, so we read the wheel. Where we know nothing, we say Unknown, never green." |
| 1:05-1:20 | Force remove (hypothetical) on urllib3: who would bleed. | "What dies if I cut this out? On paper only." |
| 1:20-1:55 | Suggest a cure → Operate. "The patient survives", "Constraints satisfied - runtime not tested", the line diff, OSV before/after. | "A real pip dry-run: binary wheels only, fixed target, no install, options built in code. Success means the constraints fit, not that your app runs." |
| 1:55-2:15 | Compare A vs B (vs C if W5 is done). Download report.md and scroll it for 2 s. | "Two cures, one torn artery. Fewest edits is not fewest findings." Show the report: same facts, same evidence links. |
| 2:15-2:48 | Kiro, fast: `requirements.md` with R-ids → `apis.md` (the wrong-endpoint story) → save a file and the related-tests hook runs → a Hypothesis counterexample turned regression → self-autopsy output (with the N1 fix: before/after) → Playwright MCP screenshot run. | "Spec first, steering to stop invented APIs, hooks that test on save and autopsy our own lockfile, properties that found bugs unit tests missed." |
| 2:48-2:55 | Title card: tagline, live URL, repo. | "Don't just scan your dependencies. Perform surgery before you change them." |

## Top 5 actions before submission (ordered by score impact per hour)

1. **Fix the GitHub first impression and commit (0.5 h).** Real screenshots in `docs/screenshots/` and the README hero (W2), commit the pending README/Dockerfile/HF changes and `mcp.json`, ignore `.playwright-mcp/`, fix `render.yaml:1` (W6), set an uptime ping for judging (W7).
2. **Make the Kiro story accurate (1 h).** Update KIRO_LOG and README: task 15 built, R10 and three missing commits, 17 tasks / R1-R10, 1095 tests, hooks committed, Playwright MCP used (W4).
3. **Turn the test suite green (1-2 h).** Fix the duplicate-line diff in `compute_diff` and keep the counterexample as a regression (W3).
4. **Make Compare show a decision (0.3 h copy, or 1.5-2 h for a verified Plan C).** At minimum correct the plan copy; better, add a dry-run-verified modernising Plan C under R7.5 (W5; Plan C is curated content and borderline new feature, so ship only if verified).
5. **Record the video and write the Devpost text (4-5 h).** Mandatory; follow the outline above, reuse KIRO_LOG for the "How we built it" section (W1, W8). Its position at 5 is only because of its cost: without it the entry is likely not judged at all.

If time remains after these, N1 (bump starlette/jinja2 and show the self-autopsy before/after) is the best next item.

## Estimated score after the five actions

| Criterion | Now | After |
|---|---|---|
| Potential value | 3.5 | 3.8 (3.6 if only the copy fix for W5) |
| Implementation of Kiro | 4.3 | 4.5 |
| Quality and creativity of the idea | 4.0 | 4.0 |
| Costume Contest | 3.8 | 4.0 (the video shows the motion that screenshots cannot) |
| **Overall** | **3.9** | **about 4.1** (0.25·3.8 + 0.25·4.5 + 0.20·4.0 + 0.30·4.0 = 4.08) |
