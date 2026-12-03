# Judge B, round 3: PostMortem 2.0 (Kiroween 2026, Costume Contest)

Focus: implementation of Kiro, and whether the Kiro evidence is true. I read every task in `.kiro/specs/postmortem/tasks.md` (not the dependency-graph JSON at the end) and skimmed `requirements.md`. I read every steering file's front matter, the three hook files, `scripts/hooks/run_related_tests.py`, `.kiro/settings/mcp.json`, `docs/KIRO_LOG.md`, README "How Kiro was used" (README.md:96-108) and DEVPOST "How I built it" (docs/DEVPOST.md:36-48). I checked them against `git log`, `git status`, the official hook docs, a test collection run, one hook-script run and two of the round-3 screenshots. I did not read any other review and did not run the full suite.

Rubric caveat: the Devpost rubric is reconstructed. I assume four criteria: potential value, implementation of Kiro, quality and creativity of the idea, and (for this category) the costume. Weights are my guess: Value 20 %, Kiro 30 %, Idea 20 %, Costume 30 %.

**Verdict**: NEEDS_CHANGES. The Kiro evidence is mostly true and unusually well documented. But the public repo would currently show none of task 18, and several numbers and claims in the write-up are stale or overstated.

## Scores

| Criterion | Score | One line |
|---|---|---|
| Potential value | 3.8 | Real pain (rehearse a dependency change before touching the repo) with honest evidence; limited to `requirements.txt`, and curated plans exist only for the demo patient. |
| Implementation of Kiro | 4.3 | The spec has 11 requirements and 18 tasks, all ticked; steering uses all three inclusion modes; three hook files use the valid v1 schema; the MCP use is real; all 17 properties have tests. Held back by uncommitted evidence, no captured in-IDE hook run, and a task-runner claim the Kiro metadata only partly backs. |
| Quality and creativity of the idea | 4.2 | "Surgery before you change" plus honest labels ("Constraints satisfied - runtime not tested", Unknown fog, inconclusive) is a distinct take on pip-audit and pipdeptree. |
| Costume Contest | 4.3 | The costume encodes data: torn red artery = conflict, green glow = OSV, grey fog = Unknown, severity also as text (screens/02-patient.png). One screenshot was taken mid-run and shows a panel background glitch. |
| **Overall (20/30/20/30)** | **4.2** | 0.76 + 1.29 + 0.84 + 1.29 = 4.18 |

## What I verified, and what held up

**KIRO_LOG dates and hashes.** Every hash in the timeline matches `git log --date=iso`, with dates and times to the minute: `d3bffb5` 23 Nov 23:43, `1d4f5d0` 24 Nov 01:44, `67a078d`/`0fea725` 26 Nov 01:02/01:34, `524910a`/`2921632` 30 Nov 12:16, `c4a4977` 12:34, `f8216e2` 15:32, `3790d09`→`e48e481` 16:47-18:20, `77ad269` 19:41, `af311b4` 21:21, `93430e2` 22:02, `d98824d` 1 Dec 09:30, `a2e59aa` 10:56, `5afc82a` 15:33, `9682cb9` 19:32, `397a2b9` 20:05, `a671889` 2 Dec 11:13, `3f99a61` 15:55. The log leaves out only `5230c24` ("Remove old archive"), which does not matter. `git show 1d4f5d0:.kiro/specs/postmortem/tasks.md` has 15 top-level tasks, as claimed. The current file has 18, with 0 unticked. `d3bffb5` added the four steering files and `requirements.md` together.

**Spec is genuine Kiro output.** `.kiro/specs/postmortem/.config.kiro` records `workflowType: requirements-first`. `tasks.meta.json` holds Kiro's PBT run records (`pbtResults`, status `passed`, timestamps from 30 Nov 06:25 UTC to 3 Dec 01:57 UTC). A judge cannot fake these without effort, and they are the strongest proof that the task runner was used. `requirements.md` has Requirement 1-11 headings (R1-R11, matching the claims). Tasks cite R-ids, and property tasks say "Validates: Requirements x.y".

**Steering.** There are seven files, as claimed. Four are always included (no front matter): `product.md`, `tech.md`, `structure.md`, `principles.md`. `apis.md` uses `inclusion: fileMatch` with four paths (apis.md:1-4). `self-autopsy.md` and `live-smoke.md` use `inclusion: manual`. Using all three modes on purpose is good practice. The `apis.md` story (invented `files` key and latest-release endpoint fixed in `2921632`) is the best Kiro anecdote in the write-up, and the commit message "pinned-version bug pending" on `524910a` backs it.

**Hook format.** I fetched https://kiro.dev/docs/hooks/types and https://kiro.dev/docs/ide/whats-new-v1/hooks/. Standalone hooks live in `.kiro/hooks/*.json` with `version: "v1"`, `hooks[].name/trigger/matcher/action`. `PostFileSave` and `PostTaskExec` are the documented trigger names, Manual hooks cannot be created in the IDE, and manually included steering is the documented IDE replacement. All three files match this schema, and the descriptions state these limits correctly (run-related-tests.json, self-autopsy.json). The log says "three hook files with four hooks", which is right.

**Hook script run.** `python -m uv run python scripts/hooks/run_related_tests.py tests/unit/test_models.py` printed `tests/unit/test_models.py -> itself`, `Ran 1 target(s) in 2.9 s`, `25 passed in 0.78s`, exit 0. Wall time was 6.7 s including `uv` start-up. My first attempt returned no output and exit -1 (it looked interrupted). The second, with stdin redirected from NUL, worked. I put this down to my shell, not the script.

**Properties.** All 17 have a test that names them: P1/P2 `test_validate_properties.py`, P9/P10 `test_validate_p9_p10.py`, P14 `test_external_failure_p14.py`, P15-P17 `test_assumed_p15/16/17.py`, and the rest one file each. That makes 15 test files plus `__init__.py`, as claimed.

**Traceability** (by grep for the citation; I did not re-read every assertion):
- R7.6 is cited in `tests/unit/test_surgery_inconclusive.py:2` ("An inconclusive surgery through the API and the report (task 18.2, R7.6)"), `test_worker.py` and `test_models.py`.
- R10.4 is cited in `tests/property/test_assumed_p15.py:2` and five unit files (`test_visual.py`, `test_visual_js_parity.py`, `test_assumed_ui_js.py`, `test_visual_hierarchy.py`, `test_models.py`).
- R11.1 is cited in `tests/unit/test_hardening.py:2-4` and `:46` (the "right-most X-Forwarded-For hop" section).
- R2.12 is cited in `test_utc_timestamps.py`, `test_report.py` and `test_models.py`.
- R9.4 is cited in `test_infection_colour.py`, `test_layout_js.py`, `test_patient_view_js.py` and `test_visual.py`.
- R6.3 is cited in `test_force_remove.py`.

**Trailer.** `git log --format=%(trailers)` shows exactly 15 commits with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`: every commit from `f8216e2` to `3f99a61`, and none before. That matches KIRO_LOG and the organiser's statement.

**MCP.** `.kiro/settings/mcp.json` pins `@playwright/mcp@0.0.86`, Chrome, `--isolated`, 1440x900. The git-ignored `.playwright-mcp/` folder has page snapshots from 2 Dec 13:21-14:55 UTC and 3 Dec 04:21-09:01 UTC. The round-3 screenshots (14:30-14:50 local = 08:30-08:50 UTC) line up with the 3 Dec 08:30-08:49 UTC snapshots, and the README screenshots (10:22-10:26 local = 04:22-04:26 UTC) line up with the 04:21-04:25 snapshots. The use is real and matches the organiser's account.

## Weaknesses and problems

### Must fix before 4 Dec

1. **High: task 18 and most Kiro extras are not in git (confirmed).** `git diff --stat HEAD` shows 59 tracked files changed (+2636/-392), and there are untracked files on top: `.kiro/hooks/spec-task-tests.json`, `.kiro/settings/` (the MCP config), `.kiro/steering/live-smoke.md`, `docs/DEVPOST.md`, `docs/VIDEO_SCRIPT.md`, `docs/reviews/round2/`. KIRO_LOG has four rows marked "(uncommitted at time of writing)". A judge cloning the repo today sees no MCP config, no PostTaskExec hook and none of R11. If it all lands as one commit on 4 Dec, the spec-driven story for task 18 turns into one large blob dated after the freeze. *Fix:* commit in 5-6 logical commits that follow the subtasks:
   - 18.1 hardening
   - 18.2-18.3 surgery and report
   - 18.4-18.6 UI and Plan C
   - 18.7 tests
   - 18.8 dependency upgrade
   - 18.9-18.10 Kiro and docs

   Ideally make these commits from inside Kiro, so they carry no Claude trailer. Then replace each "(uncommitted at time of writing)" with its hash. *Effort:* 45-60 min.

2. **Medium: stale test counts (confirmed).** `pytest --collect-only` reports **1266 tests collected**, and the organiser reports 1266 passed. The docs say 1240 in README.md:37 ("1240 are collected"), DEVPOST.md:46 ("1240 tests collected in total"), DEVPOST.md "Accomplishments" ("1240 tests") and the KIRO_LOG task-18 row ("1240 tests collected"). Judges who run the suite will see the gap. *Fix:* write "1266 tests (1266 passed on 3 Dec)" in all four places. *Effort:* 10 min.

3. **Medium: the hooks have never been shown firing in the IDE (confirmed, and admitted in KIRO_LOG).** KIRO_LOG says "No run of a hook inside the Kiro IDE has been captured as evidence yet." Every hook timing quoted (179 tests / 24.6 s for `report.py`, my 2.9 s) comes from running the script by hand. "Agent hooks" is a headline Kiro feature, so this is the biggest Kiro-score gap that can still be closed. *Fix:* in Kiro IDE, ask the agent to make a trivial edit to a test file. Screenshot the hook output in the chat or Agent Hooks panel, then do the same after one spec task (PostTaskExec). Save both in `docs/screenshots/` and add a KIRO_LOG row. *Effort:* 30-40 min.

4. **Medium (possible): PostFileSave may run the whole suite if the IDE sends no event on stdin.** `run-related-tests.json` calls the script with no argument. The script then reads the hook event from stdin (`run_related_tests.py`, `main`: `elif not argv and not sys.stdin.isatty()`). If stdin is empty, `saved_paths([])` finds nothing and the script runs **the whole suite** (1266 tests) on every agent save, within a 300 s timeout. The docs example passes the path as `{{filePath}}` in the command (whats-new-v1/hooks). I could not confirm what the IDE writes to stdin. *Fix:* check this during the capture in item 3. If stdin is empty, append `{{filePath}}` to the command (the script already accepts paths as arguments). Also make "no path found" fall back to the smoke test instead of the full suite. *Effort:* 15 min.

5. **Medium: "every task was run by the `spec-task-execution` sub-agent" is broader than the Kiro metadata shows (confirmed).** KIRO_LOG (row `1d4f5d0`) says "Every later task was run from this list, one task at a time, by the `spec-task-execution` sub-agent", and README.md:100 says "Each task was run by Kiro's task-execution sub-agent". `tasks.meta.json` has PBT records for 10 of 17 properties: P3-P8, P11, P12, P15-P17. It has none for P1, P2, P9, P10, P13 or P14 (tasks 2.2, 2.3, 2.4, 2.5, 4.4, 10.4). Task 18 is itself a batch of 47 review fixes grouped under subtasks. That looks like chat-driven work tracked in the spec, which is fine, but the claim should say so. *Fix:* "Tasks 1-17 were run from the task list; task 18 grouped the round-2 review fixes as subtasks, worked from chat and ticked in the spec." *Effort:* 10 min.

6. **Low: the trailer wording understates (confirmed).** DEVPOST.md:48 and README.md:106 say "for some commits". In fact the trailer is on **every** commit from 30 Nov 15:32 on (15 of 25 commits). KIRO_LOG says this precisely, the other two do not. "No code came from outside Kiro" cannot be verified, so precise numbers are the only defence. *Fix:* use the KIRO_LOG wording ("every commit from `f8216e2` on, 15 of 25") in README and DEVPOST. *Effort:* 5 min.

### Nice to have

7. **Low: R10 date (confirmed, minor).** README.md:100 says "R10 (1 Dec)", but R10 first appears in git in `a671889` (2 Dec 11:13). `tasks.meta.json` shows P16 passing on 1 Dec 15:27 UTC (21:27 local), so the work started 1 Dec. *Fix:* "R10 (drafted 1 Dec, committed 2 Dec)". *Effort:* 2 min.

8. **Low: self-imposed feature freeze (confirmed).** product.md says "Feature freeze: 2 Dec 2026", but Plan C and the after-surgery overlay (R7.7, task 18.6) were added 2-3 Dec. This is not a hackathon rule. A judge reading the steering may still notice. *Fix:* one KIRO_LOG sentence saying task 18.6 went past the freeze and why. *Effort:* 5 min.

9. **Low: MCP evidence is real but narrow, and the best parts are unpublished (confirmed).** The documented use is screenshots plus a smoke check. Two stronger facts are not in the write-up:
   - `.playwright-mcp/console-2026-12-02T14-53-13-255Z.log` shows Kiro also drove Chrome on kiro.dev (React errors from `kiro.dev/_next/...`), apparently to read the hook docs.
   - The favicon 404 seen through MCP on 2 Dec became fix P2-02 in task 18.4.

   `.playwright-mcp/` is git-ignored (.gitignore:11), so none of this is public. *Fix:* add one KIRO_LOG sentence on each, and commit one trimmed snapshot or console excerpt to `docs/mcp/`. *Effort:* 15 min.

10. **Low (likely): round-3 Compare screenshot shows a pending state and a background break.** `screens/04-compare-a-b-c.png` shows "In surgery: pip rehearses 10 operations…" with the Compare button disabled, so no A/B/C result is visible. The panel's background also stops about 360 px down while the content continues below. *Fix:* retake after the results arrive, and check the theatre panel's background or height at that width. *Effort:* 15-20 min.

11. **Low: unused Kiro features.** Powers, custom agents (`.kiro/agents`), Agent Skills, and the PreToolUse, UserPromptSubmit, Stop and PreTaskExec triggers are unused. The README says "Kiro powers and custom agents were not used", which is honest. A new hook or agent added on 3-4 Dec with no record of use would add little and could read as padding. The one honest addition is a doc-facts test (a **new feature**): it would fail when the README test count or R11 limits differ from the collected count or the constants in `app/main.py`/`app/metadata.py`, and could be run by a `Stop` hook. It would have caught item 2. *Effort:* 45 min. Optional.

12. **Low (possible): where the spec came from.** `d3bffb5` committed `requirements.md` together with `docs/plan/02-requirements-draft.md` and a research blueprint (`docs/plan/..._Deep_Research_Build_Blueprint_2026-11-23.md`). KIRO_LOG says the requirements-first workflow "turned the brief into" `requirements.md`, which fits. One sentence naming the planning docs as the input brief would answer a sceptical judge before they ask. *Effort:* 5 min.

## Top 5 actions by score impact per hour

1. Commit task 18 in logical commits (from Kiro, so no trailer) and replace "uncommitted" with hashes (item 1). About 50 min; Kiro +0.2 and protects every other claim.
2. Capture one PostFileSave and one PostTaskExec run in the IDE, and fix stdin vs `{{filePath}}` if needed (items 3-4). About 45 min; Kiro +0.2.
3. Correct the claims: 1240 → 1266, the task-runner wording, the trailer wording, the R10 date (items 2, 5, 6, 7). About 25 min; avoids a 0.1-0.2 credibility deduction.
4. Add the MCP facts (kiro.dev doc browsing, favicon fix chain) and one committed excerpt (item 9). About 15 min; Kiro +0.05-0.1.
5. Retake the Compare screenshot with results visible and check the panel background (item 10). About 20 min; Costume +0.1.

**Estimated score after these:** Value 3.8, Kiro 4.6, Idea 4.2, Costume 4.4. Overall 0.76 + 1.38 + 0.84 + 1.32 = **4.3** (from 4.2).
