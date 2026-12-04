# Judge J2 (deep-dive), round 4: PostMortem 2.0

Judged on 4 Dec 2026 against `main` at `6ba7db4` (working tree clean apart from this report). I did not read anything under `docs/reviews/`; I only checked that linked files there exist. I could not watch the video, so Presentation is judged from `docs/VIDEO_SCRIPT.md`, the README and `docs/DEVPOST.md`, plus the YouTube oEmbed title.

What I ran: `pytest --collect-only` (1377 collected), the full suite in the background (**1377 passed in 320.5 s**), git history and trailer checks, a secrets grep over tracked files, a link check of every relative link in README and DEVPOST, and 5 plain HTTP requests (live `/`, live `/favicon.ico`, GitHub repo, Devpost page, YouTube oEmbed). No surgeries were run.

**Verdict on the submission text: NEEDS_CHANGES.** The video placeholder is still in README and DEVPOST.md, and two lines in KIRO_LOG describe a repo state that no longer exists.

## Stage One: PASS

- **Theme fit (Costume Contest).** The gothic autopsy table encodes data rather than decorating it. A torn red dashed artery is a conflict, a green hexagon glow is a known OSV finding, grey fogged squares are Unknown, and an ECG heart monitor shows the patient's state ("Arrhythmia - 1 torn artery") (`docs/screenshots/autopsy-table.png`). The worst severity is also written in every label. That is the "spooky design elements that enhance your app's function" brief, met literally.
- **Kiro use.** Kiro use is real, deep and inspectable. The spec is `requirements.md` (R1-R11, EARS), `design.md` (P1-P17) and `tasks.md` (19 top-level tasks, `.config.kiro` says `requirements-first`), and `tasks.meta.json` holds execution and PBT records. There are 7 steering files with three inclusion modes, 4 hooks in 3 files (PostFileSave, PostTaskExec, Manual), the Playwright MCP in `.kiro/settings/mcp.json`, and `spec-task-execution` and `semantic_reviewer` sub-agents.

## Stage Two scores

| Criterion | Score |
|---|---|
| 1. Potential Impact | 6 / 10 |
| 2. Technological Implementation (Kiro) | 8 / 10 |
| 3. Design (Costume) | 7 / 10 |
| 4. Innovation / Idea | 7 / 10 |
| 5. Presentation | 7 / 10 |
| **Total** | **35 / 50** |

### 1. Potential Impact: 6

The problem is real and well put: an inherited `requirements.txt`, and the question "what can I change without breaking it?" (`docs/DEVPOST.md:13-15`). The demo answers it for one patient end to end. You get the conflict with evidence, a real `pip --dry-run`, the exact diff, and the OSV count before and after: 45 to 44 for Plans A and B, 45 to 0 for Plan C (`app/surgery/plans.py:17-31`; reconfirmed live on 4 Dec in `docs/screenshots/live-smoke.md`).

Why it does not score higher:
- **Narrow input.** It reads only `requirements.txt` in a narrow grammar (`README.md:89`). It does not read `pyproject.toml`, `uv.lock`, `poetry.lock` or `-r` includes. Many inherited projects a real user brings will not load as-is.
- **The target user meets fog first.** Old sdist-only pins are exactly what legacy projects contain, and they stay Unknown (`README.md:90`). In the demo, 2 of 11 organs are fog.
- **Curated plans exist only for the demo patient** (`README.md:94`). Every other patient gets only Suggest a cure and the tray.
- **One fixed target platform** (manylinux2014 / glibc 2.17). The docs say honestly that glibc 2.28+ may pick different releases.
- **The public demo serialises surgeries.** `app/main.py:979-982` answers 429 to any `/operations` request while another run holds the single resolver slot. Two judges pressing Operate or Compare at the same moment will see a "busy" refusal (confirmed in code; likely during a judging window).
- **Strong free competition.** pip-audit, `uv pip compile`, Dependabot and Renovate cover most of the daily need. The differentiator, "rehearse before you change", is credible but niche.

Accessibility work is real: the reduced-motion stop, severity written as text, a WCAG contrast test (`KIRO_LOG.md:15`), keyboard navigation in the organ list, and a modal drawer on phones.

### 2. Technological Implementation (Kiro): 8

This is the strongest criterion and among the best-documented Kiro usage a judge is likely to see.

Strengths:
- **The spec grew with the project.** R10 and R11 and the round-3 criteria were added to the spec with their own tasks (17-19) instead of being coded around it (`KIRO_LOG.md:29,33,36`).
- **`tasks.meta.json` is real tool evidence.** It has executionHistory entries from 1.1 to 19.5. Its pbtResults has 10 records covering 11 properties, which matches `README.md:105`.
- **Steering uses all three inclusion modes.** `apis.md` is `fileMatch` on four files. `live-smoke.md` and `self-autopsy.md` are `manual` slash commands. The other four have no front matter, so they are always included. The `apis.md` origin story (an invented `files` key and the latest-release endpoint, `KIRO_LOG.md:12-13`) is the kind of "learned from the agent's mistake" evidence judges look for.
- **Hooks with a real purpose.** One hook selects related tests by tracing imports. The self-autopsy hook makes the tool examine itself, and it found starlette 0.41.3 with 7 findings (worst HIGH), which then led to an upgrade.
- **MCP used for verification, not as a gimmick.** It caught a favicon 404 and a one-off 502, which led to R2.14.
- **Property tests found real bugs.** P7 found three bugs (CRLF, a lost line break, repeated lines), and each now has a regression test.

What costs points:
- **No hook is shown firing inside the IDE.** `KIRO_LOG.md:57` says so itself: "No run of a hook inside the Kiro IDE has been captured as evidence yet". The hooks also came late (1 Dec, then 3 Dec), so they did not shape most of the build (confirmed).
- **Some task records were backfilled.** `tasks.meta.json` records for 2.2-2.6 and 4.4 all carry 3 Dec 05:11 UTC, long after the work (`KIRO_LOG.md:49`). DEVPOST's "ran the tasks from the list one at a time" (`docs/DEVPOST.md:42`) overstates this (confirmed).
- **Spec bookkeeping is slightly off.** `tasks.md:355` leaves 19.5 unchecked while its parent 19 is `[x]`, and `tasks.md:363` still says "P1–P14" (confirmed).
- **Heavy reliance on review rounds.** Three rounds of `semantic_reviewer` agents drove tasks 18 and 19, and the feature freeze of 2 Dec was passed twice. That is honest, but a strict judge may read "agents reviewing agents" as process volume more than engineering depth. No powers or custom agents were used.

### 3. Design (Costume Contest): 7

Based on `docs/screenshots/autopsy-table.png`, `after-surgery-plan-c.png` and `compare-a-b-c.png`.

Strengths:
- **The costume is coherent and every effect carries meaning.** It uses a blackletter display face, a cross-coffin logo, a green ECG monitor, and a red diamond for conflict against a green hexagon for infection. The fog squares follow "Unknown is never green", and the after-surgery state is in pale cyan.
- **Honesty copy is built into the UI.** "Constraints satisfied - runtime not tested" and "No known OSV record (does not mean safe)" appear in the UI itself. This is intentional design, not a proof of concept.
- **The after-surgery overlay reads clearly** as a labelled simulation, and "Show the patient as uploaded" undoes it.

Against the top Costume entries:
- **Haunting, but not unforgettable.** The look is a tasteful dark dashboard with gothic type. The slab, organs and arteries are plain Cytoscape circles, hexagons and lines with small labels (about 11 px in the 1440x900 hero). There is no illustration, texture or memorable motion beyond the breathing glow and the ECG. Top entries in this category usually go further (likely).
- **The operating theatre drops the costume.** `compare-a-b-c.png` is about 2,750 px of plain bordered text cards and monospace diffs. Only the "♥ The patient survives" headings carry the theme (confirmed from the screenshot).
- **A visible polish bug.** The Compare summary sentence appears twice on screen, once small (the status line) and once in bold (the summary) (`compare-a-b-c.png`, top). The cause is `app/static/js/theatre.js:626`: `status(line + " Constraint pass only; ...")` repeats the line already shown by `compare-summary` at `:620` (confirmed).
- **Two counts that look like they disagree.** The header chip says "✕ 2 Conflict" (packages), while the monitor says "1 torn artery" (`autopsy-table.png`). The difference is explainable, but a first-time viewer will notice it (confirmed).
- **The overlay labels are tiny** in `after-surgery-plan-c.png` ("No known OSV record (does not mean safe)" under every node) and hard to read on a recorded video (likely).

### 4. Innovation / Idea: 7

The combination is new: a "dependency surgery" metaphor where the costume is the data encoding, plus a real binary-only `pip --dry-run` for a fixed foreign target, plus evidence provenance on every claim, plus Unknown shown as fog instead of green. Reading wheel METADATA when the PyPI JSON is empty (Flask 0.12.2) and using PEP 658 `.metadata` files go beyond a typical hackathon scanner. The self-autopsy, where the tool diagnoses its own lockfile, is a memorable touch.

The parts themselves are not new: pip's resolver, OSV, PyPI JSON and the Simple API, and Cytoscape. "Try an upgrade in a sandbox" also exists in Renovate and Dependabot PR CI runs. Compare A/B/C with real resolver results is the most original piece.

### 5. Presentation: 7 (video not watched)

I could not watch https://youtu.be/5n17ppizUOE. YouTube oEmbed confirms it exists, titled "PostMortem 2.0 – Dependency surgery lab built with Kiro (Kiroween 2026)". The score is based on the script and the written pitch.

Strengths:
- **The script covers the whole journey in order.** It goes hook line, Summon, torn artery, evidence drawer, Force Remove, Operate Plan A, Compare A/B/C, Plan C overlay, report, Kiro, and ends on the tagline (`docs/VIDEO_SCRIPT.md:16-27`).
- **The problem lands in the first 12 s** ("You inherit a Python app from 2018...").
- **The README's first screen works.** The title, one-line pitch and tagline sit above the hero screenshot, with the live link right below.

Weaknesses:
- **The script and the video differ in length.** The script targets 2:50 with about 400 words, but the video runs 2:37. I cannot tell what was cut (unverifiable).
- **The Kiro segment is rushed.** It is 21 s of 3-second cuts across seven artifacts (`VIDEO_SCRIPT.md:26`). That is too fast to show the depth that is the project's best criterion (likely).
- **The README and Devpost text still say the video is not there** (`README.md:13`, `docs/DEVPOST.md:7`). A judge who opens the repo first sees an unfinished submission (confirmed).
- **DEVPOST.md is long and dense with caveats.** The honesty is a feature, but "What it does" is about 900 words before the build story starts.

## Three things most likely to lose points against the top entries

1. **The costume does not reach "unforgettable".** The graph is polished but plain shapes on a dark panel, the operating theatre is mostly unthemed text cards, and the Compare summary is visibly duplicated (`theatre.js:620,626`). Top Costume entries will out-theatre it. (Design; confirmed from the screenshots.)
2. **Narrow real-world reach.** It reads `requirements.txt` only, has curated plans only for the demo, supports one platform, leaves old sdist-only pins as Unknown, and handles one surgery at a time on the public demo (429 while busy). A judge testing their own project is likely to hit a wall. (Impact; likely.)
3. **Stale and self-undermining submission text.** The video placeholders are still in README:13 and DEVPOST:7, and KIRO_LOG:3 and :40 describe an older repo state. The log also admits no IDE hook run was captured (`KIRO_LOG.md:57`). For an entry whose pitch is "evidence over assumptions", stale claims cost more than usual. (Presentation and Kiro; confirmed.)

## Claim check

Counts were checked against the code, git and the live site on 4 Dec 2026.

| Claim | Location | Verdict | Correction / note |
|---|---|---|---|
| "Video: link added at submission" | README.md:13 | **stale** | "**Video:** https://youtu.be/5n17ppizUOE (2:37)" |
| "Video: link added at submission" and "Replace the video placeholder before submitting" | docs/DEVPOST.md:7, :3 | **stale** | Put the URL in; delete the instruction in line 3. Its relative links (`../README.md`, `KIRO_LOG.md`) also break if pasted into Devpost. I could not check the Devpost page itself (HTTP 403 to a scripted client). |
| "The one row marked `6967eb3` is task 19, which was not committed yet when this was written." | docs/KIRO_LOG.md:3 | **stale** | `6967eb3` is committed (4 Dec 06:54 +06). Delete the sentence. |
| "The repository has 31 commits." | docs/KIRO_LOG.md:40 | **stale** | 34 commits (`git log --oneline`). Write "34 commits at `6ba7db4`" or drop the count. |
| 15 commits `f8216e2`-`3f99a61` carry `Co-Authored-By: Claude Opus 5.5`; 10 before have none; 3 Dec onward have none | README.md:111, DEVPOST.md:50, KIRO_LOG.md:40 | true | `git log --grep` gives exactly 15, from 30 Nov to 2 Dec; 10 + 15 + 9 = 34. |
| Explanation: Claude used outside Kiro only to create commits; all code written in Kiro | README.md:111, DEVPOST.md:50 | unverifiable | Plausible and consistently stated. Git cannot prove where code was typed. |
| 1377 tests collected | README.md:37, DEVPOST.md:47, :71 | true | 1377 collected; 1377 passed in 320.5 s. |
| R1-R11 | README.md:105, DEVPOST.md:42 | true | 11 requirements in requirements.md. |
| 19 top-level tasks with checkpoints | README.md:105, DEVPOST.md:42 | true | 19, all `[x]`. But subtask 19.5 is `[ ]` (tasks.md:355): tick it. |
| Execution record for every task 1-18.11 and 19.1-19.5 | README.md:105 | true | Present in `tasks.meta.json`. |
| PBT run records for 11 of 17 properties | README.md:105, DEVPOST.md:42 | true | 10 records covering P3-P8, P11, P12, P15-P17. |
| "spec-task-execution sub-agent ran the tasks from the list one at a time" | DEVPOST.md:42 | **overstated** | Records for 2.2-2.6 and 4.4 were all written at 3 Dec 05:11 UTC (KIRO_LOG.md:49). Write: "ran the tasks from the list; six early test subtasks were recorded in one batch on 3 Dec". |
| 15 Hypothesis files cover all 17 properties P1-P17 | README.md:109, DEVPOST.md:47 | true | 15 files. P1/P2 are in `test_validate_properties.py`, P9/P10 in one file, the rest one file each. |
| Design note "properties (P1–P14)" | .kiro/specs/postmortem/tasks.md:363 | **stale** | "P1–P17". |
| Seven steering files; 4 always, `apis.md` fileMatch on 4 files, 2 manual | README.md:106, DEVPOST.md:44 | true | Front matter matches. |
| Three hook files with four hooks; `{{filePath}}`; PostTaskExec | README.md:107, DEVPOST.md:45 | true | Matches `.kiro/hooks/*.json`. |
| "179 tests in about 25 s for `report.py`, against 194 s for the whole suite in the first version" | DEVPOST.md:45 | unverifiable / misleading | It comes from a round-2 reviewer run that the repo cannot reproduce. Today the whole suite took 320 s here. Write: "179 tests in about 25 s for `report.py` (a reviewer's run), against about 5 minutes for the whole suite". |
| Playwright MCP `@playwright/mcp@0.0.86`, Chrome, isolated, 1440x900 | README.md:108 | true | Matches mcp.json. |
| MCP console logs showed the favicon 404 and the 502 | README.md:108, KIRO_LOG.md:31,35 | unverifiable | The cited `.playwright-mcp/*.log` files are git-ignored, so judges cannot see them. `/favicon.ico` answers 200 live. |
| MCP live check (4 Dec) | not in README:108 or the KIRO_LOG timeline | **missing (under-claim)** | `6ba7db4` and `docs/screenshots/live-smoke.md` show a live PASS on 4 Dec. Add a row and a phrase. |
| Plans A/B: 3 changed lines, 44 known OSV findings left; Plan C: 10 lines, 45 to 0; run of 3 Dec | README.md:69, DEVPOST.md:33, :69 | true | `plans.py:17-31`, compare screenshot; reconfirmed live on 4 Dec (live-smoke.md). |
| Demo 18.9 s / 14.2 s before; "3.0 s cold and 0.02 s warm" after; commit `af311b4` titled "42s -> 0.3s" | DEVPOST.md:56 | true, but confusing | The title is exact. fog-baseline shows 2.9-4.2 s cold across runs. The title's 42 s and 0.3 s do not match the sentence's numbers, so say what 42 s measured or drop the title quote. |
| 30-line unpinned: 9.5-10.6 s cold; 13.7 s reviewer run | README.md:91, DEVPOST.md:56 | true / unverifiable | 9.5 and 10.6 s are in KIRO_LOG.md:29 and fog-baseline. The 13.7 s figure is in round-3 reviews (not read). |
| Self-autopsy: 0 known OSV findings in 45 packages; starlette 1.3.1, fastapi 0.133.1, jinja2 3.1.6 | README.md:107, DEVPOST.md:70 | true | self-autopsy.md: 45 healthy, 0 vulnerable; versions match `uv.lock`. |
| Limits: 6/min `/operations`, 8 KB body, 10 operations, 20 resolver runs/min, 10 uploads/min, 2 cold analyses with a 15 s wait, 30/min versions, 10/min suggest, 1 KB force-remove body, 200 patients | README.md:99, :117-133 | true | `app/main.py:125-135, 816, 843-846, 1048-1049`. |
| Downloads: `files.pythonhosted.org`, 64 MiB wheel, 2 MiB `.metadata` and METADATA entry, 3 concurrent wheels, 0.5 s single retry | README.md:131 | true | `app/metadata.py:58-74`. |
| pip args, `shell=False`, closed stdin, 60 s timeout, 1 GiB `RLIMIT_AS` and 60 s `RLIMIT_CPU` via prlimit | README.md:119-121 | true | `app/surgery/worker.py:67-70, 127-138, 156-196`. |
| Security headers on every response | README.md:132 | true (live `/`) | CSP `default-src 'self'; script-src 'self'; ... frame-ancestors 'none'`, nosniff and no-referrer all seen live. The 500 path was not tested live. |
| "Text is set only through `textContent`" | README.md:133 | true | No `innerHTML` or `insertAdjacentHTML` in `app/static/js`. |
| Screenshots "3 Dec 2026", current code | README.md:15 | true (UTC) | Committed in `6967eb3` (4 Dec 00:54 UTC); task 19 ran 3 Dec UTC. |
| Live site warm via UptimeRobot | README.md:11 | true on the day | `/` answered 200 in about 1 s. |

## Secrets and private data

- **No secrets in tracked files.** A grep for GitHub, OpenAI and AWS token shapes, private keys, `password=`, `api_key=`, `secret=` and phone patterns found nothing. There is no `.env`. `*.db`, `.hypothesis/` and `.playwright-mcp/` are git-ignored (`.gitignore:4,10,11`) and none are tracked.
- **Personal email in git history (confirmed).** 7 early commits (`d3bffb5`, 23 Nov, to `0fea725`, 26 Nov) carry a personal gmail address as author and committer. Later commits use the GitHub noreply address. Anyone can see the address on GitHub (`.patch` URLs). Removing it would mean rewriting history and force-pushing, so this is P2: accept it, or do it only after judging.
- `docs/plan/04-schedule-and-demo.md:41` is only a checklist item ("Student details (LinkedIn, student email...)") and contains no data.

## Broken links

- Every relative link and image path in README.md and DEVPOST.md resolves (checked against the working tree), and every linked review summary and screenshot folder is tracked.
- `docs/DEVPOST.md:3` uses relative links (`../README.md`, `KIRO_LOG.md`, `fog-baseline.md`). They break if that line is pasted into Devpost.
- External links: the live site answers 200 (about 1 s), `/favicon.ico` answers 200, and the GitHub repo answers 200. The YouTube video exists (oEmbed 200). The Devpost page returned 403 to a scripted request, so its content is unverifiable.
- The evidence cited in KIRO_LOG.md:31 and :35 (`.playwright-mcp/console-*.log`, page snapshots) is git-ignored, so those references point at files judges cannot open.

## Fix list

### P0 (costs points or breaks the demo, under 30 minutes, low risk)

1. Replace the video placeholder in `README.md:13` and `docs/DEVPOST.md:7` with `https://youtu.be/5n17ppizUOE`. Delete the instruction in `docs/DEVPOST.md:3`, and check that the live Devpost page has neither the placeholder nor that line.
2. `docs/KIRO_LOG.md:3`: delete "which was not committed yet when this was written". `docs/KIRO_LOG.md:40`: change "31 commits" to "34 commits" (or drop the count).
3. `.kiro/specs/postmortem/tasks.md:355`: tick 19.5 (KIRO_LOG.md:36 says it was done), so parent and child agree.
4. Remove the duplicated Compare sentence. At `app/static/js/theatre.js:626`, make the status line short, for example "Compare finished. Constraint pass only; runtime not tested.", because the summary paragraph at `:620` already shows the line. Run the JS and unit tests afterwards. It is visible in the README screenshot and the video.
5. Before and during judging, keep the live instance warm and avoid running surgeries on it yourself, because one resolver slot means a second concurrent Operate gets a 429.

### P1 (small and nice to fix)

- `tasks.md:363`: "P1–P14" to "P1–P17".
- `docs/DEVPOST.md:42`: soften "one at a time" (see the claim table). `docs/DEVPOST.md:45`: correct the hook timing comparison. `docs/DEVPOST.md:56`: explain or drop the "42s -> 0.3s" title quote.
- Add the 4 Dec live smoke check (`6ba7db4`, `docs/screenshots/live-smoke.md`) to the KIRO_LOG timeline and to the README MCP bullet. It is the strongest MCP evidence in the repo and is not claimed.
- Capture one real hook run in the IDE (a screenshot of the hook output after an agent save) and replace the admission at `KIRO_LOG.md:57`.
- Quote the two relevant console-log lines in KIRO_LOG (or commit the two small log files after checking them), since `.playwright-mcp/` is ignored.
- Header chip "2 Conflict" next to "1 torn artery": relabel it "2 in conflict" or add "packages" so the two counts do not appear to disagree.
- Make the after-surgery overlay text bigger. "No known OSV record (does not mean safe)" is unreadable at video resolution.

### P2 (too big or risky before the deadline; list only)

- Rewrite git history to remove the personal email (force push).
- Read `pyproject.toml` and lock files; curated or auto-generated plans for any patient.
- Queue resolver requests instead of answering 429 while the single slot is busy; run the resolver in a container.
- A stronger costume for the operating theatre and the slab (illustrated organs, a table texture, themed diff cards).
- More target platforms compared side by side.

## Best Startup Project

This is a weak startup entry: the pain is real, but free incumbents (pip-audit, uv, Dependabot, Renovate) cover most of it, there is no stated customer, pricing or moat, and the product only reads `requirements.txt`.
