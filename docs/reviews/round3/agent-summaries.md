# Round 3: the judges' returned summaries, verbatim

Each judge (a Kiro `semantic_reviewer` sub-agent, run independently on 3 Dec 2026 against the uncommitted working tree on the local server) wrote its full report to its own file: [judge-A.md](judge-A.md), [judge-B.md](judge-B.md), [judge-C.md](judge-C.md), [judge-D.md](judge-D.md). Below is the summary each one returned when it finished, copied without edits. Screenshots: [screens/](screens/), taken with the Playwright MCP.

## Judge A: potential value and submission readiness

I wrote the full report to `docs/reviews/round3/judge-A.md`, replacing the stub. My overall score is 3.9 out of 5, and two things block submission today: there is no video, and most of what the README describes is not yet on GitHub or the live site.

| Criterion | Score | Weight (my guess) | Main reason |
|---|---|---|---|
| Potential value | 3.5 | 30 % | Rehearsing a pip dry-run with a line diff and before/after OSV counts is a real step beyond pip-audit and pipdeptree. But only `requirements.txt` is read, Compare exists only for the demo, and on my own test file PostMortem showed a conflict as definite when it came from a version it had guessed itself. |
| Implementation of Kiro | 4.3 | 25 % | The spec ids (R1-R11) are cited by tests, and there are seven steering files, four hooks, the Playwright MCP, Hypothesis tests for P1-P17 and a thorough KIRO_LOG. KIRO_LOG admits no hook run inside the IDE was ever captured. |
| Idea | 4.0 | 20 % | The autopsy metaphor maps cleanly onto the data, and the honesty rules set it apart. The building blocks (pip dry-run, OSV) are standard. |
| Costume | 4.0 | 25 % | The graph encodes status and severity well, in text too. The after-surgery overlay contradicts the verdict, and the operating theatre has little costume. |
| **Overall** | **3.9** | | The weights are guessed because the rules page could not be read. |

**Problems found, beyond the screenshots:**
- **Untracked files (High).** `git status` shows `docs/screenshots/` (the README hero image), `.kiro/settings/mcp.json`, `.kiro/hooks/spec-task-tests.json`, `.kiro/steering/live-smoke.md`, `docs/DEVPOST.md`, `docs/VIDEO_SCRIPT.md` and 13 test files as untracked. Render still runs `3f99a61`, so Plan C and the after-surgery overlay are not live.
- **After-surgery overlay (Medium-High, screen 05).** After Plan C, the node `urllib3 1.24.1 → 2.8.0` still says "Conflict + findings: HIGH", and every changed organ still says "Vulnerable: HIGH". The Plan C card says 0 known findings remain.
- **Wrong conflict on a real manifest (Medium).** I uploaded `django==3.2.0, requests>=2.20, numpy==1.21.0, pandas, celery==5.2.0`. PostMortem picked pandas 2.3.2 on its own and reported a torn artery `pandas → numpy >=1.26.0` marked `assumed: false`. The cause is `app/graph.py` lines 303-308: the flag only looks at the required package, never at the requiring one. Suggest a cure then proposed jumping to `numpy==2.2.6`.
- **numpy 1.21.0 not flagged (Medium, likely).** It probably has no wheel for CPython 3.12, but Diagnose did not say so. I did not run Operate to confirm.
- **Out-of-date docs (Low).** README and DEVPOST say 1240 tests, while today's run passed 1266. KIRO_LOG line 32 still says "(uncommitted at time of writing)".

The report also lists smaller nice-to-have items: one-try PyPI fetches that fail with a 502, Simple API URLs labelled `pypi-json`, mixed UTC formats, a repeated comparison sentence, and a 13.7 s cold analysis for a 5-line file.

**Top 5 actions, by score impact per hour:**
1. **Commit and push everything, then check the site (45 min).** Wait for the Render deploy, run `/live-smoke` on the live URL, and click every README link on github.com.
2. **Fix the doc numbers and capture a hook run (30 min).** Change the test count to 1266, put the commit hash in KIRO_LOG, and screenshot one hook running inside Kiro.
3. **Fix the assumed-conflict flag (1 h).** Set `assumed=True` when either end of the conflict is an assumed version, and add a test.
4. **Make the overlay agree with the verdict (1-2 h).** While the overlay is on, label status lines "before:" and fade the old conflict and infection styling on organs whose version changes.
5. **Record and upload the video (3-4 h).** It is mandatory. Record it from `VIDEO_SCRIPT.md` on the warmed live site after actions 1-4.

I estimate the score at about 4.1 after these actions (value 3.7, Kiro 4.5, idea 4.0, costume 4.2). Without the video the entry is not eligible.
## Judge B: implementation of Kiro

I've written the report to `docs/reviews/round3/judge-B.md`. The Kiro evidence holds up on almost every check, but the repo as committed today shows none of task 18, and some counts and claims in the write-up are stale or overstated. Verdict: NEEDS_CHANGES.

**Scores** (my guessed weights: value 20 %, Kiro 30 %, idea 20 %, costume 30 %)

| Criterion | Score |
|---|---|
| Potential value | 3.8 |
| Implementation of Kiro | 4.3 |
| Quality and creativity of the idea | 4.2 |
| Costume Contest | 4.3 |
| **Overall** | **4.2** |

**What checked out**
- **Dates and hashes:** every KIRO_LOG hash and time matches `git log` to the minute. The original `tasks.md` in `1d4f5d0` has 15 top-level tasks; today it has 18, all ticked.
- **Kiro's own records:** `.config.kiro` shows the requirements-first workflow. `tasks.meta.json` holds Kiro's records of property-test runs.
- **Spec and steering:** `requirements.md` has R1-R11. There are seven steering files using all three inclusion modes (always, `fileMatch` for `apis.md`, manual).
- **Hooks:** all three hook files match the v1 schema in the kiro.dev docs (I fetched them).
- **Properties:** all 17 are named in 15 test files.
- **Traceability:** tests cite R7.6, R10.4, R11.1, R2.12, R9.4 and R6.3 (for example `tests/unit/test_hardening.py:2-4,46` and `tests/property/test_assumed_p15.py:2`). I checked the citations by searching, not by re-reading every assertion.
- **Trailer:** exactly 15 commits, `f8216e2` to `3f99a61`, carry it.
- **Playwright MCP:** the page snapshots in `.playwright-mcp/` (2 Dec and 3 Dec) line up in time with the screenshots, so the MCP use is real.
- **Hook script run:** for `tests/unit/test_models.py` it ran only that file: 25 passed, 2.9 s inside the script, 6.7 s wall time including `uv` start-up. My first attempt returned no output; a rerun with stdin redirected worked.

**Problems**
- **High:** 59 tracked files are changed and not committed, plus untracked files: the MCP config, the task-finished test hook, `live-smoke.md` and `DEVPOST.md`. KIRO_LOG has four rows marked "uncommitted".
- **Medium:**
  - **Stale test count:** 1266 tests are collected, but README, DEVPOST and KIRO_LOG say 1240.
  - **No in-IDE hook run captured:** none is on record, and KIRO_LOG admits this.
  - **Possible full-suite runs:** the save hook passes no file path and relies on the event arriving on stdin. If stdin is empty, the script runs the whole suite on every agent save. The docs example uses `{{filePath}}`.
  - **Overstated task-runner claim:** "every task was run by the task-execution sub-agent" goes further than `tasks.meta.json`. It records runs for only 10 of 17 properties (none for P1, P2, P9, P10, P13, P14), and task 18 looks like review fixes worked from chat.
- **Low:**
  - **Trailer wording:** README and DEVPOST say "some commits", but it is every commit since 30 Nov 15:32 (15 of 25).
  - **R10 date:** README says R10 was added 1 Dec; git shows 2 Dec.
  - **Freeze:** Plan C and the overlay were added after the 2 Dec freeze in `product.md`.
  - **MCP evidence:** the strongest MCP facts are unpublished. Kiro browsed kiro.dev through the MCP, and the favicon 404 it saw became a fix.
  - **Compare screenshot:** `04-compare-a-b-c.png` was taken mid-run and shows a panel background break.

**Top 5 actions by score impact per hour**
1. Commit task 18 in 5-6 logical commits made from Kiro, so they carry no trailer, and put the hashes into KIRO_LOG (about 50 min).
2. Capture one save-triggered and one task-finished hook run inside the IDE, and add `{{filePath}}` if stdin turns out to be empty (about 45 min).
3. Fix the claims: 1240 → 1266, the task-runner wording, the trailer wording, the R10 date (about 25 min).
4. Document the kiro.dev browsing and the favicon fix, and commit one trimmed MCP snapshot or log excerpt (about 15 min).
5. Retake the Compare screenshot once results are visible and check the panel background (about 20 min).

After these I'd expect Kiro 4.6 and Costume 4.4, so about **4.3 overall**.
## Judge C: technical quality, correctness, security, tests

I'm scoring PostMortem 2.0 at **4.2 overall**. The full suite passes (**1266 passed in 226.66 s**, matching your last run), and the review is in `docs/reviews/round3/judge-C.md`. I read only screenshot 05 from `docs/reviews/round3/screens/`, sent no requests to the local server, and ran my own checks in-process with `TestClient(create_app())`.

**Scores** (rubric reconstructed; weights are my guess: 20/30/20/30)

| Criterion | Score | Reason |
|---|---|---|
| Potential value | 3.8 | The pip dry-run plus exact diff is useful, but only `requirements.txt` is read and the built-in plans exist only for the demo. |
| Implementation of Kiro | 4.5 | Full spec, seven steering files, three hook files, Playwright MCP, and property tests P1-P17. |
| Quality and creativity | 4.2 | The honesty rules are enforced by model validators and the inconclusive verdict, not just by wording. |
| Costume Contest | 4.1 | The costume encodes data, but the after-surgery overlay shows old status next to new versions. |
| **Overall** | **4.2** | Weighted 4.18. |

**Top bugs (each checked in the code):**
- **B1, High:** a conflict whose *requirer* is at an assumed version is shown as definite.
  - `detect_conflicts` (`app/graph.py:303-309`) sets `assumed` only from the required package.
  - The drawer (`drawer.js:235-238`) and the report (`report.py:409`) read only that flag.
  - Example: unpinned `flask` plus `werkzeug==0.14.1` gives a torn artery with no "pip may pick another" caveat, though pip would pick an older Flask and pass.
- **B2, Medium:** during the after-surgery overlay, changed organs keep their old conflict and finding text.
  - Screenshot 05 shows "certifi 2018.4.16 → 2026.11.20 Vulnerable: HIGH" and "requests 2.19.0 → 2.34.2 ✕ Conflict + findings: HIGH", while Plan C leaves 0 known findings.
  - The banner explains this, but a cropped screenshot or video frame would not. The response already contains the after-surgery OSV data.
  - Code: `visual.py:596-602`, `graph.js:784-789`.
- **B3, Low, reproduced:** a deeply nested JSON body returns 500 on `POST /api/patients` and on `/operations` (8000 `[` fits under the 8 KB cap).
  - `json.loads` errors are caught only as `ValueError`, and the error raised is a `RecursionError`.
  - The 500 response has no Content-Security-Policy, which contradicts the README's "every response carries" claim.
- **B4, Low:** `docs/DEVPOST.md` lines 45 and 69 say 1240 tests; the suite has 1266.
- **After the hackathon:**
  - **B5 (likely):** memory peak from up to 10 parallel 64 MiB wheel downloads per analysis, two analyses at once, on a 512 MB instance.
  - **B6:** `/suggest` and `/versions` have no per-address limit.
  - **B7:** the pip subprocess has no memory or CPU limit.

**Claims to correct:** "every response carries CSP" (false for the 500), "never a value the client sets" for `X-Forwarded-For` (holds only with exactly one proxy in front, which I could not verify for Render), "every claim on screen links to its evidence" (B1, B2), and the 1240 count. "Text is set only through `textContent`" checks out.

**Top 5 actions, by risk reduction per hour:**
1. Catch `RecursionError` in both `json.loads` calls and add two tests (about 20 min).
2. Fix the test count and soften the CSP and `X-Forwarded-For` wording (about 15 min).
3. Set the `assumed` flag from the requirer too, update the drawer and report wording, and add a test (1-1.5 h).
4. Show the after-surgery OSV status for changed organs during the overlay, in both `visual.py` and `visual.js` (1.5-2 h).
5. Add a semaphore around full wheel downloads and a rate limit on `/suggest` (about 45 min).

**Estimated score after these:** about 4.3 overall, with Costume rising from 4.1 to 4.4 and Quality from 4.2 to 4.3.
## Judge D: Costume Contest UI, usability, copy, accessibility

I've written the report to `docs/reviews/round3/judge-D.md`. My overall score is **4.0**. I couldn't judge the finished three-way comparison: `04-compare-a-b-c.png` shows the run still in progress ("In surgery: pip rehearses 10 operations…"), with no plan results visible.

| Criterion | Score |
|---|---|
| Potential value | 3.8 |
| Implementation of Kiro | 4.0 (the spec, steering, hooks and MCP setup are solid; `KIRO_LOG.md` is only 45 lines) |
| Quality and creativity of the idea | 4.2 |
| Costume Contest UI | 3.9 |
| **Overall** (UI 40 %, idea 25 %, value 20 %, Kiro 15 %) | **4.0** |

**Top 5 actions by score impact per hour:**
1. **Fix the mobile after-surgery banner (15 min).** At 390 px the text drops to one word per line and the button sits on top of it (`06-mobile-390.png`). The cause is the two-column grid in `app.css:485, 499, 512`; use one column below 600 px.
2. **Say what the colours mean in the folded legend, and fold the legend on the landing page too (15 min).** Green means "vulnerable", but the folded legend never says so (`index.html` ~line 165). Seven of 11 organs glow green, so at first glance the patient looks healthy.
3. **Stop the after-surgery overlay contradicting itself (1–1.5 h).** After Plan C the banner says "1 torn artery closed". Yet the changed organs still show their old status: red Conflict diamonds on requests and urllib3, "Vulnerable: HIGH" on flask 3.1.3, "Unknown" on markupsafe 3.0.4, and the old edges (`05-after-plan-c.png`). The cause is `afterLabel` in `graph.js:716-722`, which appends the new version but keeps the old status line.
4. **Show Compare progress and use the empty theatre width (about 1 h).** Each plan's result appears only after all three plans finish (`theatre.js:600-607`), next to an empty right two-thirds of the screen. Showing each result as it finishes, with "Plan 3 of 3", would stop it looking stalled.
5. **Polish the copy (40 min).** Show timestamps as "2026-12-03 07:15 UTC". Name the target platform once instead of three times. Label the lone button "Report (JSON)". Make the header's "5 Vulnerable" agree with the summary's "7 organs with known OSV findings".

After these five, I'd expect about 4.4 for the UI and about **4.2** overall.

The main strengths are the heart monitor that changes with the patient's state, the labelled conflict edge, and the evidence drawer with its sources and alias-merged OSV counts. Accessibility is built in: the colours pass 4.5:1 contrast, reduced motion is respected, the organ list works by keyboard, and the drawer becomes a proper modal below 900 px (`drawer.js:79-84, 340-378`).

For the demo video I'd use three moments: summoning the patient, the evidence drawer on requests 2.19.0, and the "survives" result after action 3 is done. For the README hero image, use a crop of `02-patient.png`.