# Round 4 summary: two official-style judges

Date: 4 Dec 2026, about 9 hours before the deadline. Review only: nothing was changed. Full reports: [judge-1.md](judge-1.md) (hands-on: live site in Chrome through the Playwright MCP at 1440x900 and 390x844, the YouTube video, the Devpost page; screenshots in [screens/](screens/)) and [judge-2.md](judge-2.md) (deep dive: repo, `.kiro/`, every claim in README and DEVPOST, secrets, links). Neither saw the other's report. Both scored by the official Kiroween rules: Stage One pass/fail, then five criteria at 10 points each.

Limits:
- J1 watched sampled frames of the video, without audio. It judged the narration from the burned-in captions.
- J2 could not watch the video, and the Devpost page returned 403 to it. It judged Presentation from `docs/VIDEO_SCRIPT.md`.

## Scores

| | J1 (hands-on) | J2 (deep dive) | Mean |
|---|---|---|---|
| Stage One | Pass | Pass | Pass |
| 1. Potential Impact | 6 | 6 | 6.0 |
| 2. Technological Implementation | 8 | 8 | 8.0 |
| 3. Design | 7 | 7 | 7.0 |
| 4. Innovation / Idea | 7 | 7 | 7.0 |
| 5. Presentation | 7 | 7 | 7.0 |
| **Total (of 50)** | **35** | **35** | **35** |

**Best Startup Project.** Both judges call it weak to modest. The pain is real, but there are no users, no pricing and no moat, and free tools cover much of it.

## Most likely to lose points against top entries (merged)

1. **The costume is polished but not unforgettable (J1, J2).**
   - The page reads like text-heavy documentation.
   - The operating theatre is mostly unthemed cards.
   - Graph labels become small during Force remove, after surgery and on phones.
2. **Narrow real-world reach (J1, J2).** Only `requirements.txt` is read, for one target. Curated plans exist only for the demo. A second concurrent surgery gets a 429.
3. **Parts of the Kiro story exist only on paper (J1, J2).**
   - No hook run inside the IDE has been captured.
   - The video shows Kiro only as a GitHub file listing.
   - Stale text and a disclosure mismatch weaken trust.

## Merged P0 list (costs points or breaks the demo; under 30 minutes; low risk)

| # | Fix | Where | From |
|---|---|---|---|
| P0-1 | Replace "Video: link added at submission" with https://youtu.be/5n17ppizUOE, and delete the "Replace the video placeholder" instruction. Then check the live Devpost page for the same text. | `README.md:13`, `docs/DEVPOST.md:3`, `docs/DEVPOST.md:7`, Devpost page | J1, J2 |
| P0-2 | Make the Claude disclosure say the same thing everywhere. The Devpost "Created by" text says "planning, live verification, some git commits"; the log says "only to create 15 git commits". | Devpost page, `docs/KIRO_LOG.md:44`, `docs/DEVPOST.md` | J1 |
| P0-3 | Fix the overlapping YouTube captions: unpublish the automatic captions, or upload a caption file that matches the burned-in text. | YouTube Studio | J1 |
| P0-4 | Label the header chips "as uploaded" while the after-surgery overlay is on, so "2 Conflict" does not contradict "Survives the surgery". | header chips (app.js / theatre.js) | J1 |
| P0-5 | Remove the duplicated Compare sentence: make the status line short, since the summary paragraph already shows the comparison. | `app/static/js/theatre.js:626` | J2 (J1 as P1) |
| P0-6 | Fix stale KIRO_LOG facts: delete "which was not committed yet", and change "31 commits" to 34 (or drop the count). | `docs/KIRO_LOG.md:3`, `docs/KIRO_LOG.md:40` | J2 |
| P0-7 | Tick sub-task 19.5 so it agrees with its checked parent task 19. | `.kiro/specs/postmortem/tasks.md:355` | J2 |
| P0-8 | Operational, no code: keep the Render instance warm, and do not run surgeries on it yourself while judges may be testing (one resolver slot). | Render / UptimeRobot | J2 |

## Merged P1 list (small, nice to fix)

| # | Fix | From |
|---|---|---|
| P1-1 | Stop the banners from shrinking the graph: overlay them on the graph, or set a minimum graph height or label font size. | J1, J2 (overlay text too small) |
| P1-2 | After Operate, scroll the result card into view, or show a compact verdict near the tray. | J1 |
| P1-3 | On narrow screens, hide graph labels and point to the organ list, or offer a list-view toggle. | J1 |
| P1-4 | Set pin picker: show only releases with a target wheel by default and put the rest behind a toggle. | J1 |
| P1-5 | Shorten the mobile drawer transition; it was still animating 1.5 s after the click. | J1 |
| P1-6 | Trim the repeated disclaimers to one line per panel, with the detail behind a "Why?" toggle. | J1 |
| P1-7 | Rename the chip "2 Conflict" to "2 in conflict", so it does not seem to disagree with "1 torn artery". | J2 |
| P1-8 | Change "P1–P14" to "P1–P17". | J2 (`tasks.md:363`) |
| P1-9 | Correct three DEVPOST claims: soften "one at a time" (line 42), fix the 25 s vs 194 s hook timing comparison (line 45), and explain or drop the "42s -> 0.3s" title quote, which sits next to 18.9 s → 3.0 s (line 56). | J2 |
| P1-10 | Add the 4 Dec live smoke check (`6ba7db4`, `docs/screenshots/live-smoke.md`) to the KIRO_LOG timeline and the README MCP bullet. | J2 |
| P1-11 | Quote the two relevant Playwright console-log lines in KIRO_LOG, because `.playwright-mcp/` is git-ignored and judges cannot open the logs. | J2 |
| P1-12 | Capture one real hook run inside the Kiro IDE and replace the admission at `KIRO_LOG.md:57` (owner step). | J1, J2 |

## P2 (listed only; too big or risky before the deadline)

- Read `pyproject.toml` and lock files.
- Support more targets.
- Generate plans for any patient.
- Queue resolver requests instead of answering 429.
- Run the resolver in a container.
- Give the operating theatre and the slab a stronger costume, with sound or richer motion.
- Re-cut the video with a Kiro IDE segment.
- Add a GitHub URL scan or a CI check.
- Rewrite git history to remove the personal email on 7 early commits (needs a force push).

Checked and fine (J2):
- 1377 tests pass.
- The limit constants, pip arguments, Plan A/B/C numbers, the Co-Authored-By count and the self-autopsy all match.
- There are no secrets in tracked files; cache databases and `.playwright-mcp/` are git-ignored.
- Every README and DEVPOST relative link and image resolves.
- J1 saw no console errors on the live site.