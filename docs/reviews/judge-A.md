# Judge A review: PostMortem 2.0

Reviewer lens: potential value, idea quality, the "under 2 minutes" judge test, submission completeness and demo risk.
Scope: `d3bffb5..93430e2` plus the working tree. `git status` shows no uncommitted changes.
Reviewed on 30 Nov 2026, 22:20 BD time, about 4 days before the deadline (5 Dec 04:00 BD).

What I ran:
- `python -m uv run pytest -q`: **879 passed, 1 failed** (Property 7, see bug B1).
- The real demo pipeline in-process (`TestClient(create_app())`) against live PyPI, OSV and pip, with a cold cache in `%TEMP%`. The graph took 8.5 s. One conflict, 5 vulnerable organs, 2 unknown, 2 healthy. Four resolver runs took 1.6 to 2.6 s each. The results are under "Demo risk" below.

What I could not verify: how the page looks in a browser (I read the CSS and JS but did not render it), any Render deployment, whether the GitHub repo is public, the official 2026 rules text (it returns 403, so the rubric below is reconstructed), and the event start date.

---

## 1. Scores

| Criterion | Score (1-5) | Rationale |
|---|---|---|
| Potential value | **3** | The diagnosis is real and honest: per-edge evidence, conflicts, alias-deduplicated OSV findings and Unknown shown as fog (`app/graph.py`, `app/osv.py`, `app/static/js/drawer.js`). It beats pip-audit plus pipdeptree on explaining a problem. However, the feature that sets it apart, simulating a fix, exists only as an API (`app/main.py:688`). No UI calls `/operations`, and the conflict drawer tells the user to "upload the edited manifest" by hand (`drawer.js:191-192`). |
| Implementation of Kiro | **3** | The spec is strong: EARS requirements with stable IDs, a design, and tasks mapped to properties P1-P14 (`.kiro/specs/postmortem/*`). There are five steering files, and `apis.md` was written to correct a PyPI field Kiro had invented (commit `2921632`). But there are no hooks (the GhostText hook was deleted in `5230c24`, and the two hooks planned in `docs/plan/05-kiro-start-guide.md` Step 4 were never added), no MCP and no powers. `docs/KIRO_LOG.md` is an empty table, and the `tasks.md` checkboxes are out of sync (2.2 and 2.3 are unchecked, but `tests/property/test_validate_properties.py` exists). |
| Quality / creativity of idea | **4** | Every part of the metaphor maps to a data value: organ = package, torn artery = specifier violation, fog = no evidence, ECG = overall state (`app/visual.py`). The "Unknown is never green" and "constraint pass is not runtime" rules are a distinctive, honest angle (`.kiro/steering/principles.md`). It is not wholly new, since graph visualisers exist. The "surgery before you change it" half is not visible yet. |
| Costume Contest (UI) | **4** (unverified visually) | From the code: Pirata One and Spectral fonts, CSS grain and vignette, a candle loader, an SVG ECG with four data-driven rhythms, breathing organs, drifting fog, pulsing torn arteries, and a legend rendered from the same table that drives the classes (`index.html:119-136`, `app.css`, `graph.js`). Reduced motion, contrast and keyboard support are handled. Severity does not change the pulse (`visual.py:50`), and the planned climax ("The patient survives" + a calm heartbeat) has no screen. |

**Overall estimate today: about 3.4 / 5.** With a working Operate/Compare panel, a live URL, a Kiro write-up with hooks, and the video, I would expect about 4.0-4.2.

**Category fit: strong.** The brief says the costume must make the app more useful, and that is the project's core design rule: every visual effect is generated from `VISUAL_LANGUAGE` and explained in the legend. The risk is that the costume currently stops at diagnosis. The most theatrical and most useful moment (operate, then the patient survives or dies) is not on screen.

---

## 2. Bugs and correctness problems

### B1. Test suite is red: Property 7 fails on a CRLF manifest (medium)
- **Where:** `app/surgery/operations.py:149` (`newline = _newline(text)` is computed per operation) together with `:160-163` (removing the last line returns `""`).
- **Reproduce:** `python -m uv run pytest tests/property/test_operations_p7.py`. The falsifying example is `original='Flask\r\n'` with `remove_pin Flask` then `set_pin Flask ==1.0`. The output is `'flask==1.0\n'`: the intermediate text is empty, so the second operation falls back to LF and the CRLF line ending is lost.
- **Why it matters:** "Any after scenario must state exactly which lines changed" (product.md), and P7 is the property that proves it. A judge who runs the tests sees red.
- **Fix:** compute the newline once from `original_text` in `build_edited_manifest` and pass it into `apply_operation(text, op, newline)`. Do not recompute it from the intermediate text.

### B2. Line numbers are 0-based, and the UI prints the prefix twice (high: visible on the first bad upload)
- **Where:** `app/validate.py:93` (`enumerate(lines)` starts at 0), the messages at `:117` and onwards (`f"Line {line_idx}: ..."`), and `app/static/js/app.js:177-180` (`"Line " + e.line_number + ": " + msg`).
- **Reproduce:** validate `"-r base.txt\nflask==0.12.2\nFlask==1.0\n"`. I got `0 | Line 0: pip option not allowed` and `2 | Line 2: duplicate of line 1`, while an editor shows lines 1, 2 and 3. The landing page then renders "Line 0: Line 0: pip option not allowed: -r base.txt...".
- **Why it matters:** R1.2 says "name the offending line". The tool names the wrong line, in an app whose first principle is "evidence over assumptions".
- **Fix:** use `enumerate(lines, start=1)`, drop the `Line N:` prefix from `message` (the UI already adds it), and update `tests/unit/test_validate.py:170,483-484`. Check `operations.py` `refusals()`/`fresh`, which index `splitlines()[e.line_number]`: they need `- 1`.

### B3. Root requirements ignore their own environment marker (medium)
- **Where:** `app/graph.py:148-155`. Pass 1 adds every root and fetches its metadata and OSV without calling `marker_applies(req.marker)`.
- **Reproduce:** `pywin32==306; sys_platform == "win32"`. `marker_applies` returns `False` for the Linux target, but the node still appears in the Linux graph with its OSV findings. Meanwhile pip (`worker.py`) evaluates the same marker on the host, so the declared graph and the resolver disagree.
- **Fix:** in pass 1, when `req.marker` does not apply to the target, either skip the root or add it with a "marker excludes target" note and no fetches. Add an example to P11.

### B4. Clicking a torn artery does not open evidence (medium for the demo)
- **Where:** `app/static/js/graph.js:625`. Selecting an edge only calls `PM.announce(...)`, and only `tap` on a node opens the drawer (`:624`).
- **Why it matters:** the core journey is "click a torn artery, then read the evidence" (product.md), and task 12.2 says "click/keyboard-activate node or edge". A judge will click the red line first.
- **Fix:** on `tap` of an edge with `conflict === true`, dispatch `postmortem:organ-open` for the required node (urllib3) and scroll to its "Torn arteries" section.

### B5. `fetched_at` shows the time of analysis, not the time of fetch (low)
- **Where:** `app/metadata.py:254, 429, 556` and `app/osv.py:515` use `datetime.now()` even on a cache hit. `cache.py` stores the real `fetched_at` but does not return it.
- **Why it matters:** the drawer's "Fetched at" claims a fresh fetch that did not happen. It is a small dent in "evidence over assumptions". The timestamps are also naive (no timezone).
- **Fix:** return `(payload, fetched_at)` from the cache getters and use that value. Emit timezone-aware UTC.

### B6. The Severity → pulse rule in the Visual Language table is not implemented (low, but it is a costume claim)
- **Where:** `app/visual.py:50` uses a fixed `breath_ms: 3200` for every vulnerable organ. `requirements.md` says "pulse speed by severity".
- **Fix:** take the highest known severity of the node and map it to a period (CRITICAL 1400, HIGH 2200, MODERATE 3200, LOW 4500 ms). Keep unknown severity grey at 5000 ms, and mirror the rule in `visual.js`. The parity test already exists (`tests/unit/test_visual_js_parity.py`).

### B7. `/operations` accepts an unbounded body and has no throttle (low)
- **Where:** `app/main.py:697` calls `await request.json()` with no cap. `worker.py:66` allows 2 pip slots, and every other request waits in a worker thread.
- **Why it matters:** two or three judges (or a crawler) running operations at once on a 0.1-CPU Render instance can push others past the 60 s timeout. Unverified on Render.
- **Fix:** reuse `_read_capped_body(request, 8 KB)`. Return 429 "the surgeon is busy" when both slots are taken, instead of queueing.

### B8. Small inconsistencies (low)
- `GET /api` (`main.py:606-617`) does not list `/operations`.
- `LICENSE` line 3 reads "Copyright (c) 2026 GhostText contributors". That is a leftover from the abandoned idea in the first commit, and judges checking the license or the "new work" rule may ask about it.
- In `tasks.md`, items 1.3, 2.2 and 2.3 are unchecked although some of those tests exist. P9, P10 and P14 have no tests at all (no matches in `tests/`).

---

## 3. Weaknesses against the rubric (ordered by score gained per hour)

| # | Weakness | Impact on score | Fix | Effort |
|---|---|---|---|---|
| 1 | **The LICENSE copyright names GhostText**, and the first commit contains `_archive/ghosttext` | Avoids a "new work / OSI license" question that could disqualify | Change the copyright holder. In the write-up, add one sentence: "GhostText was an idea abandoned on 23 Nov; no code was carried over." | 0.1 h |
| 2 | **No Kiro hooks committed** | Kiro +0.5 | Add the two hooks already designed in `05-kiro-start-guide.md` (run pytest on save; self-autopsy of `pyproject.toml`). Use them once each and screenshot the result. | 1 h |
| 3 | **Red test suite and wrong line numbers** (B1, B2) | Credibility for Value and Kiro. "The PBT found a real CRLF bug" also makes a good write-up story | Apply the fixes above, then mention in the write-up that P7 caught B1 | 1 h |
| 4 | **The Operate/Compare verbs are invisible** (no UI for `/operations`) | Value +1, Costume +0.5, Idea +0.5. This is the tagline | Add a "Surgery" section to the drawer of a conflict node. Offer 2-3 preset candidates built from the conflict, e.g. A = `set_pin urllib3 ==1.23` and B = A + `remove_pin` for each Unknown sdist-only pin. Show side by side: the diff (`unified_diff` already exists), the verdict, the resolver message, and resolved versions next to the pins. On success, set the ECG to calm and show "The patient survives: constraints satisfied - runtime not tested". | 5-7 h |
| 5 | **Torn artery is not clickable** (B4) | Smoother 2-minute test (Costume and Value) | Edge tap opens the drawer | 0.5 h |
| 6 | **Severity does not move the pulse** (B6) | Costume +0.25 ("decoration serves decision") | Map severity to breath period | 1 h |
| 7 | **No write-up; README is "work in progress"; KIRO_LOG is empty** | Kiro +0.5 to +1 (judges score what they can read) | The README needs: what it does in 3 lines, a screenshot or GIF, the live URL, how to run (`uv sync`, `uv run uvicorn app.main:app`), the principles, and the known limits. The Kiro write-up should cover: spec → tasks → PBT, the `apis.md` steering that fixed invented PyPI fields, `prereleases=True` in `graph.py:248` (if P5 found it, say so; unverified), hooks, and the perf commit "42 s → 0.3 s" (`af311b4`). Answer every question listed in `KIRO_LOG.md`. | 2-3 h |
| 8 | **The compare view does not flag what changed** (when the fix works, it silently jumps MarkupSafe 1.0 → 3.0.4 and itsdangerous 0.24 → 2.2.0) | Value +0.5. It shows the "constraint pass ≠ runs" principle in action | In the compare panel, list "major version jumps" (old pin vs resolved), plus OSV counts before and after (both are already in the response). Jinja2 2.10 with MarkupSafe ≥ 2.1 likely fails at import (`soft_unicode` was removed), so the honest label earns its place. That claim is likely but not tested here. | 1.5 h |
| 9 | **No report export** (task 15; `report.md` is listed in tech.md) | Value +0.25 | After items 1-7 only: build the Markdown client-side from the graph payload and the compare results ("Copy surgical report"). Or implement `report.py` from `SurgeryReport`. | 2-3 h |
| 10 | **Unpinned transitives are all fog** (hand-written requirements files are mostly fog) | Value: a judge's own file may look empty | In the landing hint and README, say "works best on `pip freeze` output". Optionally offer "resolve with pip, then analyse" using the existing worker. | 0.5 h (docs) / 4 h (feature) |

---

## 4. Demo risk and submission completeness

### Demo risk (verified locally)
- **The sample patient makes the resolver fail for a reason other than the conflict.** I ran the baseline, `set_pin urllib3==1.23` and `remove_pin urllib3`, and all three returned "The patient does not survive". The cause each time was `No matching distribution found for markupsafe==1.0`: with `--only-binary=:all:`, the sdist-only pins in `samples/legacy_flask_requests.txt` (lines 5-6) fail before pip ever reaches the urllib3 conflict. Only `remove_pin markupsafe` + `remove_pin itsdangerous` + `set_pin urllib3==1.23` survives. product.md says "pip reports ResolutionImpossible" for the demo, which is not what this pip setup reports. **Use this as the story:** "the obvious fix still dies, and here is the hidden second wound". Script it, and make preset candidate B produce the surviving combination.
- **Render free tier.** The instance sleeps when idle (wake time is typically tens of seconds; unverified here). The filesystem is ephemeral, so `~/.postmortem/cache.db` is empty after every restart, which means a cold analysis (8.5 s locally, longer from Render). The UI copes with up to 150 s (`app.js:26`). Mitigations:
  - Have the app warm the sample patient's cache at startup in a background task.
  - Ship a pre-seeded cache DB for the sample, or point `POSTMORTEM_CACHE_DB` at a committed snapshot.
  - Ping the URL every 10 minutes (UptimeRobot or a cron job) from 3 Dec to the end of judging, if Render's terms allow it.
- **The resolver on Render is unverified.** `worker.py` clears the environment to `PASSTHROUGH_ENV` (no `PATH` or `HOME`). That works on Windows, but test it on Linux: pip needs a writable cache dir (`/tmp`, fine) and must not need `HOME`. Do one live `/operations` call right after deploying. If it fails, follow tech.md and show clearly labelled recorded cases.
- **No deploy config.** The repo has no `render.yaml`, `Procfile` or documented start command. Render needs something like `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and Python 3.12 (`.python-version` exists).
- **Google Fonts** load from an external CDN (`index.html:8-10`). If the CDN is blocked, the Georgia fallback is fine.

### Submission checklist status
| Item | Status |
|---|---|
| Working public app URL | **Missing.** No deploy config. |
| Public GitHub repo with an OSI license | Remote `github.com/Foysal348/Postmortem-2.0`; whether it is public is unverified. MIT license present, but **wrong holder** (GhostText). |
| `.kiro/` at the repo root, not gitignored | **OK.** 10 files tracked; `.gitignore` does not exclude it. |
| Public YouTube demo under 3 minutes | **Missing.** The script in `docs/plan/04-schedule-and-demo.md` has a 1:10-1:50 scene ("The patient survives") that needs the Operate UI. |
| Text description + Kiro write-up | **Missing.** README is WIP and KIRO_LOG is empty. |
| New work within the event | Commits run from 23 Nov to 30 Nov 2026. The event start date is unverified. Explain the GhostText archive. |

---

## 5. The 5 things to do before submission, in order

1. **By 2 Dec (freeze): build the Operate/Compare panel and make the clicks work.** Add a Surgery section to the drawer with 2-3 preset candidates (A: `set_pin urllib3==1.23`; B: A + `remove_pin` markupsafe and itsdangerous). Show the diff, verdict, resolver message, resolved-vs-pinned versions, and a calm ECG plus "The patient survives: constraints satisfied - runtime not tested" on success. Make the torn artery clickable (B4). About 6-7 h.
2. **Make the suite green and fix the visible bugs (1 h):** B1 (CRLF/P7), B2 (1-based line numbers, single prefix), and the LICENSE holder. Update the `tasks.md` checkboxes.
3. **Deploy to Render on 2 Dec and harden the demo (2-3 h):** add a start command, warm the sample cache at startup or ship a seeded cache, set up a keep-alive ping, and make one live `/operations` call on Linux. Then check the URL in a private window after it has slept for 20 minutes.
4. **Add the Kiro evidence (3-4 h):** commit the two hooks from `05-kiro-start-guide.md` and use them, fill in `KIRO_LOG.md` with screenshots, and write the README and Kiro write-up (spec → PBT caught a real bug → steering `apis.md` → hooks → perf).
5. **Record and publish the video (under 3 minutes, public) and submit early on 4 Dec.** Script it around the "first fix still dies (sdist-only MarkupSafe), second fix survives, label says runtime not tested" moment. Show fog and alias dedup as honesty features, then about 25 s of Kiro. Check every link on the Devpost form.
