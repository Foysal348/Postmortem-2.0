# Judge D (Costume Contest specialist): PostMortem 2.0, round 2

Judged on 2 Dec 2026 (feature freeze) from five live screenshots in `docs/reviews/round2/screens/` and a read of the front end. I did not run a browser and did not read the other judges' reports. The Costume Contest brief is reconstructed (a haunting UI that makes the app more useful, not just decorated); I could not check the exact Devpost wording.

## Scores

| Criterion | Score | Reason |
|---|---|---|
| 1. Potential value | 3.8 | Real gap (try a dependency change before you make it, with evidence and explicit Unknowns). The demo cure fixes the conflict but only takes OSV findings from 45 to 44, so the value story rests on the conflict, and there is one fixed target env. |
| 2. Implementation of Kiro | 4.0 | Spec with R-ids cited by tests, a canonical `apis.md` steering file born from real bugs, two working hooks (related tests, self-autopsy), PBT that caught real CRLF bugs. `KIRO_LOG.md` is candid but partly stale (says report export "is not built" and "screenshots are not taken yet"). No MCP, no custom agents. |
| 3. Quality and creativity of the idea | 4.1 | The autopsy/surgery metaphor maps one-to-one onto Diagnose / Operate / Compare: torn artery = conflict, fog = Unknown, ECG = whole-patient state, "who would bleed" = Force Remove. The metaphor does real work rather than sitting on top. |
| 4. Costume Contest UI | 3.7 | Strong, consistent gothic identity, and every effect comes from one data table (`app/visual.py`). Points lost: green infection halos are as loud as or louder than the red conflicts, severity is invisible in a still frame, the theatre is below the fold with no pointer to it, and the copy is very long. |
| **Overall** | **3.8** | Weights for a Costume Contest entry: UI 40%, Idea 20%, Value 20%, Kiro 20%. 0.4 x 3.7 + 0.2 x (3.8 + 4.0 + 4.1) = 3.86. |

## Strengths (with evidence)

- **The theme carries state, not just mood.** The ECG monitor in the header goes from "Waiting for a patient" (01-landing) to "Arrhythmia — 1 torn artery" (02-patient, top centre). Its states (idle, steady, weak, fever, arrhythmia, survives) are derived by `ecg_state()` in `app/visual.py:412-430` with a stated precedence (conflict > findings > anything not healthy). A judge can read the patient's condition from the header alone.
- **Single source of truth for visuals.** `VISUAL_LANGUAGE` (`app/visual.py:47-260`) holds class names, glyphs, breathing periods and legend copy. The legend in `index.html:166-180` is rendered from it, and `graph.js` reads the same table. "Decoration serves decision" is enforced in the structure of the code.
- **Shape redundancy, not just colour.** Conflict = red diamond, vulnerable = hexagon, Unknown = dashed grey rounded square, healthy = small dim circle (`graph.js:228-262`; visible in 02-patient). Colour-blind users still get the categories.
- **Unknown is never green, and you can see it.** itsdangerous 0.24 and markupsafe 1.0 sit in grey fog with "? Unknown" (02-patient), and the organ list gives the reason "Unknown: no evidence (No wheel found on PyPI)". Unrecognised statuses fall back to Unknown (`visual.py:285-303`).
- **The torn artery is the best single visual in the app.** A thick dashed red edge from requests to urllib3 with a plated label "torn: needs <1.24,>=1.21.1 / pinned 1.24.1" (02-patient). The problem and the evidence sit in one place.
- **The evidence drawer meets the principles.** 03-drawer shows "requests requires urllib3 <1.24,>=1.21.1. The manifest pins urllib3 1.24.1, which that specifier excludes", with Source `pypi-json`, a clickable PyPI URL and an exact `fetched_at`. OSV counts are given raw and alias-deduplicated, with "not proof of exploitability" (`drawer.js:264-268`).
- **Honest verdict copy.** "♥ The patient survives / Constraints satisfied - runtime not tested", plus a line-level diff with 1-based line numbers (04-compare). The status line repeats "Constraint pass only; runtime not tested". The safe-wording rules in `principles.md` are followed everywhere I looked.
- **Accessibility is designed in.** There are skip links (`index.html:23-24`), the organ list is a keyboard and screen-reader mirror of the canvas (`graph.js` renderList, arrow keys), Esc closes the drawer and returns focus (`drawer.js:387-395, 526-531`), and a polite live region announces results (`index.html:211`). `tests/unit/test_accessibility.py` computes WCAG contrast from the real CSS, including translucent layers, plus 3:1 focus rings and a reduced-motion kill switch. This goes further than most hackathon entries.
- **Mobile is usable.** At 390 px (05-mobile) the organ list stacks into one clean column. Status shows as glyph + coloured left border + text, and the selected item has a gold border.

## Problems

### Must fix before 4 Dec (polish or bugfix within the freeze)

1. **High: the visual hierarchy is inverted. Green infection halos out-shout the red conflicts.** Evidence: in 02-patient, 9 of 11 organs carry big bright green halos. requests and urllib3, the only conflicts, also get a *green* halo, because `.has-findings` comes after `.node-conflict` in the stylesheet and overrides `underlay-color` with ichor (`graph.js:259-261` after `249-252`). `node[?urgent]` then gives HIGH-severity vulnerable organs the same border and halo as conflicts (`graph.js:265-267`). The legend promises "conflicts ... glow brightest", but in a still frame the eye goes to the green blob field first, not the red diamonds. Fix: (a) add `{ selector: ".node-conflict.has-findings", style: { "underlay-color": c.blood } }` after `.has-findings`, so conflicts keep their red glow; the "+ findings" label and the ☣ already carry the infection. (b) Turn down non-urgent vulnerable organs (`underlay-opacity` 0.2, `underlay-padding` 12), and keep the 0.5/24 halo only for conflicts and CRITICAL/HIGH. Effort: 30 min, plus a screenshot re-check.

2. **High: severity has no static visual.** Evidence: node labels read only "☣ Vulnerable" (`graph.js:115-121`, `nodeLabel`), and the organ list says only "Vulnerable" (05-mobile, 02-patient). Severity is encoded by breathing speed (motion), which no screenshot, demo thumbnail or reduced-motion user sees. Under reduced motion, only urgent vs not urgent survives (border width 7 vs 5), so MODERATE and LOW look the same. That makes the legend claim "With reduced motion, the colours, shapes and labels carry the same information" (`index.html:167`) false for severity. Fix: append the worst severity to the node label and the organ status, for example "☣ Vulnerable · HIGH" (`worst_severity` already exists in `visual.py:349`; mirror it in `visual.js`). Effort: 45 min including tests.

3. **Medium: no next step after "Summon".** The graph hint says "Click an organ", but nothing points to the conflict, and the Operating theatre (Suggest a cure, Plans A/B, Compare) sits below the graph, the report buttons and the fold. In 02-patient nothing on screen hints that surgery exists. The drawer lede for a conflict says "Read the conflict below, then click Force remove (hypothetical) to see who would bleed" (03-drawer). That sends the user to the one action that does not help fix a conflict. Fix: (a) under `#graph-label`, a one-line call to action generated from the payload: "1 torn artery: requests → urllib3. Click it to read the evidence, then plan the surgery below." (b) Change the conflict lede to "...then prepare a Set pin below, or jump to the operating theatre", and add a small "Go to the operating theatre ↓" link in the drawer that focuses `#theatre-title`. Effort: 45 min.

4. **Medium: "The patient survives" with 44 known OSV findings left.** Evidence: in 04-compare both cards say "♥ The patient survives" in large cyan blackletter, and the OSV section underneath reads 45 → 44. The honesty line covers the runtime but not the infection, so a skimming judge reads "cured". Fix: add the residual to the verdict line, e.g. "♥ The patient survives the surgery: 44 known OSV findings remain", or change the honesty line to "Constraints satisfied - runtime not tested - 44 known OSV findings remain". Effort: 15 min in `theatre.js:311-313`.

5. **Medium: Compare gives no comparison.** Evidence: 04-compare shows two near-identical cards and the status line "Plan A survives; Plan B survives" with no statement of the difference. Raw server notes such as "set_pin urllib3==1.23: changed 1 line(s)" leak internal op names (`app/surgery/operations.py:185`). The download button appears only under Plan B, because the server keeps only the last surgery (`theatre.js:366-375`), and this is not explained. Fix: (a) one summary line above the cards: "Both pass. A lowers urllib3 (13 → 12 findings); B raises requests (5 → 4). Both end at 44 known findings and change 3 lines." (b) Map notes through `opText` or reword them on the server ("Set urllib3==1.23: 1 line changed"). (c) Label the button "Download the autopsy report (includes Plan B, the last rehearsal)". Effort: 45 min.

6. **Medium: layout wastes the 1440 px screen and cuts the graph.** Evidence: in 02-patient the graph gets about 670 px of 1440 px, because the legend (340 px column, `<details open>` by default, `index.html:165`) and the organ list (320 px) take the rest. The markupsafe node and its label are cut at the bottom of the viewport, because `.graph-stage` is `max(560px, calc(100vh - 12rem))` (`app.css:321`) while header, title, label and toolbar take about 19 rem. Fix: collapse the legend once a patient loads (`legend-details.open = false` in the patient-loaded handler, leaving a one-line "Legend ▸ colour = status, shape = kind, fog = Unknown"). Change the stage height to `max(480px, calc(100vh - 20rem))`. Effort: 20 min.

7. **Low: chips are shown at zero.** Evidence: "○ 0 Unpinned, assumed OK" in the header of 03-drawer. `renderChips` appends every status whatever `n` is (`app.js:147-161`). A zero chip adds noise, and on the demo patient the "Unpinned, assumed OK" label means nothing to a judge. Fix: `if (n === 0 && status !== "conflict") return;`, or skip every zero. Effort: 5 min.

8. **Low: favicon 404.** `index.html` has no `<link rel="icon">` and `app/main.py` has no route for it, so every load logs a 404 and the tab shows a blank icon. Fix: an inline SVG data URI, for example `<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>☠</text></svg>">`. Effort: 5 min.

9. **Low: the copy is long and contradicts itself in one place.** The legend intro is a 9-line paragraph (01-landing), and the "Unpinned, assumed OK" entry is 10 lines. The Unknown legend says "...could not be recovered, *or the package is unpinned*" (`visual.py:113-115`), but the separate "Unpinned, assumed OK" state exists for exactly that case. The dropzone hint (01-landing) packs five rules into one paragraph. Fix: cut the legend intro to two sentences ("Colour and shape show status; faster breathing means more urgent. Fog means no evidence; a dashed border means an assumed, unpinned version."). Change the Unknown legend to "...could not be recovered, or no version could be assumed for an unpinned line". Split the dropzone hint into two short lines. Effort: 30 min (update any tests that pin the copy).

10. **Low: the drawer puts actions above evidence.** In 03-drawer, Force remove and "Prepare an operation" fill the first screen, and the "Torn arteries" evidence starts at about y = 700. The product journey is read the evidence, then choose an operation. Fix: for conflict organs, render the drawer-body before `.drawer-actions`, or move `.drawer-actions` below the body with CSS `order`. Effort: 20 min.

11. **Low (accessibility): the graph's accessible name is generic.** `#graph` has `role="img" aria-label="Dependency graph"` (`index.html:105`). Fix: set it from the payload, e.g. "Dependency graph: 11 organs, 1 torn artery, 7 vulnerable, 2 Unknown". Effort: 10 min.

### After the hackathon

- **The graph does not show the "after" state.** Operate and Compare change only the ECG and the result cards. The organs on the slab keep their pre-surgery look. A ghost overlay (organs that would change version get a cyan outline, the healed artery turns pale) would make Compare visual. New feature, about 1 day.
- **Mobile drawer.** At 94vw the drawer covers the page but is `aria-modal="false"`, so focus can tab behind it on phones. Make it modal below 900 px, or trap focus. I only saw the organ list at 390 px; I have not seen the graph or the drawer on a phone.
- **A curated "modernise" plan C** that shows a large OSV drop (for example flask 2.x + werkzeug 2.x) would give the value story a stronger before/after than 45 → 44. New feature, so not during the freeze.
- **Green as danger.** Using green for infection was deliberate (`KIRO_LOG.md`, 1 Dec entry: "green means only infection"), and the ☣ glyph plus hexagon help. Developers still read green as "OK", though. After the hackathon, test a sickly yellow-green or a bile/amber tone with users.
- Refresh `KIRO_LOG.md` (stale "Task 15 ... is not built", "Screenshots are not taken yet"). This is a doc fix and allowed now, but it is not a UI issue.

## Demo video: three wow moments

1. **Summoning the patient.** Cold slab, then the candle, then the graph. The ECG flips from a flat "Waiting for a patient" to "Arrhythmia — 1 torn artery", and the red dashed artery requests → urllib3 pulses with its "torn: needs <1.24 / pinned 1.24.1" plate. Hold for 3 seconds on the plate.
2. **Force remove urllib3 ("who would bleed").** The banner reads "Hypothetical removal - not a resolver run", requests shakes with a thick red outline, and the bystanders dim. It is the most theatrical moment and the clearest demonstration that the theme encodes impact.
3. **Compare A vs B.** Two cyan "♥ The patient survives" cards with line-level red/cyan diffs, the ECG turning pale cyan, and the honesty line "Constraints satisfied - runtime not tested" read aloud. End by clicking "Download the autopsy report".

**README hero image.** Of the existing shots, 03-drawer is the best: graph with the torn artery, plus the drawer showing evidence with source, URL and timestamp. It shows both the costume and the honesty. A better shot is easy to take after fixes 1, 6 and 7: legend collapsed, full header visible with the ECG in "Arrhythmia", red halos on the two conflicts, graph filling the width, and the drawer open on requests scrolled so that "Torn arteries" sits at the top. A 3-second GIF of the ECG plus a breathing torn artery would beat any still.

## Top 5 actions, ordered by score impact per hour

1. **Fix the hierarchy** (Problem 1): red halo for infected conflicts and softer halos for non-urgent vulnerable organs. 30 min. Costume +0.2.
2. **Make severity visible without motion** (Problem 2): worst severity in node labels and the organ list, and make the reduced-motion legend claim true. 45 min. Costume +0.15, accessibility credibility.
3. **Layout polish bundle** (Problems 6, 7, 8): collapse the legend after load, fit the graph to the viewport, hide zero chips, add an inline favicon. 30 min. Costume +0.1, and a better hero shot.
4. **Guide the journey** (Problems 3 and 10): a payload-driven call to action under the graph, a conflict drawer lede that points to Set pin and the theatre, and evidence before actions. 1 h. Costume +0.1, Value +0.1.
5. **Honest, comparative verdict copy** (Problems 4 and 5): "44 known OSV findings remain" on the verdict, a one-line A vs B difference, human-readable notes, and a clear label on the report button. 1 h. Value +0.1, Idea +0.05.

Total: about 3.75 h, all polish or bugfix, no new features.

## Estimated score after the top 5

Costume UI 4.2, Value 4.0, Idea 4.2, Kiro 4.0 (4.1 if `KIRO_LOG.md` is refreshed). Overall: 0.4 x 4.2 + 0.2 x (4.0 + 4.0 + 4.2) = **4.1**.
