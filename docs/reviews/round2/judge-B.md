# Judge B, round 2: PostMortem 2.0

Kiroween 2026, Costume Contest. Reviewed 2 Dec 2026 (feature-freeze day) at HEAD `3f99a61` plus the uncommitted working tree (`.kiro/settings/mcp.json`, README/Dockerfile edits, `README_HF.md` deleted). Deep-dive focus: how Kiro was used, and whether the Kiro evidence is true.

I did not read any other file under `docs/reviews/` apart from the five screenshots in `docs/reviews/round2/screens/`. I did not run the full suite. `pytest --collect-only` reports **1095 tests**, and I ran the save hook's script once (results below).

**Rubric caveat:** I am guessing the rubric. I rebuilt it from the Kiroween 2025 judging criteria (Potential Value, Implementation of Kiro, Quality of the Idea) plus the category criterion, because I could not check the 2026 Devpost rules page. I weight the four criteria equally.

## Scores

| Criterion | Score | One-line reasoning |
|---|---|---|
| 1. Potential value | 3.8 | It solves a real problem: you can rehearse a pin change against pip before editing the repo, and the live demo works end to end. Input is limited to `requirements.txt` and the target is fixed (CPython 3.12, manylinux2014). |
| 2. Implementation of Kiro | 3.9 | The spec is real and the tests cite it (R1-R10, 17 tasks with `tasks.meta.json` waves). There are 6 steering files, 2 hooks in the current v1 format, 13 Hypothesis files and reviewer sub-agents. The write-up now contradicts the repo in several places, and no hook has been shown firing inside Kiro. |
| 3. Quality and creativity of the idea | 4.0 | "Surgery before you change it" is a distinct angle on pip-audit and pipdeptree. Two choices make it more than a scanner: "Unknown is never green" and the honesty line on every verdict ("Constraints satisfied - runtime not tested"). |
| 4. Costume Contest | 4.0 | Judged from the screenshots only. Colour, shape and breathing encode status: a torn artery carries the specifier label, fog marks Unknown, a dashed border marks an assumed version. The legend is a wall of text, and there is no video showing the motion. |
| **Overall (equal weights)** | **3.9** | (3.8 + 3.9 + 4.0 + 4.0) / 4 = 3.93. |

## Strengths, with evidence

- **The spec drives the tests.** `requirements.md` uses EARS criteria with stable ids, now through R10 (`.kiro/specs/postmortem/requirements.md:201-215`, added in `a671889`). Property docstrings follow the Kiro format "Feature: postmortem, Property N ... **Validates: Requirements X.Y**" (for example `tests/property/test_assumed_p16.py:4,12` and `tests/property/test_graph_p11.py:4,9`). `tasks.md` has 17 top-level tasks and a 36-wave dependency graph (`tasks.md`, tail). The spec was extended through the spec workflow, not around it: `a671889` touches `requirements.md`, `design.md`, `tasks.md` and `tasks.meta.json` together with the code.
- **The traceability spot-check passed 5 of 5.**
  - R1.3 (size and line limits): `tests/unit/test_validate.py`.
  - R2.11 (Unknown never healthy): `tests/unit/test_graph.py`, `test_api.py`, `test_metadata.py`, `test_metadata_failures.py`, plus P6 in `tests/property/test_graph_p6.py`.
  - R5.6 (never guess severity): `tests/property/test_osv_p12.py` and `tests/unit/test_osv.py`.
  - R7.1 (exact line diff): `tests/property/test_operations_p7.py`, `tests/unit/test_operations.py`, `test_operations_api.py`.
  - R8.1 (report export): `tests/unit/test_report.py`, `test_report_routes.py`, `test_utc_timestamps.py`.
- **Steering changed outcomes, and the log says how.** `apis.md` was created after a real bug: generated code called the unversioned PyPI endpoint and read an invented `files` key (`524910a` to `2921632`). It was later corrected against the OSV docs (`f8216e2`) and extended with the PEP 691 Simple API, including a dated live check ("1 Dec 2026", `.kiro/steering/apis.md`, Simple API section). Very few hackathon logs show this kind of evidence.
- **Both hook files match the current schema.** I checked them against https://kiro.dev/docs/hooks/ (page updated 30 Nov 2026): `version: "v1"`, PascalCase `trigger`, a regex `matcher` on the file path, `action.type: "command"`, and a per-hook `timeout` in seconds. All are valid fields (`.kiro/hooks/run-related-tests.json`, `.kiro/hooks/self-autopsy.json`). The hook script reads the event JSON from STDIN, as the docs describe, and keeps to the exit-code contract: on exit 0 stdout goes to the agent's context, and on exit 1 stderr is sent as a hook error (`scripts/hooks/run_related_tests.py:110-126`).
- **The hook script works and is scoped.** `python -m uv run python scripts/hooks/run_related_tests.py app/report.py` ran **12 related test files** in **24.6 s** wall time (pytest reported 22.52 s), with **179 passed** and exit 0. The files were `tests/property/test_assumed_p15.py` and, in `tests/unit/`, `test_api`, `test_assumed_graph`, `test_e2e_sample`, `test_fetch_performance`, `test_operations_api`, `test_page`, `test_quick_fixes`, `test_report`, `test_report_routes`, `test_theatre_api` and `test_utc_timestamps`. The import tracing through `app.main` works as `KIRO_LOG.md:33` describes.
- **The self-autopsy dogfoods the product.** It is a manual steering command (`.kiro/steering/self-autopsy.md`, `inclusion: manual`), a hook and a script that runs PostMortem on its own `uv.lock`. `KIRO_LOG.md:28` states honestly that the IDE cannot create Manual hooks, and the Kiro docs confirm it: "you can't create a new Manual-trigger Hook in the IDE".
- **The log admits mistakes.** These include the Python 3.14 detour, the 12.2 sub-agent run that stopped, and the two P7 counterexamples now kept as regressions (`d98824d`, `tests/unit/test_quick_fixes.py`). This is more convincing than a list of successes.
- **The Playwright MCP use is real and well configured.** The npx package is pinned (`@playwright/mcp@0.0.86`) with `--isolated` and a fixed viewport (`.kiro/settings/mcp.json`). `.playwright-mcp/` holds 8 page snapshots and a console log from 2 Dec 13:21-13:47 UTC, which match the 5 screenshots. The only console error on the live site was a `favicon.ico` 404.

## Weaknesses and problems

### Must fix before 4 Dec (docs and evidence only; none of these is a feature)

**1. High: the Kiro write-up contradicts the repo.** Evidence:
- `KIRO_LOG.md:42` and `README.md:92` say "MCP not used". The uncommitted `.kiro/settings/mcp.json` configures Playwright MCP, and it produced the screenshots.
- `KIRO_LOG.md:38` says "Task 15 (R8, report export) is not built". `9682cb9` built it, and `tasks.md` marks 15.1 `[x]`.
- `KIRO_LOG.md:3` says "Screenshots are not taken yet".
- `KIRO_LOG.md:44` and `README.md:89` list the properties as "P1-P8, P11-P13". P15-P17 exist in `tests/property/test_assumed_p15.py`, `test_assumed_p16.py` and `test_assumed_p17.py`.
- `README.md:86` says "R1-R9", "P1-P14" and "15 tasks". The spec now has R10, P15-P17 and 17 tasks.
- `requirements.md:17` still says "R1.x through R9.x ... P1-P8".
- `KIRO_LOG.md:24` lists the hooks row as "(uncommitted)", but they were committed in `5afc82a`.

The timeline ends at `a2e59aa` (1 Dec 10:56). These commits have no row:
- `5afc82a`: hooks and the log itself.
- `9682cb9`: task 15 export, the visual hierarchy and severity breathing.
- `397a2b9`: the Hugging Face Docker backup. It is now being removed in the working tree (`README_HF.md` deleted, README backup line dropped), and the log should say why.
- `a671889`: R10 assumed-latest with P15-P17, `docs/fog-baseline.md`, `scripts/measure_fog.py` and the R2.12 UTC fix (task 16).
- `3f99a61`: the manylinux2014 / glibc 2.17 decision.
- 2 Dec: the Playwright MCP session.

The last test count in the log is 945, and 1095 tests are collected now. A judge who reads "MCP not used" next to an `mcp.json` will distrust the rest of the log.

*Fix:* add six timeline rows, correct the six statements above and commit `mcp.json`. *Effort:* 45-60 min.

**2. High: there is no video, and the README hero image is broken.** `README.md:14` says "Video: placeholder: not recorded yet". `README.md:10` points to `docs/screenshots/autopsy-table.png`, which does not exist (`Test-Path` returns False), so GitHub shows a broken image. I believe Devpost requires a demo video (guessing; check the rules). The Costume score depends on the heartbeat and breathing motion, which screenshots cannot show.

*Fix:* copy `docs/reviews/round2/screens/02-patient.png` to `docs/screenshots/autopsy-table.png` (5 min). Record a 2-3 minute video following the core journey: summon, torn artery, drawer, Suggest a cure, Operate, Compare A vs B, report (2-3 h).

**3. High (credibility; the cause is possible, not confirmed): the "Co-Authored-By: Claude Opus 5.5" trailer is unexplained.** Fifteen of the 25 commits carry the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. That is every commit from `f8216e2` (30 Nov 15:32) to `3f99a61` (`git log --format="%h|%(trailers:key=Co-Authored-By,valueonly)"`). `KIRO_LOG.md:28` says "Kiro IDE for everything". I could not determine whether Kiro writes this trailer when Claude Opus 5.5 is the selected model. A judge running `git log` may read it as a different tool doing the work.

*Fix:* add one true sentence to KIRO_LOG naming the model selected in Kiro and where the trailer comes from. If another tool was used for any commit, disclose which commits and what it did. *Effort:* 10 min.

**4. Medium: no hook has been shown firing inside Kiro.** `KIRO_LOG.md:36` says: "Both scripts were run by hand... The hooks were added at the end of the project". Two further gaps:
- The docs say "Manual editor changes do not trigger File Create, File Save, or File Delete hooks". The tests hook therefore fires only on agent writes, but its description says "When an app/**/*.py ... file is saved" (`run-related-tests.json`).
- `uv.lock` is rewritten by the `uv` process, not by the agent's file tool, so the self-autopsy hook's `uv.lock` matcher will likely never fire. Only agent edits to `pyproject.toml` will trigger it.

*Fix:* have the Kiro agent edit one `app/` file in the IDE and capture the hook output from the Agent Hooks panel or chat (a screenshot and one log row). Change both descriptions to say "when the agent saves". *Effort:* 20-30 min.

**5. Medium: the steering and spec bookkeeping have drifted.**
- `structure.md` (last changed `d3bffb5`, 23 Nov) omits `app/assumed.py`, `cache.py`, `visual.py`, `surgery/plans.py`, `surgery/suggest.py` and `surgery/versions.py`.
- `tech.md` (last changed `0fea725`) does not mention manylinux2014 / glibc 2.17 or `--platform manylinux2014_x86_64`, so it disagrees with the README Security notes and `3f99a61`.
- `tasks.md` leaves 2.2 (P1), 2.3 (P2) and 2.6 (R1.3 limits) unchecked, although `tests/property/test_validate_properties.py` and the R1.3 tests in `tests/unit/test_validate.py` exist. 2.4 (P9), 2.5 (P10), 4.4 (P14) and 4.5 are honestly open, and 1.3 has no dedicated models test file.

Steering that no longer matches the code weakens the claim that it guides the agent.

*Fix:* update `structure.md` and `tech.md`, tick the tasks that are done and fix `requirements.md:17`. *Effort:* 30 min.

**6. Low-Medium: `docs/self-autopsy.md` was hand-edited although it presents itself as generated.** `3f99a61` changed the "Analysed for" line to add "(manylinux2014 / glibc 2.17)" but kept "Generated 2026-12-01 11:25 ... in 10.2 s". This document is supposed to be hook output, and it also shows no timezone, although R2.12 says all shown times are UTC.

*Fix:* re-run `python -m uv run python scripts/self_autopsy.py` (about 10 s) and commit the result. *Effort:* 5 min.

**7. Low: R7.5 has no test that cites it.** R7.5 ("compare up to three candidate operations side by side") is built as Plan A/B, but no test cites it, and `tests/unit/test_theatre_api.py` cites no R-ids at all. R10.6 (under 10 s cold) is cited only in a comment (`tests/unit/test_assumed_graph.py:382`) and a sample-validation test (`tests/unit/test_validate.py:445`). It has no timing assertion. The evidence is in `docs/fog-baseline.md`, and the log should point there.

*Fix:* add "Validates: R7.5" docstrings to the theatre tests. This is a test-only edit, so it is acceptable under the freeze. *Effort:* 10 min.

### Nice to have

- **Low: make the Playwright MCP use repeatable.** Add a manual steering file such as `/live-smoke`, which tells Kiro to warm the Render URL, run the core journey through Playwright MCP, check the console and save screenshots. This turns a one-off into a workflow. Add `.playwright-mcp/` to `.gitignore`, because it is currently untracked clutter. *Effort:* 30 min. This is new tooling, not a product feature.
- **Low: add a `PostTaskExecution` hook.** It would run the related tests after each spec task, the clearest link between hooks and the spec workflow. The docs list it for IDE and CLI V3. Adding it now only shows intent unless you also run one task with it, so log it honestly. *Effort:* 15 min.
- **Low: hook cost.** Saving any module that `app.main` imports runs about 12 files and 25 s. A new module with no tests falls back to the whole suite (194 s according to `KIRO_LOG.md:33`), within the 300 s timeout but slow for a save hook. You could fall back to "no related tests" instead of the full suite. *Effort:* 15 min.
- **Low: steering inclusion.** None of the five main steering files has front matter, so all of them, including the 14 KB `apis.md`, are always included. `inclusion: fileMatch` on `app/metadata.py|osv.py|surgery/versions.py` would show you know the feature and would save context. *Effort:* 10 min.
- **Low: favicon 404.** A favicon would remove the only console error on the live site. It is a static asset, so it is harmless under the freeze. *Effort:* 5 min.
- **Unused Kiro features: do not add them for show.** Powers, custom agents and the CLI would each be a shallow addition two days before submission, and a judge can tell. The one cheap and honest addition is the `PostTaskExecution` hook above. Say plainly in the log that powers and custom agents were not used and why, as `KIRO_LOG.md:30,46` already does.

## Would a judge count Playwright MCP as real MCP use?

Today, probably not, because the README and the log both deny it and `mcp.json` is uncommitted. The use itself is real: there are page snapshots and a console log in `.playwright-mcp/` dated 2 Dec, and five screenshots that match them. It is also legitimate, since an agent drove Chrome against the deployed app for visual QA, including a 390 px mobile check. It is thin, though: one session, used for capture rather than to find and fix a bug.

It becomes convincing with these four steps:
1. Commit `mcp.json`.
2. Move the screenshots to `docs/screenshots/` and use them in the README.
3. Add a KIRO_LOG row: date, server and version, what Kiro did (warmed Render, ran the journey, checked 390 px, read the console), and what it found (a favicon 404 and no JS errors).
4. Optionally, add the `/live-smoke` steering file so it can be repeated.

The point to make in the write-up is that MCP let Kiro check the live deployment, not only the local test client.

## How we used Kiro (Devpost paragraph, true once fixes 1-3 are done)

> PostMortem 2.0 was built spec-first in Kiro IDE. The requirements-first spec workflow turned our brief into `requirements.md` (R1-R10, EARS acceptance criteria with stable ids), `design.md` (architecture and correctness properties P1-P17) and `tasks.md` (17 tasks with checkpoints), and Kiro's task-execution sub-agent ran the tasks one at a time. Tests cite the criteria they check. Thirteen Hypothesis files cover P1-P8, P11-P13 and P15-P17, and P7 found two line-ending bugs in manifest editing that hand-written tests had missed. Six steering files keep the agent honest. `principles.md` defines terms such as "constraint pass" and "known OSV finding", so every verdict carries an honesty line. `apis.md` records the real PyPI and OSV response shapes; we wrote it after generated code called PyPI's latest-release endpoint and read a field that does not exist. Two agent hooks run only the tests related to a saved file, found by tracing imports (179 tests in about 25 s for `report.py`), and re-run a "self-autopsy" of PostMortem's own `uv.lock`. Kiro reviewer sub-agents judged the build in two rounds, and round one drove the fixes in `d98824d` and `a2e59aa`. On the last day, the Playwright MCP server let Kiro drive Chrome on the live Render site and capture the screenshots shown here. The dated log with commit hashes is in `docs/KIRO_LOG.md`.

(This is about 230 words. Add one sentence naming the model once issue 3 is confirmed. Do not claim a hook fired in Kiro until issue 4 is done.)

## Top 5 actions, ordered by score impact per hour

1. **Make KIRO_LOG and README true** (issue 1, plus issue 3's model sentence): add six rows, fix six statements, commit `mcp.json`. 1 h. This affects criterion 2 directly.
2. **Fix the broken README image and promote the screenshots** (issue 2, first half, plus the MCP log row): 15 min.
3. **Show one hook firing in Kiro and correct the hook descriptions** (issue 4), and re-run the self-autopsy (issue 6): 35 min.
4. **Fix steering and spec drift** (issue 5) and add R7.5 citations (issue 7): 40 min.
5. **Record the demo video** (issue 2, second half): 2-3 h. It costs the most, but it is probably required and it is the only way judges see the motion the costume depends on.

## Estimated score after these actions

| Criterion | Now | After |
|---|---|---|
| Potential value | 3.8 | 4.0 (the video shows the full journey) |
| Implementation of Kiro | 3.9 | 4.4 (the write-up matches the repo, hooks proven, MCP logged) |
| Quality and creativity of the idea | 4.0 | 4.0 |
| Costume Contest | 4.0 | 4.2 (motion visible on video) |
| **Overall (equal weights)** | **3.9** | **about 4.15** |
