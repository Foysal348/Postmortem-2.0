# Round 2 review summary: four independent judges

Date: 2 Dec 2026 (feature freeze). This file is the orchestrator's synthesis. The judges' own words are unedited in [judge-A.md](judge-A.md), [judge-B.md](judge-B.md), [judge-C.md](judge-C.md), [judge-D.md](judge-D.md) and [agent-summaries.md](agent-summaries.md).

How it was run:
- Four Kiro `semantic_reviewer` sub-agents, each with its own focus, told not to read `docs/reviews/` (each other's reports or round 1).
- Each judge got the same five screenshots in [screens/](screens/). They were taken from the live Render site with Chrome through the Playwright MCP: landing, patient, the drawer for requests, Compare A vs B, and a 390 px phone width.
- The rubric is reconstructed (the official rules page was not readable), and each judge chose its own weights.
- Judges A and C ran the full test suite. Judge C also sent 9 requests to the live site.

## Scores (1-5)

| Criterion | A (value, readiness) | B (Kiro) | C (technical) | D (costume UI) | Mean |
|---|---|---|---|---|---|
| Potential value | 3.5 | 3.8 | 3.9 | 3.8 | 3.75 |
| Implementation of Kiro | 4.3 | 3.9 | 4.1 | 4.0 | 4.08 |
| Quality / creativity of the idea | 4.0 | 4.0 | 4.0 | 4.1 | 4.03 |
| Costume Contest UI | 3.8 | 4.0 | 4.2 | 3.7 | 3.93 |
| Overall | 3.9 | 3.9 | 4.05 | 3.8 | ~3.9 |
| Estimated after their top 5 actions | 4.1 | 4.15 | 4.2 | 4.1 | ~4.1 |

Round 1 (30 Nov, three judges): overall mean about 3.5.

## Where they agree

1. **The write-up no longer matches the repo (A, B, C, D).** KIRO_LOG and the README still say "MCP not used", "task 15 not built", R1-R9, 15 tasks, P1-P14 and 945 tests. The log has no rows for the last five commits.
2. **The README hero image is missing and the video is a placeholder (A, B, C).**
3. **P7 is red (A, C).** The suite shows 1 failed and 1094 passed. `compute_diff` uses difflib, which can align on the wrong copy when lines repeat. Duplicate lines can reach a patient, because a duplicate is only a per-line error.
4. **Compare A vs B gives no basis for a choice (A, D).** Both plans survive, both change 3 lines and both end at 44 findings, and the copy in `plans.py` claims a difference the screen does not show.

## Bugs found (Judge C unless noted)

| Severity | Problem | Fix | Effort |
|---|---|---|---|
| High | Rate limit bypass: with `--forwarded-allow-ips "*"`, uvicorn trusts the client-controlled leftmost `X-Forwarded-For`. Confirmed live. The README's "6 per minute per IP" is false. | Key the limit on the hop Render appends, and add a global cap on resolver runs | 45 min |
| High | P7: wrong diff on manifests with repeated lines (A, C) | Track each edited line's original index; build the diff from that | 1.5 h (15 min stopgap) |
| Medium | A resolver timeout or PyPI outage is shown as "dies on the table", gets a false "sdist-only" hint, and is cached for 1 h (breaks principles 1 and 2) | An "inconclusive" outcome that is never cached | 1 h |
| Medium | `set_pin` on a package listed twice always returns 422 | Compare refusals by line index, not text | 20 min |
| Medium | No limit on concurrent uploads and analyses (each cold unpinned patient decodes about 46 MB) | Analysis semaphore and an upload rate limit | 1 h |
| High (D) | Green halos out-shout the conflicts: `.has-findings` overrides the red glow on infected conflicts | Restore the red glow; soften non-urgent halos | 30 min |
| High (D) | Severity is invisible in a still frame (shown only by breathing speed), so the reduced-motion claim is false for moderate vs low | Show the worst severity in labels and the organ list | 45 min |

## UI polish (Judge D)

- **Space and clutter:** collapse the legend after a patient loads, so the graph gets more than about 670 px. Fit the graph so markupsafe is not cut off. Hide zero-count chips, and add a favicon.
- **Next step:** add a call to action under the graph. Point the conflict drawer to Set pin and the theatre, not Force remove. Show evidence before the buttons in the drawer.
- **Verdict copy:** say "44 known OSV findings remain". Add a one-line difference between A and B, reword the raw notes, and label the report button.

## Kiro evidence (Judge B)

- **Hooks:** both match the current v1 format, and the related-tests hook ran 12 files (179 passed, 24.6 s). There is no proof of either hook firing inside Kiro. File-save hooks fire on agent saves only, so the `uv.lock` trigger will likely never fire.
- **Playwright MCP:** the use is real, but it counts only once `mcp.json` is committed and the log and README stop denying MCP.
- **Spec drift:** `structure.md` and `tech.md` are out of date, and tasks 2.2, 2.3 and 2.6 are unchecked although their tests exist. `self-autopsy.md` was hand-edited. R7.5 has no test that cites it.
- **Commit trailer:** 15 commits carry a `Co-Authored-By: Claude Opus 5.5` trailer that the log never explains. Judge B flags it as a credibility risk, not an accusation.

## Merged plan before 4 Dec (freeze: bug fixes, docs and copy only)

1. **Fix the three bugs that break claims or principles:** the rate-limit bypass, P7 `compute_diff`, and the inconclusive resolver outcome. Also fix `set_pin` on duplicates. About 3.5 h.
2. **Make the docs true:** update KIRO_LOG and the README, commit `mcp.json`, add a gitignore entry for `.playwright-mcp/`, add the hero screenshot, and fix the first line of `render.yaml`. About 1.5 h.
3. **Costume fixes:** restore the red conflict glow, show severity in text, collapse the legend, hide zero chips, add the call to action and fix the verdict copy. About 3 h.
4. **Video under 3 minutes and the Devpost write-up.** Judge A has a timed outline and Judge B a draft Kiro paragraph. About 4-5 h.

After the hackathon: a Plan C that modernises requests/urllib3 (A; close to a new feature), the starlette upgrade the self-autopsy flagged, and a load test for concurrent analyses.