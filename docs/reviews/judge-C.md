# Judge C review: PostMortem 2.0

Reviewer lens: Costume Contest UI, the demo journey, honesty of the copy, accessibility, front-end bugs.
Scope: `git diff d3bffb5..working tree` (18 commits, about 18k lines). I read the focus files in full and checked the API live against the dev server on 30 Nov 2026. I had no browser available, so statements about how the page looks are reasoned from the CSS and Cytoscape styles and are marked "unverified" where it matters.

The rubric is reconstructed (the official rules page returned 403). The three Devpost criteria and the Costume Contest wording below come from the brief I was given, not from the rules page.

## What I checked live

- `POST /api/patients/sample` then `GET /api/patients/{id}`: 11 organs, 9 vessels, 1 conflict (requests 2.19.0 needs `urllib3<1.24,>=1.21.1`, the file pins 1.24.1), 5 vulnerable, 2 Unknown (markupsafe 1.0 and itsdangerous 0.24, "No wheel found on PyPI"), 2 healthy. The GET took 0.19 s with a warm cache.
- `POST /force-remove {"package":"urllib3"}`: requests is the only organ impacted, the result is not incomplete, and it carries the label "Hypothetical removal from the declared graph - not a resolver run".
- `POST /operations` with only `set_pin urllib3==1.23` returned "does not survive" in 11.5 s. The cause is not the conflict: `markupsafe==1.0` has no cp312 wheel, and `--only-binary=:all:` refuses sdists. The resolver error includes a helpful "Hint:" line.
- Plan A (`urllib3==1.23`, `MarkupSafe==2.1.5`, `itsdangerous==1.1.0`) returned "The patient survives: constraints satisfied - runtime not tested" in 8.2 s. The diff changes exactly 3 lines. Deduplicated OSV findings go from 45 to 44 (urllib3 13 to 12).
- Plan B (`requests==2.20.0` plus the same two fog fixes) also survives, in 4.0 s, with 45 to 44 findings (requests 5 to 4, urllib3 stays at 13).
- 542 focus tests pass in 9.7 s (`test_page`, `test_accessibility`, `test_banner_state`, `test_layout_js`, `test_e2e_sample`, `test_visual_js_parity`).

Plans A and B are a ready-made Compare story: two different 3-line surgeries, both pass the constraints, and the OSV totals are the same while the trade-offs differ. None of this is visible in the UI today.

---

## 1. Scores

| Criterion | Score | Rationale |
|---|---|---|
| Potential value | 3 / 5 | Diagnosis is honest and evidence-backed: the drawer shows the source, URL and fetched_at for every claim (`drawer.js:120-127`), and Unknown is never shown as healthy (`visual.py` nodes/unknown). However, the differentiator in the tagline ("perform surgery before you change them") stops at Force Remove in the UI. `POST /operations` works (`main.py:676-760`) but nothing calls it, and the drawer still says "upload the edited manifest" (`drawer.js:191-193`). |
| Implementation of Kiro | 3 / 5 | Strong spec-driven trail: requirements, an 847-line design, 302 lines of tasks plus `tasks.meta.json`, five steering files (`principles.md` and `apis.md` are excellent), and Hypothesis properties P1-P13 mapped to requirements. There are no hooks (the only hook was deleted with `_archive/`), no MCP, `docs/KIRO_LOG.md` has an empty table, and the README says nothing about Kiro. Judges score what they can see. |
| Quality / creativity of the idea | 4 / 5 | The autopsy metaphor is mapped to data semantics, not just pasted on: fog = no evidence, torn artery = specifier excludes the pin, "who would bleed" = reverse dependents (`visual.py:37-230`). The honesty vocabulary ("constraint pass", "not proof of exploitability") is unusual and well done. |
| Costume Contest fit (UI) | 3 / 5 (unverified visually) | The shell has real atmosphere: Pirata One/Spectral type, a scrolling SVG ECG whose rhythm comes from the data (`app.js:66-121`, `app.css:118-152`), a CSS candle, a grained vignette, breathing organs and drifting fog (`graph.js:446-466`). The graph itself is still circles, hexagons and diamonds on a dark canvas. The brightest objects on screen are the healthy organs (`graph.js:191-194`, fill `#e9e1cf`), so the eye goes to the least important nodes. Today it reads as "a well-themed graph tool", not yet "unforgettable". |

**Overall estimate: about 3.3 / 5.** The category fit for Costume Contest is good. The team rule ("decoration serves decision") is a strong pitch, because most entries will only decorate. Right now the strongest costume moment the product brief promises ("The patient survives" plus a calm heartbeat, `docs/plan/01-product-brief.md` visual table) does not exist in the UI. Adding that moment is the biggest single lever.

---

## 2. Bugs

Line numbers refer to the working tree.

### B1. Opening another organ during an in-flight Force Remove re-arms the button, so two cuts race. Medium, confirmed.
- **Where:** `drawer.js:317-330` (`openDrawer` calls `resetForceButton()`, which sets `busy = false`) and `drawer.js:351-386` (no check after `await`).
- **Repro:** On a slow server (a cold Render instance), open urllib3 and click "Force remove (hypothetical)". While it says "Sharpening the scalpel…", click flask on the graph. Flask's drawer shows an enabled button. Click it. Two responses come back, the last one wins, and the first response closes flask's drawer when it lands.
- **Fix:** Keep a request token. `var seq = 0;` In `forceRemove`, use `var mine = ++seq;` and after the await `if (mine !== seq || PM.current !== cur) return;`. In `openDrawer`, only reset the label and error text, and keep `disabled = busy`. Optionally use an `AbortController` with a 60 s timeout, so the button cannot stay on "Sharpening the scalpel…" forever. The fetch has no timeout today.

### B2. A Force Remove response that arrives after "Bring a different patient" re-opens the banner. Low, confirmed.
- **Where:** `drawer.js:385` → `applySurgery` → `drawer.js:420-433`.
- **Repro:** Click Force remove, then immediately click "Bring a different patient". `reset()` fires `patient-cleared`, then the late response sets `surgery-banner.hidden = false`, focuses a heading inside a hidden section (focus is lost), and announces "Hypothetical removal of …" on the landing screen. If a second patient has loaded by then, the old package's classes are painted onto the new graph.
- **Fix:** The same token check as B1, plus `cur.patientId === (PM.current && PM.current.patientId)`.

### B3. Fog animation overrides the what-if dimming. Low-medium, confirmed by reading.
- **Where:** `graph.js:456-459`. `n.style({"underlay-opacity", "underlay-padding"})` writes Cytoscape bypass styles every frame, and bypass styles beat the stylesheet. The bystander and removed selectors (`graph.js:236-251`) set `underlay-opacity: 0`, but the bypass overrides them.
- **Repro:** Demo patient, open urllib3, then Force remove. markupsafe and itsdangerous are bystanders but keep a drifting fog halo (opacity 0.12-0.32) while every other bystander is dimmed. The two organs that matter least to this cut stay the most eye-catching. The same happens if you force-remove an Unknown organ: its fog keeps drifting even though it is "cut out".
- **Fix:** In `frame()`, skip `fogged` nodes that have the removed or bystander class (`if (n.hasClass(REMOVED_CLASS) || n.hasClass(DIMMED_CLASS)) return;`), and call `removeStyle("underlay-opacity underlay-padding")` on them in `applySurgery`. Add a parity test for "no bypass on dimmed nodes".

### B4. Clicking a torn artery does nothing visible. Medium (core journey step), confirmed.
- **Where:** `graph.js:625-628`. Selecting an edge only calls `syncList(null)` and `PM.announce(...)`.
- **Repro:** Click the red dashed requests → urllib3 vessel. A faint overlay appears and screen readers hear the text, but sighted users get nothing. The product brief's journey is "click a torn artery → read the evidence".
- **Fix:** On edge tap, open the drawer for the requirer with the "Torn arteries" section first. Alternatively, add a small conflict variant of the drawer built from `payload.conflicts` (the requirer, the required package, the specifier, the pin, and the evidence URL). The data is already in `current.payload`. Effort: about 0.5 h.

### B5. "Skip to the organ list" goes nowhere before a patient is loaded. Low (a11y), confirmed.
- **Where:** `index.html:22`. The target `#organ-list-title` sits inside `#patient[hidden]`. `test_skip_links_lead_to_focusable_targets` only checks that `tabindex="-1"` exists.
- **Fix:** Hide the link with `body.no-patient .skip-link[href="#organ-list-title"] { display: none; }`. The `no-patient` class is already toggled (`app.js:164`), but no CSS uses it.

### B6. Errors are announced twice. Low (a11y), confirmed.
- **Where:** `#landing-message` and `#loading-failed` are `role="alert"` (`index.html:57,69`), and `showLandingMessage` and `failLoading` also push the same text into the `role="status"` announcer (`app.js:197`, `app.js:339`). Screen readers read the alert, then read the polite copy.
- **Fix:** Drop the `announce()` call in those two functions, or drop `role="alert"` and keep the announcer. `test_results_are_announced` asserts `role="alert"` count >= 3, so update the test.

### B7. Impacted organs are hard to tell apart when they are already conflicts, and the canvas label does not change. Low-medium (demo clarity and colour reliance), confirmed.
- **Where:** `graph.js:252-256` vs `graph.js:224-227`. In the demo, the only impacted organ is requests, which is already a red diamond with a red border. "Would bleed" changes the border width from 5 to 9 and adds a red underlay. Under reduced motion there is no shake, so the difference is colour and thickness only. The organ list does say "Would bleed" (`graph.js:540-545`), but the canvas label does not.
- **Fix:** During surgery, set the node label's second line to "✂ would bleed" or "cut out" via `n.data("label", ...)` (restore it in `clearMarks`), and use a distinct border style such as `double`. layout.js already measures labels, so call `relayout()` afterwards (it already does).

### B8. `fonts.ready.then(draw)` can draw a graph after the patient was cleared. Low, likely.
- **Where:** `graph.js:662-665`. If `patient-cleared` fires before `document.fonts.ready` resolves (first visit, slow font CDN), `draw()` runs afterwards, builds Cytoscape inside the hidden patient screen, and starts the `requestAnimationFrame` loop on the landing page.
- **Fix:** Capture `var id = evt.detail.patientId` and in the `then` check `PM.current && PM.current.patientId === id`.

### B9. The rAF loop runs for the life of the patient view, even when nothing visible moves. Low (performance), confirmed.
- **Where:** `graph.js:446-449`. The loop re-schedules every frame and only skips work while `document.hidden`. That is fine for 11 nodes. With 200 manifest lines it updates up to a few hundred nodes at 15 fps, forever (unverified on low-end hardware). It does stop correctly on `destroy()` and under reduced motion.
- **Fix:** Pause it while the drawer covers the graph on narrow screens, and stop it when `breathing.length > 80` (fall back to static styles plus the legend note). Use an `IntersectionObserver` on `#graph` to pause it when scrolled away.

### B10. The drawer covers part of the organ list on desktop. Low, unverified visually.
- **Where:** `app.css:478-492`. The drawer is fixed on the right at `min(32rem, 94vw)` (512 px). The legend column is 340 px, so the drawer also covers roughly 150 px of the 20rem organ panel. Switching organs from the list while the drawer is open becomes awkward, and the panel's status text is hidden.
- **Fix:** Collapse the legend by default on the patient screen (`legend-details.open = false` in `renderPatient`), or make the drawer `min(26rem, 94vw)`.

### B11. Smaller issues
- The `sessionStorage` write in `app.js:216-221` is never read back. Either delete it, or use it to restore after a reload. It also copies the requirement list to the browser profile. That does not contradict the landing copy, which talks about the server, but it is dead code.
- In `drawer.js` ("Declares" empty state), "Nothing is known: its metadata could not be recovered." is shown for every Unknown organ with no edges. This includes organs that are Unknown only because OSV failed or the line is unpinned, so the sentence can be false. Use `node.metadata.status` to choose the text.
- The legend swatch for "Also infected" draws a red border with a green glow (`app.css:410`). The graph draws only a green underlay (`graph.js:233`), so the legend does not match the canvas.
- `GET /api` lists four endpoints and omits `/operations` (`main.py:604-617`). `GET /api/patients/{id}/report.md` from `tech.md` does not exist.
- The loading screen has no "Cancel" button for the up-to-150 s wait (`index.html:63-76`). "Back to the cold slab" only appears after a failure.

---

## 3. Weaknesses against the rubric

Ordered by expected score gain per hour. Submission blockers come first because they gate everything else. Deadline: 4 Dec 2026, 2:00 PM PT (feature freeze 2 Dec).

### Submission blockers
1. **There is no deploy config, so the working URL is unverified.** The repo has no `render.yaml`, `Procfile` or `Dockerfile`. On a Render free instance, the resolver worker needs `pip` in the runtime image, and `/operations` takes 4-12 s warm. Cold, it is unknown. *Impact:* without a working URL the entry can be disqualified. *Fix:* add `render.yaml` (build `pip install uv && uv sync --frozen`, start `uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT`), deploy, and run the sample plus Plan A on the live URL. If pip cannot run there, ship recorded Plan A and Plan B results clearly labelled "recorded on <date>, not live", as `tech.md` already allows. *Effort:* 1.5-2 h.
2. **The README is a stub ("🚧 Work in progress").** It has no URL, no video, no screenshots, no "How Kiro was used", and `LICENSE` names "GhostText contributors". *Impact:* judges open the README first, and it is the only place the Kiro score can be argued. *Fix:* rewrite it with a one-paragraph pitch, the live URL, the video, 3 screenshots, the four principles, a "How Kiro was used" section (spec → tasks.meta, steering `principles.md` and `apis.md` as guard-rails, PBT properties P1-P13 and one bug each caught), honest limits, and the license holder fixed. *Effort:* 2 h. *Gain:* Kiro +1, and it makes the value score visible.

### By score per hour
3. **Torn artery click is inert (B4).** *Impact:* the first step of the demo journey fails silently on camera. *Fix:* the B4 fix. *Effort:* 0.5 h. *Gain:* usability and the video.
4. **The visual hierarchy is inverted and colours collide.** Healthy organs are bright bone discs (`graph.js:191-194`) and draw the eye. Green means "infected" on organs (`--ichor`) but "Steady" on the monitor (`app.css:138`). The "Fever" monitor is amber (`app.css:141`), while amber on the graph means fogged vessel or orphaned organ. *Impact:* this breaks "every effect encodes data", because one colour carries two meanings, and it weakens the costume. *Fix:* make healthy organs dim bone (`#5d564c` fill, `#a59b8a` border, no underlay) so sick organs glow. Make the ECG "steady" pale bone and "fever" ichor green to match infected organs. Reserve amber for "uncertain or orphaned". The contrast tests need small updates. *Effort:* 1 h. *Gain:* Costume +0.5.
5. **Severity has no visual on the graph.** The brief promises "pulse speed by severity" (`01-product-brief.md`, visual table), but `breath_ms` is per kind: every known-severity vulnerable organ breathes at 3200 ms whether its worst finding is LOW or CRITICAL (`visual.py:50`). Finding counts are also only in the drawer. *Impact:* the most decision-relevant data has no costume. *Fix:* add a `breath_ms_by_severity` table (CRITICAL 1600, HIGH 2200, MODERATE 3200, LOW 4500; unknown severity keeps 5000 and is never faster), keyed by the maximum *known* `severity_label`. Scale the infection underlay padding by `dedup_count`, capped. Mirror the change in `visual.js`, add parity tests, and state it in the legend ("faster breath = worse known severity, not proof of exploitability"). *Effort:* 1.5-2 h. *Gain:* Costume +0.5, honesty kept.
6. **Thin visible Kiro usage beyond specs.** *Fix:* add two small hooks with a line each in the README: "on save of `app/visual.py` or `app/static/js/visual.js`, run `test_visual_js_parity`" and "on save of `app/static/**`, run `test_accessibility`". Fill `KIRO_LOG.md` with 5 real entries (the flask 0.12.2 METADATA fallback, the PEP 658 metadata, the 42 s → 0.3 s perf fix, the stale-banner bug, the parity tests). *Effort:* 1 h. *Gain:* Kiro +0.5-1.
7. **Some decoration encodes nothing:** film grain (`app.css:64-73`, commented as "never carrying data"), vignette, the `h1` glow, the lamp sweep, and the candle. *Impact:* principle 4 says *every* visual effect encodes data, and a judge reading `principles.md` will notice. *Fix:* tie the candle to time, so the wax height shrinks with `elapsed / 150 s` and the flame gutters at the timeout. That turns it into an honest progress bar. Then reword principle 4 to "every effect on the slab encodes data; the room itself is atmosphere". *Effort:* 0.75 h.
8. **Operate / Compare is not in the UI (the P1 operations API is unused).** *Impact:* this is the biggest absolute gain on both value (+1) and costume (+0.5), because "The patient survives" is the emotional peak of the demo. *Fix:* the "Operating theatre" design below. *Effort:* 6-8 h. It ranks lower per hour only because it is large. In absolute terms it is the most important feature work.
9. **The front-end tests mostly grep the source** (`test_page.py`, much of `test_accessibility.py`), and `test_banner_state.py` uses a fake `fetch` that resolves immediately. None of B1-B4 or B8 can be caught. *Fix:* one Playwright smoke test for the journey (summon → wait for `#patient` → click organ → Force remove → Restore), plus a delayed-fetch variant of the banner runner that reproduces B1. *Effort:* 2-3 h. *Gain:* robustness more than score.
10. **Report export is missing** (`/report.md` in `tech.md`, P1). *Fix:* after Operate/Compare exists, render a Markdown "surgical report" from the same operation results, client-side as a Blob download (no new endpoint needed). *Effort:* 1.5 h.

### Proposed UI for Operate / Compare: "The operating theatre"
This UI fits the metaphor, uses only the existing `POST /api/patients/{id}/operations`, and keeps every honesty label.

```
 drawer (organ urllib3)                     surgical tray (new strip under the graph)
 ┌──────────────────────────────┐          ┌───────────────────────────────────────────────┐
 │ Prepare an operation         │  adds →  │ Plan A  ✎ set urllib3 ==1.23   ✕              │
 │  ( ) Set pin  [==1.23    ]   │          │         ✎ set markupsafe ==2.1.5 ✕            │
 │  ( ) Remove pin              │          │         ✎ set itsdangerous ==1.1.0 ✕          │
 │  [ Add to Plan A ▾ ]         │          │ [Operate: pip dry-run, ~10 s]   Plan B  Plan C │
 └──────────────────────────────┘          └───────────────────────────────────────────────┘
```

- **Instruments in the drawer.** A new "Prepare an operation" section with "Set pin" (a text box prefilled from the conflict, e.g. for urllib3 the hint "the requirer accepts `<1.24,>=1.21.1`") and "Remove pin" ("the package may come back transitively", the definition from `principles.md`). "Add to Plan A/B/C" puts the operation on a tray card. Unknown organs whose reason is "No wheel found on PyPI" get a one-click suggestion: "Add: set a pin with a cp312 wheel". The resolver already prints those candidate versions in its Hint.
- **Operate.** The button posts `{"operations": [...]}` for one plan. During the run, the heart monitor switches to a new `ecg-surgery` state (a flat line scrolling slowly, labelled "In surgery: pip dry-run for CPython 3.12, manylinux2014_x86_64"), and the candle reappears in the tray card. Disable the button while running, keep one `AbortController` per plan, and use a 90 s timeout.
- **Result card ("the chart after surgery").** Show the headline verbatim from `verdict`. Directly under it, at the same size, show "Constraint pass only. Runtime not tested." On success the monitor settles into a pale steady trace for 3 s, then returns to the patient's own state, so it never claims the patient is healthy. On failure, show `resolution.error` verbatim in a monospace "coroner's note" with the Hint line highlighted, and offer the suggested pins as one-click additions.
- **Exact diff as sutures.** Render `diff[]`: removed lines in red with strike-through and a ✂ gutter, added lines in bone with a stitched left border, and "Exactly 3 lines changed" from the diff length. Principle: "any after scenario must state exactly which lines changed".
- **Compare (up to 3 gurneys side by side).** Each card shows the lines changed, the constraint pass (yes/no), OSV deduped findings before → after (sum, and per-package arrows only where they changed), packages added or removed in `resolution.resolved`, and the Unknown count after. Do not rank the plans or pick a "best" one. Show the objectives separately, as the brief says ("fewest direct edits vs most OSV findings removed"). The demo is ready: Plan A (downgrade urllib3) and Plan B (upgrade requests) both survive with 3-line diffs and 45 → 44 findings, but they fix different records. That is a good "it depends" moment for the video.
- **Accessibility.** The tray is a `<section aria-labelledby>`, each plan is an `<ol>`, verdicts go through `PM.announce`, focus moves to the result heading, and the diff uses `<del>` and `<ins>` so screen readers say "deletion" and "insertion".

---

## 4. Wow-factor: the 2-3 changes that would raise it most without breaking honesty

1. **"The patient survives" moment (the operating theatre above).** The monitor goes from arrhythmia to a pale steady trace, and the diff is drawn as stitches. Every pixel is tied to `resolution.ok` and `diff[]`, and the hedge line sits next to the verdict at the same size.
2. **Let the sick organs glow and the healthy ones recede, with breathing rate driven by severity.** Weakness items 4 and 5. It is cheap, fully data-driven, and it makes the first screenshot striking.
3. **A visible bleed on Force Remove.** Severed vessels already exist (`graph.js:263-266`). Animate the red dash flowing *toward the impacted dependent* for the shake's 1.1 s, then stop, and put "✂ would bleed" on the canvas label (B7). Under reduced motion the label carries the same information.

## 5. Honesty of the copy against `principles.md`

Most of the copy is careful. Good examples: "No known OSV records found — no OSV record does not mean safe" (`drawer.js:28`), "Steady — 11 organs, not a guarantee" (`app.js:116`), "Unknown: no evidence", and the graph label "Not a resolver result and not proof that the app runs" (`main.py:120-123`). The issues:
- **"Healthy" and "Vulnerable" as status labels** (`visual.py:39-58`, chips, organ list). The legend hedges them, but the chips at the top say "2 Healthy" and "5 Vulnerable" without a hedge. Consider "Quiet (no known finding)" and "Infected (known OSV finding)", which match the drawer's own lede ("Pale and quiet").
- **The verdict "The patient survives"** (`main.py:659`) is allowed by the brief and is hedged ("constraints satisfied - runtime not tested"). Any UI must not drop the hedge or shrink it.
- **"Would bleed"** has no definition outside the legend. The banner text is precise ("declares it"), which is fine.
- **The landing copy "Uploads stay in server memory only and are never written to disk"** is true for the server (`main.py:139-163`). Patients live until a restart or until 200 newer patients evict them, so they outlive the session, which does not meet `tech.md`'s "not beyond the session". Add a TTL, or say "until the server restarts".
- **Principle 4 vs the grain, vignette and candle.** See weakness 7.

## 6. Accessibility beyond what the tests cover

Good: the keyboard organ list with arrows, Home and End; focus moves to each screen heading; the drawer returns focus to its opener (graph taps pass the list button as the opener, `graph.js:398-402`); reduced motion stops CSS animation, the JS breathing and the shake; status is carried by glyph plus text in the list; contrast is computed in tests.

Not covered by the tests: B5 (skip link to a hidden target), B6 (double announcements), B7 (impacted vs conflict is colour and width only on the canvas under reduced motion), and B10 (the drawer covers the list). Also, `aria-pressed` on organ buttons announces "toggle button, pressed" for what is a selection, and `aria-current="true"` would be more accurate. The 1-second `#elapsed` counter is not live, which is correct, but the rotating `LOADING_LINES` are never announced either. A single announce at 30 s ("still working, 30 seconds") would help screen-reader users during a cold start.

---

## 7. The 5 things to do before submission, in order

1. **Deploy and prove the URL (1.5-2 h).** Add `render.yaml`, deploy, warm the instance, and run the sample, Force Remove and Plan A on the live URL. If pip cannot run on Render, switch `/operations` to clearly labelled recorded results.
2. **Fix the demo-path front-end bugs (2 h).** These are B4 (torn artery opens the evidence), B1 and B2 (force-remove token), B3 (fog bypass), B7 (a "would bleed" label on the canvas) and B5/B6 (the a11y one-liners).
3. **Build a minimal operating theatre (6-8 h, before the 2 Dec freeze).** Include "Set pin" and "Remove pin" in the drawer, a tray with Plan A/B, Operate → verdict + hedge + diff as sutures + OSV before/after, and side-by-side Compare. Seed the demo with Plans A and B.
4. **Do the cheap costume pass (2.5 h).** Dim the healthy organs, fix the green/amber collisions, drive breathing rate by known severity, and make the candle burn down with elapsed time.
5. **Do the README, Kiro write-up and video (3 h).** Fix the README and LICENSE holder, add two hooks, fill `KIRO_LOG.md`, then record a video under 3 minutes that follows the journey: summon → arrhythmia → click the torn artery → evidence → Force remove (who bleeds) → Restore → Plan A vs Plan B → "The patient survives: constraints satisfied - runtime not tested".
