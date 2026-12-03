# Round 2: the judges' returned summaries, verbatim

Each judge (a Kiro `semantic_reviewer` sub-agent, run independently on 2 Dec 2026) wrote its full report to its own file: [judge-A.md](judge-A.md), [judge-B.md](judge-B.md), [judge-C.md](judge-C.md), [judge-D.md](judge-D.md). Below is the summary each one returned to the orchestrator when it finished, copied without edits. Screenshots the judges used: [screens/](screens/) (taken with the Playwright MCP from the live site).

## Judge A: potential value and submission readiness

I've written the report to `docs/reviews/round2/judge-A.md`. My overall score is **3.9 / 5**, and I estimate about 4.1 after the top 5 actions.

**What I couldn't check:**
- **Live site:** the tool sandbox blocked my HTTP requests to it. Live behaviour in the report comes from your browser observations and the five screenshots.
- **Rubric:** it is my reconstruction from last year's Kiroween criteria, and the report says so.
- **Weights:** value 25 %, Kiro 25 %, idea 20 %, costume 30 %.

| Criterion | Score | Reason |
|---|---|---|
| Potential value | 3.5 | A real problem, and every claim shows its source. But in Compare A vs B both plans survive, change 3 lines and go from 45 to 44 OSV findings, so the user gets no basis for choosing one. |
| Implementation of Kiro | 4.3 | Strong spec, steering (the `apis.md` story), two hooks and property tests that caught real bugs. KIRO_LOG and the README contain stale and now-false statements. |
| Quality and creativity of the idea | 4.0 | "Rehearse the surgery before you operate" is distinct, and the honesty wording is unusually careful. |
| Costume Contest | 3.8 | The costume encodes data, but the first screen is heavy on text and the organs are plain shapes. |
| **Overall** | **3.9** | |

**Problems found:**
- **Red test suite:** I ran `python -m uv run pytest` and got 1 failed, 1094 passed. The P7 property test fails every run. On a manifest with duplicate lines, `compute_diff` (`app/surgery/operations.py:230-245`) shows lines as removed that the operation never touched. The validator only flags duplicates and still creates the patient, so a real upload can reach this.
- **README first impression:** the hero image `docs/screenshots/autopsy-table.png` (README:9) does not exist, and the video line (README:13) is still a placeholder.
- **Stale Kiro docs:**
  - KIRO_LOG:38 says task 15 (report export) is not built, but it shipped.
  - The README says R1-R9 and 15 tasks; the spec has R1-R10 and 17 tasks.
  - Both files say MCP was not used, while `.kiro/settings/mcp.json` (Playwright) is in use.
  - KIRO_LOG is missing the last three commits.
- **Plan copy contradicts the result:** `plans.py` says the comparison shows that fewest edits and fewest findings are separate goals, but the screen shows them tied. Plan A also fixes the conflict by downgrading urllib3.
- **Not on GitHub yet:** the README/Dockerfile changes and `mcp.json` are uncommitted. `render.yaml:1` still says "not yet deployed".
- **App's own dependencies:** its self-autopsy reports starlette 0.41.3 with 7 findings (worst HIGH). I listed this as nice-to-have.

**Top 5 actions before submission, by score impact per hour:**
1. **GitHub first impression (0.5 h):** put real screenshots in `docs/screenshots/` and the README, commit the pending changes, ignore `.playwright-mcp/`, fix `render.yaml:1`, and set an uptime ping on the Render URL for the judging window.
2. **Accurate Kiro story (1 h):** update KIRO_LOG and the README (task 15, R10, the missing commits, 1095 tests, Playwright MCP).
3. **Green tests (1-2 h):** build the diff from the lines the operation actually changed, and keep the counterexample as a regression test.
4. **Make Compare show a decision (0.3 h copy, or 1.5-2 h):** at minimum, correct the plan copy. Better, add a Plan C that modernises requests/urllib3, which R7.5 allows. Plan C is close to a new feature, so ship it only after a live pip dry-run confirms it.
5. **Video and Devpost write-up (4-5 h):** mandatory. The report has a 2:50 outline with timings; reuse KIRO_LOG for "How we built it". It sits at 5 only because of its cost. Without it, the entry is likely not judged at all.

## Judge B: implementation of Kiro

I've overwritten the stub at `docs/reviews/round2/judge-B.md` with the full report. My overall score is **3.9 / 5** (equal weights), and about 4.15 if the five actions below are done. I reconstructed the rubric from the Kiroween 2025 criteria plus the category criterion, because I couldn't check the 2026 rules. That is a guess, and the report says so.

| Criterion | Score | Reason |
|---|---|---|
| Potential value | 3.8 | Real problem and a working live demo; limited to `requirements.txt` and one fixed target platform. |
| Implementation of Kiro | 3.9 | Real spec (R1-R10, 17 tasks) that the tests cite, 6 steering files, 2 hooks in the current v1 format, 13 Hypothesis files, reviewer sub-agents. Held back by a write-up that contradicts the repo. |
| Idea quality and creativity | 4.0 | "Surgery before you change it", with Unknown never shown as healthy and an honesty line on every verdict. |
| Costume Contest | 4.0 | Judged from the screenshots only: the visuals encode data, but the legend is wordy and there's no video. |

**What the checks found:**
- **Stale write-up:**
  - `docs/KIRO_LOG.md` and `README.md` still say "MCP not used", "Task 15 not built" and "screenshots not taken yet". They list the properties as P1-P8 and P11-P13 (P15-P17 now exist), and the README still says R1-R9, P1-P14 and 15 tasks.
  - The log has no rows for `5afc82a`, `9682cb9`, `397a2b9`, `a671889`, `3f99a61`, the Hugging Face removal or the Playwright MCP session.
  - It shows 945 tests; 1095 are collected now.
- **Commit trailer:** 15 of the 25 commits carry `Co-Authored-By: Claude Opus 5.5`, which the log never explains. I couldn't tell whether Kiro adds this trailer, so I flagged it as a credibility risk rather than an accusation.
- **Hook format and run:**
  - Both hook files match the v1 schema on kiro.dev.
  - The hook script for `app/report.py` ran 12 test files: 179 passed, exit 0, 24.6 s.
  - Nothing shows a hook firing inside Kiro, and the log admits the scripts were only run by hand.
  - The Kiro docs say these file-save hooks fire only on agent saves. Since `uv.lock` is rewritten by `uv`, not the agent, the self-autopsy hook will likely never fire on a lockfile change.
- **Traceability:** 5 of 5 sampled criteria have tests that cite them (R1.3, R2.11, R5.6, R7.1, R8.1). R7.5 (side-by-side compare) has none, and R10.6 (under 10 s cold) is cited but never timed.
- **Drift:**
  - `structure.md` and `tech.md` haven't changed since 23 and 26 Nov: new modules and the glibc 2.17 decision are missing.
  - `tasks.md` leaves 2.2, 2.3 and 2.6 unchecked although their tests exist.
  - `docs/self-autopsy.md` was hand-edited in `3f99a61` while still claiming to be generated output.
  - The README hero image `docs/screenshots/autopsy-table.png` doesn't exist.
- **Playwright MCP:** the use is real (page snapshots and a console log in `.playwright-mcp/`, plus the five screenshots). A judge won't count it while the docs deny it and `mcp.json` is uncommitted. A log row, committed config and screenshots in `docs/screenshots/` would make it count.
- **Unused features:** I don't recommend adding powers, custom agents or the CLI this late. The one cheap, honest addition is a `PostTaskExecution` hook, and only if one spec task is actually run with it.

**Top 5 actions, by score impact per hour:**
1. Make `KIRO_LOG.md` and `README.md` true: six new rows, six corrected statements, one sentence on the model and the trailer, and commit `mcp.json` (about 1 h).
2. Fix the broken README image using the round-2 screenshots and add the MCP log row (15 min).
3. Capture one hook firing in the Kiro IDE, change the hook descriptions to "when the agent saves", and re-run the self-autopsy (35 min).
4. Update `structure.md` and `tech.md`, tick the finished tasks, fix `requirements.md:17`, and add R7.5 citations to the theatre tests (40 min).
5. Record the demo video (2-3 h). Devpost probably requires one, and it's the only way judges see the costume's motion.

The report also has every issue with severity, evidence and effort, and a ~230-word "How we used Kiro" paragraph for Devpost. That paragraph is only accurate once actions 1-3 are done.

## Judge C: technical quality, correctness, security, tests

I've written my report to `docs/reviews/round2/judge-C.md`. The suite is red: 1 failed, 1094 passed in 99.6 s, and the failure is P7 (`tests/property/test_operations_p7.py`). I scored the project **4.05 overall**, about 4.2 after the five fixes below.

**Scores** (rubric reconstructed, equal weights):

| Criterion | Score |
|---|---|
| Potential value | 3.9 |
| Implementation of Kiro | 4.1 |
| Quality and creativity of the idea | 4.0 |
| Costume Contest | 4.2 |
| **Overall** | **4.05** |

**P7 failure:**
- **Root cause:** `compute_diff` (`app/surgery/operations.py:230-245`) re-derives the diff with `difflib.SequenceMatcher`. When a block of lines repeats, it can align on the wrong copy. In the counterexample, `remove_pin urllib3` correctly deletes only line 3, but the diff reports untouched Flask and requests lines as removed and re-added.
- **Real users can hit it:** the validator treats a duplicate name as a per-line error only (`validate.py:158`), so the patient is still created with the full text (`main.py:621-646`).
- **Flaky or not:** the P7 file alone failed 3 of 3 runs, but only because the stored Hypothesis database replays the counterexample. Three fresh-seed runs without the database all passed. The bug is deterministic; the test that finds it is intermittent, so a clean CI run will usually pass.
- **Fix:** record each edited line's original index while applying operations, then build the diff from that instead of difflib (about 1.5 h). A 15-minute stopgap is to strip the common prefix and suffix first.

**Top bugs:**
- **B2, High:** the per-IP limit on `/operations` can be bypassed. Render starts uvicorn with `--forwarded-allow-ips "*"`, and uvicorn 0.34 then trusts the leftmost `X-Forwarded-For` entry, which the client controls. I confirmed it live: the same header got 422 six times, then 429; a new header value got 422 again. The README's "6 per minute per IP" claim is false.
- **B3, Medium:** a resolver timeout or PyPI outage is reported as "The patient dies on the table / Constraints not satisfied" (`main.py:794`, `main.py:897`). The worker also adds a false "it is sdist-only" hint, and the result is cached for an hour (`worker.py:174`, `worker.py:286-289`). This breaks principles 1 and 2.
- **B4, Medium:** `set_pin` on a package listed twice always returns 422, because refusals are compared by line text (`operations.py:205-223`).
- **B5, Medium:** uploading and analysing patients has no rate or concurrency limit. One cold unpinned patient decoded about 46 MB of release lists in the project's own measurements, so a handful of concurrent uploads could exhaust a Render free instance. This one is "likely"; I did not load-test it.
- **B6, Low:** README problems. The hero screenshot is missing, the video is a placeholder, it says "P1-P14" and "15 tasks" (there are 17 tasks and properties up to P17), and it describes P7 as a fixed success while P7 is red.

The report also covers lower-priority issues for after the hackathon, a list of claims with corrected wording, and strengths with file:line evidence. The security-sensitive code is mostly sound: the pip argument list is built in code, the front end never uses `innerHTML`, and Unknown is never shown as healthy.

**Top 5 actions, in order of risk reduced per hour:**
1. Key the rate limit on the proxy-appended `X-Forwarded-For` hop and add a global cap on resolver runs (45 min).
2. Fix `compute_diff` and add the P7 counterexample as a regression test (1.5 h, or the 15-minute stopgap first).
3. Fix `set_pin` on duplicated packages (20 min).
4. Add an "inconclusive" resolver outcome that is never cached, and reword the hint (1 h).
5. Add an analysis semaphore and an upload limit, and fix the README items (1.5 h).

Limits of my check: I used 9 live requests, and none started a pip run. I did not load-test B5, did not confirm which `X-Forwarded-For` hop Render appends, and did not read `KIRO_LOG.md` in depth. My scratch script `judgeC_p7.py` is in the temp folder, outside the repo.

## Judge D: Costume Contest UI, usability, copy, accessibility

I've written the report to `docs/reviews/round2/judge-D.md`. It's based on the five screenshots and a read of the front-end code; I didn't run a browser, and I couldn't check the exact Costume Contest wording.

**Scores** (weights: Costume UI 40%, the other three 20% each)

| Criterion | Score | Reason |
|---|---|---|
| Potential value | 3.8 | Real problem, but the demo cure only takes OSV findings from 45 to 44. |
| Implementation of Kiro | 4.0 | Spec with R-ids cited by tests, `apis.md` steering, two hooks, property tests that found real bugs. `KIRO_LOG.md` is partly stale. |
| Idea quality and creativity | 4.1 | The autopsy/surgery theme matches Diagnose / Operate / Compare closely. |
| Costume Contest UI | 3.7 | Consistent gothic look, with every visual driven by one table in `app/visual.py`, but the hierarchy, the journey and the copy lose points. |
| **Overall** | **3.8** | |

**Main problems found:**
- **Green halos out-shout the conflicts (High).** In `02-patient`, 9 of 11 organs glow green. The two conflict organs also get a green halo, because `.has-findings` overrides the red glow (`graph.js:249-267`).
- **Severity can't be seen in a still frame (High).** Labels and the organ list say only "Vulnerable"; severity is shown only by breathing speed. That makes the legend's reduced-motion claim (`index.html:167`) false for moderate vs low.
- **No next step after Summon (Medium).** The operating theatre is below the fold with nothing pointing to it. The conflict drawer tells users to click Force remove, which doesn't fix anything.
- **Verdict copy (Medium).** "The patient survives" sits above 44 remaining OSV findings, and Compare never says how Plan A and B differ. A raw note ("set_pin … changed 1 line(s)") leaks through, and the report button appears only under Plan B.
- **Layout (Medium).** The legend is open by default and squeezes the graph to about 670 px of 1440. The bottom node (markupsafe) is cut off because of the graph height in `app.css:321`.
- **Small fixes (Low):** a "0 Unpinned, assumed OK" chip shown at zero (`app.js:147-161`), the favicon 404, long or contradictory legend copy (`visual.py:113-115`), evidence placed below the action buttons in the drawer, and a generic accessible name on the graph.

**Top 5 actions, by score impact per hour** (about 3.75 h total, all polish or bugfix, no new features):
1. Give infected conflicts back their red glow and soften the halos on non-urgent vulnerable organs (30 min).
2. Show the worst severity in node labels and the organ list (45 min).
3. Collapse the legend after the patient loads, fit the graph to the viewport, hide zero chips and add an inline favicon (30 min).
4. Add a call to action under the graph, point the conflict drawer to Set pin and the theatre, and put evidence before the buttons (1 h).
5. Make the verdict say "44 known OSV findings remain", add a one-line A vs B difference, reword the raw notes and label the report button (1 h).

**Estimated score after these:** about 4.1 overall, with Costume UI at about 4.2.

For the demo video, the three best moments are the summon (heart monitor switches to "Arrhythmia" and the red artery appears), Force remove on urllib3, and Compare A vs B. `03-drawer-requests.png` is the best existing README hero image. A better one is worth taking after fixes 1 and 3: legend collapsed, full header visible, and the drawer scrolled to the torn-artery evidence.