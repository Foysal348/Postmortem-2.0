# Round 3 review summary: four independent judges

Date: 3 Dec 2026. Orchestrator's synthesis; the judges' own words are unedited in [judge-A.md](judge-A.md), [judge-B.md](judge-B.md), [judge-C.md](judge-C.md), [judge-D.md](judge-D.md) and [agent-summaries.md](agent-summaries.md).

How it was run:
- Four Kiro `semantic_reviewer` sub-agents, each with its own focus, told not to read earlier rounds or each other.
- The judges reviewed the working tree after task 18 (uncommitted at the time), served by a local server.
- Six screenshots were taken with the Playwright MCP.
- **Known flaw:** `screens/04-compare-a-b-c.png` was captured before Compare had finished, so judges B and D saw it mid-run. The complete capture is [docs/screenshots/compare-a-b-c.png](../../screenshots/compare-a-b-c.png): all three plans survive, and Plan C leaves 0 known OSV findings.

## Scores (1-5)

| Criterion | A | B | C | D | Mean | Round 2 mean |
|---|---|---|---|---|---|---|
| Potential value | 3.5 | 3.8 | 3.8 | 3.8 | 3.73 | 3.75 |
| Implementation of Kiro | 4.3 | 4.3 | 4.5 | 4.0 | 4.28 | 4.08 |
| Quality / creativity of the idea | 4.0 | 4.2 | 4.2 | 4.2 | 4.15 | 4.03 |
| Costume Contest UI | 4.0 | 4.3 | 4.1 | 3.9 | 4.08 | 3.93 |
| Overall | 3.9 | 4.2 | 4.2 | 4.0 | ~4.1 | ~3.9 |
| Estimated after their top 5 actions | 4.1 | 4.3 | 4.3 | 4.2 | ~4.2 | ~4.1 |

The round-1 overall mean was about 3.5. Judge C's full suite run gave 1266 passed.

## Where they agree

1. **Not committed or pushed (A, B).** Task 18 is in the working tree only. Render still serves `3f99a61`, and GitHub does not have the hero image, the MCP config, `DEVPOST.md` or the new tests.
2. **The after-surgery overlay contradicts the verdict (A, C, D).** Changed organs keep their pre-surgery status lines ("Vulnerable: HIGH", "Conflict + findings") while the Plan C card says 0 findings remain.
3. **`assumed` is set only from the required side (A, C).** A conflict whose requirer is at an assumed version is shown as definite (`app/graph.py:303-309`). A reproduced it with `pandas` and `numpy==1.21.0`, C with `flask` and `werkzeug==0.14.1`.
4. **Stale counts (A, B, C).** README, DEVPOST and KIRO_LOG say 1240 tests; there are 1266.
5. **No hook run inside the Kiro IDE captured (A, B).**
6. **No video yet (A).** The entry is not eligible without one.

## Other findings

- **C (bug):** a deeply nested JSON body raises `RecursionError` and returns 500, without the CSP header. The README claims every response carries it.
- **C (after the hackathon):**
  - possible memory peak from parallel 64 MiB wheel downloads;
  - no per-address limit on `/suggest` and `/versions`;
  - no memory or CPU limit on pip.
- **D (UI):**
  - at 390 px the after-surgery banner wraps to one word per line, with the button on top of the text;
  - the folded legend does not say that green means vulnerable;
  - Compare shows nothing until all plans finish;
  - copy polish: timestamp format, the target named three times, a lone "JSON" button, "5 Vulnerable" vs "7 organs with known OSV findings".
- **B (evidence wording):**
  - the trailer is on 15 of 25 commits, not "some";
  - "every task was run by the task-execution sub-agent" is broader than `tasks.meta.json` shows;
  - README gives the R10 date as 1 Dec, while git shows 2 Dec;
  - the save hook relies on stdin, and `{{filePath}}` is the documented way;
  - Plan C and the overlay came after the 2 Dec freeze;
  - the Kiro-through-MCP browsing and the favicon fix are not documented.
- **A:**
  - numpy 1.21.0 (likely no cp312 wheel) is not flagged in Diagnose;
  - PyPI version fetches are not retried (the one-off 502);
  - Simple API evidence is labelled `pypi-json`;
  - a 5-line cold analysis took 13.7 s.

## Status

Each round-3 finding and the task that dealt with it. Task 19 is in `.kiro/specs/postmortem/tasks.md`; its commit follows these docs.

Where they agree:
1. Not committed or pushed: the Kiro agent committed and pushed task 18 and the reviews on 3 Dec, 16:41-16:43 (`defa31d`, `d3be602`, `a336ba3`, `e31022d`, `866986f`, `4c07caa`). Task 19 is committed next.
2. Overlay contradicts the verdict: 19.4 (R7.8). Changed organs show "Conflict closed (simulation)" and the known OSV findings for the version pip picked.
3. `assumed` only from the required side: 19.3 (R4.3). Either side sets it; `assumed_side` and `requirer_version` name it, and Suggest a cure says so.
4. Stale counts: 19.5. README, DEVPOST and KIRO_LOG give 1377 collected tests.
5. No hook run inside the Kiro IDE: open (owner). 19.5 made the save hooks pass `"{{filePath}}"`.
6. No video: open (owner).

Other findings:
- C, deeply nested JSON gives 500 without CSP: 19.2 (R11.8). 400 or 422 now, and every 500 carries the security headers.
- C, memory peak from parallel wheel downloads: 19.2 (R11.7). At most 3 full wheel downloads at once.
- C, no per-address limit on `/suggest` and `/versions`: 19.2 (R11.7). 10 and 30 per minute per address.
- C, no memory or CPU limit on pip: 19.2 (R11.7). 1 GiB and 60 s CPU through `prlimit`, on Linux only.
- D, 390 px banner, folded legend colours, Compare progress, copy polish (timestamps, target named once, "Report (JSON)", header counts): 19.1.
- B, trailer, task-runner and R10 wording, `{{filePath}}`, the freeze, MCP browsing and the favicon fix: 19.5 (README, DEVPOST, KIRO_LOG, the hook files).
- A, numpy 1.21.0 not flagged: 19.3 (R2.13), the "No wheel for the target" marker.
- A, no retry after the one-off 502: 19.2 (R2.14), one retry for PyPI and OSV requests.
- A, Simple API evidence labelled `pypi-json`: not changed in code (the evidence sources are fixed in `tech.md`); README Limitations says so (19.5).
- A, 13.7 s cold analysis of 5 lines: no code change; README Limitations and DEVPOST say that cold time depends on the network (19.5).
- The mid-run Compare capture (`screens/04-compare-a-b-c.png`): `docs/screenshots/*.png` were retaken from the task-19 code on 3 Dec with the Playwright MCP (complete Compare A, B and C; no console errors or warnings).

Left for the owner:
- Record the video and add its link to README and DEVPOST.
- Capture one hook firing inside the Kiro IDE (an agent save under `app/` or `tests/`) and add the screenshot to `docs/screenshots/` and KIRO_LOG.
