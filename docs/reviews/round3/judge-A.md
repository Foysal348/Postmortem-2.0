# Round 3 - Judge A: potential value and submission readiness

Judged on 3 Dec 2026 against the uncommitted working tree (83 changed or untracked paths, HEAD `3f99a61`), the local server at http://127.0.0.1:8000, and the organiser's screenshots in `docs/reviews/round3/screens/`. I read nothing else under `docs/reviews/`.

The rubric is reconstructed, because the official rules page could not be read. The four criteria come from the brief. The weights are my guess: a Costume Contest entry is probably judged with extra weight on the costume, and potential value is the criterion I was asked to focus on.

## Scores

| Criterion | Score | Weight (guess) | Reasoning |
|---|---|---|---|
| 1. Potential value | 3.5 | 30 % | The problem is real, and rehearsing a pip dry-run with a line diff and before/after OSV counts does something pip-audit, pipdeptree and Dependabot do not. Only `requirements.txt` is read, Compare exists only for the demo patient, and on a realistic manifest I got a conflict reported as definite that comes from PostMortem's own assumed version. |
| 2. Implementation of Kiro | 4.3 | 25 % | This is the strongest part of the entry. The spec has EARS ids (R1-R11) that the tests cite, there are seven steering files with a credible story behind `apis.md`, four hooks, the Playwright MCP, Hypothesis tests for P1-P17, and KIRO_LOG answers the write-up questions. KIRO_LOG itself admits that no hook run inside the IDE has been captured. |
| 3. Quality and creativity of the idea | 4.0 | 20 % | The autopsy metaphor maps cleanly onto the data (organ, artery, fog, verdict), and the honesty rules ("constraint pass", "inconclusive") set it apart. The building blocks (pip dry-run, OSV) are standard. |
| 4. Costume Contest | 4.0 | 25 % | The slab and graph (screen 02) encode status, severity and uncertainty, and every label names the severity in text. The after-surgery overlay (screen 05) contradicts the verdict, and the operating theatre is mostly plain text on black. |
| **Overall** | **3.9** | | Weighted 3.93. A missing video would make the entry ineligible, whatever this score. |

## Strengths (with evidence)

- **The demo flow holds up end to end.** In `docs/screenshots/compare-a-b-c.png`, all three plans survive. Each card shows "Constraints satisfied - runtime not tested", the exact changed lines (3, 3 and 10), the per-package OSV counts (45 before, then 44, 44 and 0 after) and the resolved versions. The line "Closing the conflict is not the same as healing the patient" is the best single piece of copy for judges.
- **Evidence is real and visible.** The report for my own upload gives a source, URL and UTC fetch time for every organ, and an "Assumed" column (`report.md`, organs table). The flask 0.12.2 case (empty `requires_dist`, METADATA read from the wheel) shows a concrete edge case that other tools miss.
- **Unknown is never green, and this is enforced.** My 5-line manifest produced 22 "unpinned-ok" organs and 0 "healthy" ones. The report explains why: "Never counted as healthy; pip may pick another version."
- **The public deployment is hardened.** The local server sends a strict CSP (`default-src 'self'; script-src 'self'`, `frame-ancestors 'none'`, a hash for the one inline style) and `Referrer-Policy: no-referrer`. The README Security section matches the code and the headers I saw.
- **The docs are honest.** `fog-baseline.md` reports that the 10 s target for a 30-line unpinned manifest is met "only some of the time" and gives up to 25 s on a slow connection. The README Limitations section says the resolver "is a subprocess, not a sandbox". DEVPOST explains the Claude co-author trailer, and the count of 15 commits matches `git log`.
- **The self-autopsy is a good Kiro story.** PostMortem found starlette 0.41.3 and jinja2 3.1.5 in its own lock file. After the upgrade, `docs/self-autopsy.md` (3 Dec 04:15 UTC) shows 0 findings in 45 packages.
- **Submission basics are in place.** The repo https://github.com/Foysal348/Postmortem-2.0 answers 200, the live `/api` answers 200, the licence is MIT, `.kiro/` is not gitignored, and DEVPOST.md is ready to paste.

## Weaknesses and problems

### Must fix before 4 Dec

**W1. No video (High, confirmed).** README line 13 and DEVPOST line 7 both say "link added at submission". Devpost requires a demo video under 3 minutes. `docs/VIDEO_SCRIPT.md` is a good 2:50 plan. *Fix:* record it from the script on the warmed live URL after the push, upload it to YouTube, and put the link in README, DEVPOST and the Devpost form. *Effort:* 3-4 h including the edit.

**W2. Much of what README and DEVPOST describe is not on GitHub or on the live site yet (High, confirmed).** `git status` lists these as untracked:
- `docs/screenshots/`, which holds the README hero image and all three screenshot links;
- `.kiro/settings/` (the `mcp.json` the README cites as MCP evidence), `.kiro/hooks/spec-task-tests.json` and `.kiro/steering/live-smoke.md`;
- `docs/DEVPOST.md` and `docs/VIDEO_SCRIPT.md`;
- `docs/reviews/round2/`, which both README and VIDEO_SCRIPT link to;
- 13 test files.

The Render demo still runs `3f99a61`, so Plan C, the after-surgery overlay and the "inconclusive" verdict are described in the README but are not live. A judge who opens GitHub today sees a broken hero image and dead links to the Kiro evidence. *Fix:* commit everything, push, wait for the Render deploy, then run `/live-smoke` against the live URL and check Compare A, B and C and the overlay there. Click every README link on github.com. *Effort:* 45 min.

**W3. The after-surgery overlay contradicts the verdict (Medium-High, confirmed in screen 05).** After Plan C, the overlay shows `urllib3 1.24.1 → 2.8.0` and the artery "closed (simulation)". The same node still says "✕ Conflict + findings: HIGH" with a red diamond, and every changed organ still says "Vulnerable: HIGH". Meanwhile the Plan C card says 0 known OSV findings remain. The banner does explain that "status lines and findings still describe the uploaded patient", but the picture says the opposite of the verdict. This is exactly the frame a judge screenshots, and it weakens criterion 4 ("makes the app more useful") and principle 4. *Fix (copy and CSS only, within the spirit of the freeze):* while the overlay is on, label status lines "before: ..." and fade the old conflict and infection styling on organs whose version changes. The cleaner fix is to show the after-state OSV count per organ, which the operations result already has (`werkzeug: 12 → 0`). *Effort:* 1-2 h for the label and fade, 3-4 h for after-state statuses.

**W4. A conflict that comes from an assumed requirer is reported as definite (Medium, confirmed).** I uploaded `django==3.2.0 / requests>=2.20 / numpy==1.21.0 / pandas / celery==5.2.0`. PostMortem assumed `pandas 2.3.2` (newest, no specifier) and reported the torn artery `pandas → numpy >=1.26.0, pinned 1.21.0` with `"assumed": false`. The report's Assumed column for that conflict says "no". pip would pick an older pandas that accepts numpy 1.21, so this conflict exists only because of PostMortem's own assumption. The cause is in `app/graph.py` lines 303-308: `assumed` is set only when the *target* is assumed, never when the *requirer* is. An unpinned pandas next to a pinned numpy is a very common legacy manifest, and this is the first thing a judge who uploads their own file may see. It breaks "evidence over assumptions". *Fix:* set `assumed=True` when either end is assumed, and give it the assumed wording in the drawer and the report ("on an assumed version of pandas, pip may pick another"). Add a unit test with an assumed requirer. *Effort:* 1 h.

**W5. Out-of-date numbers and status text in the docs (Low, confirmed).** README line 37 and DEVPOST lines 45 and 69 say 1240 tests, but the organiser's run today shows 1266 passed. KIRO_LOG line 32 says "(uncommitted at time of writing)". *Fix:* change the test count to 1266 everywhere and put the commit hash into KIRO_LOG after the push. *Effort:* 10 min.

### Nice to have

**N1. Suggest a cure follows the assumed conflict into a big jump (Medium, confirmed).** For the manifest in W4, Suggest a cure proposes only `numpy==2.2.6`, "Highest release that every requirer allows (>=1.26.0, from pandas)". That is a major-version jump driven by a version the user never chose. The smaller edit, pinning pandas to a release that accepts numpy 1.21, is not offered. It is labelled "a suggestion ... not a verdict", which is honest but still unhelpful. *Fix:* when the requirer is assumed, offer "pin the requirer" as well, or first. *Effort:* 2 h.

**N2. "No wheel for the target" is only detected when a release has no wheel at all (Medium, likely).** numpy 1.21.0 ships wheels only for cp37 to cp39. Its metadata came from `numpy-1.21.0-cp37-cp37m-win32.whl.metadata`, the organ shows as a plain conflict, and Suggest a cure added no note about the missing wheel. A binary-only pip run for cp312 would fail on it. I did not run Operate to confirm this, to stay within the request budget. *Fix:* flag pinned roots with no target wheel in Diagnose, using the Simple API data that versions.py already reads. *Effort:* 2-3 h.

**N3. Compare is demo-only, and real users get one-operation suggestions (Medium, confirmed by README Limitations).** For criterion 1 this is the biggest gap in value. A user's own patient never gets an A/B/C comparison. *Fix (after the hackathon):* generate 2-3 candidate plans from Suggest a cure (minimal pins against "modernise"), run them through the existing compare, and add one sentence to DEVPOST's "What's next". *Effort:* 1-2 days.

**N4. A transient PyPI failure surfaces as a 502 (Low, observed by the organiser).** `GET /versions/click` failed once and returned 200 a minute later. *Fix:* retry the Simple API fetch once with backoff before failing, and check that the UI shows a friendly message. *Effort:* 30 min.

**N5. Small inconsistencies in evidence labels and formats (Low, confirmed in report.md).**
- Release lists fetched from `https://pypi.org/simple/...` are labelled `pypi-json`.
- An assumed version with no specifier reads "newest allowed by any version".
- `fetched_at` appears both as `...Z` and as `...+00:00`.

*Fix:* add a `pypi-simple` evidence source or say "PyPI Simple API" in the label, word the no-specifier case as "newest release, no specifier", and use one ISO format. *Effort:* 1 h.

**N6. Theatre layout and repeated text (Low, confirmed in screens 04 and compare-a-b-c.png).** While Compare runs, about 60 % of the 1012 px theatre is empty. The comparison sentence appears twice, once under the plan list and once above the cards. The theatre also has the least costume of any screen. *Fix:* keep one comparison line, show placeholder plan cards ("on the table...") while pip runs, and give the verdict cards the same slab framing as the graph. *Effort:* 1-2 h.

**N7. No proof of a hook running inside the IDE (Low-Medium for criterion 2, confirmed).** KIRO_LOG says: "No run of a hook inside the Kiro IDE has been captured as evidence yet." *Fix:* save a file under `app/`, screenshot the hook output in Kiro, add it to `docs/screenshots/` and link it from KIRO_LOG, and show it for 3 s in the video. *Effort:* 20 min.

**N8. Cold analysis time for a judge's own file (Low, confirmed).** My 5-line manifest took 13.7 s cold on the local server. On Render free, with `ANALYSIS_CONCURRENCY = 2` and a 15 s wait for a slot, a judge's first upload may feel slow or get a 429. The loading screen helps. *Fix:* nothing in code. Say "the first analysis of a new file takes 10-20 s" next to the dropzone, or in README. *Effort:* 10 min.

## Top 5 actions, ordered by score impact per hour

1. **Commit, push, check the deploy, warm the site (W2), 45 min.** This is required for eligibility and fixes the broken GitHub README. Run `/live-smoke` on the live URL afterwards.
2. **Fix the doc numbers and capture a hook run in the IDE (W5, N7), 30 min.** This removes the one gap the project itself admits for criterion 2 and makes the numbers consistent.
3. **Mark conflicts with an assumed requirer as assumed (W4), 1 h.** This removes a false torn artery on common real manifests, which is the first impression for a judge who uploads their own file.
4. **Make the after-surgery overlay agree with the verdict (W3), 1-2 h.** Prefix status lines with "before:" and fade the old conflict and infection styling on organs whose version changes. This improves the most screenshot-worthy frame.
5. **Record and upload the video (W1), 3-4 h.** It is mandatory, but it ranks last per hour because it takes the longest. Record it after actions 1-4 so it shows the fixed overlay on the live site.

**Estimated score after these actions:** potential value 3.7, Kiro 4.5, idea 4.0, costume 4.2, for an overall of about **4.1** with the same weights. Without action 5 the entry is not eligible.
