# Round 2: every issue found, deduplicated and prioritised

Date: 2 Dec 2026 (feature freeze). Sources: the four independent judges ([judge-A.md](judge-A.md), [judge-B.md](judge-B.md), [judge-C.md](judge-C.md), [judge-D.md](judge-D.md)) and the orchestrator's own checks ("K"). Source codes point into each report: A-W3 = judge A weakness 3, A-N1 = nice-to-have 1, B-4 = judge B problem 4, B-n = a nice-to-have, C-B2 = judge C bug 2, C-A1 = after-hackathon item 1, D-6 = judge D problem 6, D-a = after-hackathon. An issue raised by several judges appears once. Status: all open.

## Counts

- Raw items in the four reports: 56 (A 15, B 13, C 12, D 16). Extra items from the orchestrator: 8.
- **Unique issues after merging duplicates: 47.** Code bugs among them: 9 (P0-01 to P0-05, P1-01, P1-07, P3-01, P3-03).

| Priority | Meaning | Items |
|---|---|---|
| P0 | A claim is false, a principle is broken, or the submission is blocked | 11 |
| P1 | Should be fixed before 4 Dec; costs points | 14 |
| P2 | Small polish, minutes each; allowed in the freeze | 13 |
| P3 | After the hackathon | 9 |

## P0

| # | Issue | Sev. | Source | Fix | Effort |
|---|---|---|---|---|---|
| P0-01 | Rate limit bypass: `--forwarded-allow-ips "*"` trusts the client's leftmost `X-Forwarded-For`; README "6 per minute per IP" is false (confirmed live) | High | C-B2 | Key on the hop Render appends; global cap on resolver runs | 45 min |
| P0-02 | P7 red: `compute_diff` (difflib) marks untouched lines as changed when lines repeat; duplicates reach a patient | High | A-W3, C-B1 | Build the diff from each line's original index; keep the counterexample as a regression test | 1.5 h |
| P0-03 | Resolver timeout or PyPI outage shown as "dies on the table", with a false "sdist-only" hint, cached 1 h (principles 1, 2) | Medium | C-B3 | "Inconclusive" outcome, never cached | 1 h |
| P0-04 | `set_pin` on a package listed twice always returns 422 | Medium | C-B4 | Compare duplicate refusals by name, not line text | 20 min |
| P0-05 | No limit on concurrent uploads/analyses (one cold unpinned patient decodes ~46 MB) | Medium | C-B5 | Analysis semaphore + upload rate limit | 1 h |
| P0-06 | No demo video | High | A-W1, B-2, C-B6 | Record under 3 min (outline in judge-A.md) | 2-3 h |
| P0-07 | README hero image `docs/screenshots/autopsy-table.png` missing | High | A-W2, B-2, C-B6 | Copy a round-2 screenshot there | 5 min |
| P0-08 | KIRO_LOG/README false or stale: "MCP not used", "task 15 not built", R1-R9, 15 tasks, P1-P14, 945 tests; no rows for the last 5 commits, the HF backup and its removal, R10, the Playwright MCP session | High | A-W4, B-1, C-B6, K | One pass over both files | 1 h |
| P0-09 | `Co-Authored-By: Claude Opus 5.5` on 15 commits, unexplained | High (credibility) | B-3 | One true sentence in KIRO_LOG (needs the owner's answer) | 10 min |
| P0-10 | Uncommitted work: GitHub and Render still show the HF backup line; `render.yaml:1` says "not yet deployed" | Medium | A-W6, K | Fix line 1, commit, push | 15 min |
| P0-11 | No Devpost write-up drafted | Medium | A-W8 | Draft from README, KIRO_LOG and judge-B's Kiro paragraph | 1-2 h |
## P1

| # | Issue | Sev. | Source | Fix | Effort |
|---|---|---|---|---|---|
| P1-01 | Green halos override red on infected conflicts; 9 of 11 organs glow green | High | D-1 | `.node-conflict.has-findings` keeps red; soften non-urgent halos | 30 min |
| P1-02 | Severity only shown by breathing speed; reduced-motion claim false | High | D-2 | Worst severity in labels and organ list | 45 min |
| P1-03 | Compare A vs B gives no basis for a choice; `plans.py` copy overclaims | Med-High | A-W5, D-5 | Honest copy: both close the artery, 3 edits, 44 findings left | 20 min |
| P1-04 | "The patient survives" with 44 known OSV findings left | Medium | D-4 | Verdict line: "44 known OSV findings remain" | 15 min |
| P1-05 | No next step after Summon; theatre below the fold | Medium | D-3 | Call to action under the graph | 30 min |
| P1-06 | Conflict drawer points to Force remove (fixes nothing); evidence sits below buttons | Low-Med | D-3, D-10 | Point to Set pin and the theatre; evidence first | 30 min |
| P1-07 | Graph gets ~670 of 1440 px; legend open by default; markupsafe cut off | Medium | D-6, A-N3 | Collapse legend after load; fit graph height | 30 min |
| P1-08 | Raw server notes leak ("changed 1 line(s)"); report link only under Plan B | Low | D-5 | Reword notes; label the report link | 20 min |
| P1-09 | No hook shown firing inside Kiro; `uv.lock` trigger likely never fires | Medium | B-4 | Capture one agent-save run; say "when the agent saves" | 30 min |
| P1-10 | Steering/spec drift: `structure.md`, `tech.md`, ticks 2.2/2.3/2.6, `requirements.md:17` | Medium | B-5 | Update the files and ticks | 40 min |
| P1-11 | `docs/self-autopsy.md` hand-edited but says it is generated | Low-Med | B-6 | Re-run `scripts/self_autopsy.py` | 5 min |
| P1-12 | The app's own deps: starlette 0.41.3 (7 findings, worst HIGH), jinja2 3.1.5 (1 MODERATE) | Medium | A-N1 | Owner decides: upgrade and re-verify, or state it in README | 10 min-2 h |
| P1-13 | Render cold start during judging | Medium | A-W7 | Confirm UptimeRobot pings at least every 14 min | 5 min |
| P1-14 | README Limitations thin: only requirements.txt, sdist-only stays Unknown, plans demo-only, worker not a sandbox | Low-Med | A-N2 | Add four lines | 15 min |
## P2

| # | Issue | Sev. | Source | Fix | Effort |
|---|---|---|---|---|---|
| P2-01 | Status chips shown at zero ("0 Unpinned, assumed OK") | Low | A-N4, D-7 | Hide zero chips | 10 min |
| P2-02 | favicon 404, the only console error | Low | A-N5, B-n, D-8 | Inline SVG icon | 5 min |
| P2-03 | Legend copy long; Unknown legend "or the package is unpinned" false since R10 | Low | D-9 | Shorten; fix the Unknown text | 20 min |
| P2-04 | Graph's accessible name is just "Dependency graph" | Low | D-11 | Set it from the payload counts | 15 min |
| P2-05 | `worker.py` comment says two resolver runs; `main.py` allows one | Low | A-N6 | Fix the comment | 5 min |
| P2-06 | KIRO_LOG quotes round-1 AI judge scores (anchoring) | Low | A-N7 | Keep links, drop numbers | 5 min |
| P2-07 | `.playwright-mcp/` not in `.gitignore` | Low | A-W6, K | Add it | 2 min |
| P2-08 | R7.5 has no test that cites it; R10.6 (<10 s cold) never timed by a test | Low | B-7 | "Validates: R7.5" in theatre tests | 10 min |
| P2-09 | GitHub repo public and license visible? Not verified | Low | K | Check the repo page | 5 min |
| P2-10 | `docs/plan/` and `docs/research/` hold superseded drafts with old labels | Low | K | One line at the top of each folder | 5 min |
| P2-11 | Local server on port 8000 runs pre-glibc-label code | Low | K | Restart before a local video recording | 2 min |
| P2-12 | No security headers (CSP, `X-Content-Type-Options`) | Low | C-A6 | Add a small middleware | 10 min |
| P2-13 | Mobile drawer is not modal; focus can move behind it | Low | D-a | Trap focus below 900 px | 30 min |
## P3 (after the hackathon)

| # | Issue | Sev. | Source | Fix |
|---|---|---|---|---|
| P3-01 | Wheel download has no size cap; METADATA read without checking `ZipInfo.file_size` | Medium | C-A1 | Stream with a byte cap; check the zip entry size |
| P3-02 | Wheel URLs checked for `https://` only, not the host | Low | C-A2 | Allow only `files.pythonhosted.org` |
| P3-03 | GitHub autolinks bare `http://` text in reports, despite "only https links" | Low | C-A3 | Break bare URLs in `report.text()` |
| P3-04 | Resolver is a process, not a sandbox (documented) | Low | C-A4 | Container or separate user |
| P3-05 | Green means "infected"; developers read green as OK | Low | C-A5, D-a | Test a sickly yellow-green |
| P3-06 | The graph does not show the "after" state of a surgery (new feature) | Low | D-a | Ghost overlay of changed organs |
| P3-07 | Plan C that modernises the demo and shows a large OSV drop (new feature) | Low | A-W5, D-a | Curate and verify with a live pip dry-run |
| P3-08 | Kiro extras: `/live-smoke` steering, `PostTaskExecution` hook, `fileMatch` inclusion for `apis.md`, faster hook fallback | Low | B-n | Add only if actually used |
| P3-09 | Optional spec tasks P9, P10, P14 never written | Low | K | Write the three property tests |

## Decisions needed from the owner

1. P1-12: upgrade fastapi/starlette now, or state the findings in the README?
2. P0-09: where does the `Co-Authored-By` trailer come from?
3. Order of work. Proposed: P0-01 to P0-05 (bugs), then P0-07 to P0-10 and P2-07 (docs), then P1-01 to P1-08 (costume), then P0-06 and P0-11 (video and write-up).

## Status (3 Dec 2026)

Added after spec task 18 (subtasks 18.1-18.10); the rows above are unchanged, and this section replaces "Status: all open". "Fixed" was checked against the code and tests named in each line. The work was uncommitted when this was written.

**P0**
- P0-01 Fixed (18.1): `client_address()` in `app/main.py` keys on the right-most `X-Forwarded-For` entry; `RESOLVER_RUNS_PER_MINUTE = 20` caps all addresses together. Tests: `tests/unit/test_hardening.py`. README "Security notes" updated (18.10).
- P0-02 Fixed (18.2): the diff comes from the origin mapping `build_edited_manifest` records; the P7 counterexample is a regression test in `tests/unit/test_operations_exact_diff.py`.
- P0-03 Fixed (18.2): "The surgery was inconclusive" (R7.6); `run_resolver` never memoizes an inconclusive result and adds no hint.
- P0-04 Fixed (18.2): `set_pin` on a package listed twice rewrites both lines (`tests/unit/test_operations_exact_diff.py`).
- P0-05 Fixed (18.1): `UPLOADS_PER_MINUTE = 10` per address, `ANALYSIS_CONCURRENCY = 2` with a 15 s wait, then 429 with `Retry-After`.
- P0-06 Script written (18.10): `docs/VIDEO_SCRIPT.md`. **Owner:** record the video (under 3 min), upload it, and put the link in the README and on Devpost.
- P0-07 Fixed (18.10): `docs/screenshots/autopsy-table.png` exists (3 Dec, Playwright MCP, local server) and is the README hero image; two more screenshots are linked.
- P0-08 Fixed (18.10): README and `docs/KIRO_LOG.md` rewritten against the code, `git log` and the spec (R1-R11, 18 tasks, P1-P17, 1240 tests collected, Playwright MCP, three hook files, seven steering files, rows for `5afc82a`, `9682cb9`, `397a2b9`, `a671889`, `3f99a61` and the uncommitted 2-3 Dec work).
- P0-09 Fixed (18.10): KIRO_LOG section "The Co-Authored-By trailer", from the owner's answer; one sentence in the README.
- P0-10 Line 1 fixed (18.10): `render.yaml` now names the live URL and auto-deploy from `main`. **Owner:** commit and push, so GitHub and Render show the current tree.
- P0-11 Draft written (18.10): `docs/DEVPOST.md`. **Owner:** paste it into Devpost and add the video link.

**P1**
- P1-01 Fixed (18.4): `.node-conflict.has-findings` keeps the red underlay (`app/static/js/graph.js`).
- P1-02 Fixed (18.4): the worst severity is in every label and organ list entry (R9.4).
- P1-03 Fixed (18.5, 18.6): honest plan copy in `app/surgery/plans.py`; the Compare line is computed from the live results.
- P1-04 Fixed (18.5): a surviving card says how many known OSV findings remain.
- P1-05 Fixed (18.5): the call to action under the graph (`renderNextStep` in `app/static/js/app.js`).
- P1-06 Fixed (18.5): the conflict drawer points to Set pin and the theatre, evidence comes before the buttons.
- P1-07 Fixed (18.4): the legend collapses after a patient loads; markupsafe is inside the graph in `docs/screenshots/autopsy-table.png`.
- P1-08 Fixed (18.5): notes are told in words; the report link names the surgery it holds.
- P1-09 Descriptions fixed (18.9): both file-save hooks say they fire on agent saves. **Owner (manual):** capture one hook firing inside the Kiro IDE (a screenshot of the hook output) and add a KIRO_LOG row.
- P1-10 Mostly fixed (18.9): `structure.md`, `tech.md` and the `requirements.md` intro (R1-R11, P1-P17) are current. **Open:** in `tasks.md` the checkboxes of 2.2, 2.3, 2.4, 2.5, 2.6 and 4.4 are still unticked, although their tests exist (`tests/property/test_validate_properties.py`, `test_validate_p9_p10.py`, `test_external_failure_p14.py`, the R1.3 tests in `tests/unit/test_validate.py`).
- P1-11 Fixed (18.8): `docs/self-autopsy.md` regenerated by the script (3 Dec, 04:15 UTC).
- P1-12 Fixed (18.8): starlette 1.3.1, fastapi 0.133.1, jinja2 3.1.6; the self-autopsy shows 0 known OSV findings in 45 packages.
- P1-13 Done by the owner: an UptimeRobot monitor runs against the live URL (owner confirmed; interval not recorded here).
- P1-14 Fixed (18.10): README "Limitations".

**P2**
- P2-01 Fixed (18.4): zero chips are hidden.
- P2-02 Fixed (18.4): `app/static/favicon.svg`, linked in `index.html`.
- P2-03 Fixed (18.4): the Unknown legend no longer says unpinned lines are Unknown.
- P2-04 Fixed (18.4): the graph's `aria-label` is built from the payload (`graphName` in `graph.js`).
- P2-05 Fixed (18.2): the `worker.py` docstring says the effective limit is one resolver run at a time.
- P2-06 Fixed (18.10): KIRO_LOG links the round-1 reports without their scores.
- P2-07 Fixed (18.10): `.playwright-mcp/` is in `.gitignore`.
- P2-08 Fixed (18.7): theatre tests cite R7.5; `tests/unit/test_r10_timing.py` times R10.6 offline (the live timing stays in `docs/fog-baseline.md`).
- P2-09 Verified: the GitHub repo is public and its MIT license is detected.
- P2-10 Fixed (18.10): `docs/plan/README.md` and `docs/research/README.md` mark the drafts as superseded.
- P2-11 Done: the local server was restarted on the current code (the 3 Dec screenshots come from it). Restart it again before a local recording.
- P2-12 Fixed (18.1): CSP, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` on every response.
- P2-13 Fixed (18.5): below 900 px the drawer is modal and the rest of the page is inert.

**P3**
- P3-01 Fixed (18.1): streamed downloads with `MAX_WHEEL_BYTES` (64 MiB) and `MAX_METADATA_FILE_BYTES` (2 MiB); the METADATA zip entry is size-checked (2 MiB) before it is read.
- P3-02 Fixed (18.1): downloads only from `https://files.pythonhosted.org` (port 443).
- P3-03 Fixed (18.3): `report.text()` breaks bare URLs, so GitHub cannot autolink them (R11.6).
- P3-04 Documented limitation (18.10): README "Limitations" and "Security notes". It cannot be fixed on Render's free tier, which cannot run a nested container.
- P3-05 Decided (18.4): the infection colour stays `#9be37a`; every yellow-green tried came too close to amber under simulated deuteranopia. The reasons and the tests are in `tests/unit/test_infection_colour.py`.
- P3-06 Fixed (18.6): the after-surgery overlay, labelled "After the surgery (simulation)" (R7.7).
- P3-07 Fixed (18.6): Plan C, verified live on 3 Dec 2026 (survives, 10 changed lines, 45 to 0 known OSV findings).
- P3-08 Added (18.9): `/live-smoke` manual steering, the `PostTaskExec` hook `spec-task-tests.json`, `fileMatch` inclusion for `apis.md`, the faster related-tests fallback. No run of the new hook inside Kiro has been captured yet (see P1-09).
- P3-09 Fixed (18.7): `tests/property/test_validate_p9_p10.py` (P9, P10) and `test_external_failure_p14.py` (P14).

**Left for the owner:** P0-06 (video), P0-10 (commit and push), P0-11 (paste the write-up), P1-09 (capture a hook firing in Kiro), and the task ticks in P1-10.
