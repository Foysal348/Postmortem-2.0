# Judge J1 - Round 4 (hands-on)

Entry: PostMortem 2.0. Category: Costume Contest (also entered: Best Startup Project).

## Method

Playwright MCP browser tools were available, and I used them on the live site https://postmortem-md8d.onrender.com, first at 1440x900 and then at 390x844. I followed the steps a first-time judge would take: landing, Summon the demo patient, three evidence drawers (urllib3 conflict, markupsafe Unknown, requests conflict on mobile), Force remove on markupsafe and Restore, Load Plan A, Operate once. I did not click Compare. I opened the YouTube video, confirmed it plays, and sampled six frames (3 s, 30 s, 65 s, 100 s, 135 s, 152 s). I did not listen to the audio, so I judged the narration from the burned-in captions. I also opened the Devpost page. For the Kiro score I read `.kiro/` (file list only), `docs/KIRO_LOG.md` and `docs/DEVPOST.md`. Screenshots are in `docs/reviews/round4/screens/`.

## Hands-on notes

- `j1-01-landing.png`: the page loaded in 2.2 s (the instance was already awake). The empty state "The slab is cold" has one primary call to action, states the upload limits and shows the legend. No console messages.
- `j1-02-patient.png`: the demo patient appeared about 5.4 s after the click. The heart monitor reads "Arrhythmia - 1 torn artery" and the counters read 2 Conflict, 5 Vulnerable, 2 Unknown, 2 Healthy. The graph uses red diamonds, green hexagons, grey fog squares and dim circles. The torn artery has the label "torn: needs <1.24,>=1.21.1 pinned 1.24.1". An organ list beside the graph gives keyboard users the same data. This is the strongest frame of the product.
- `j1-03-drawer-urllib3.png`: the drawer shows the requested line, the torn artery with source `pypi-json`, a URL and a UTC fetch time, the OSV count (26 raw records, 13 after merging aliases) and the line "Known OSV finding - not proof of exploitability". The Set pin picker is a plain `<select>` with about 100 urllib3 releases, each marked wheel, no wheel, yanked or sdist-only. It is accurate but hard to scan.
- `j1-04-drawer-markupsafe.png` and `j1-05-force-remove.png`: Force remove on markupsafe shows the banner "Hypothetical removal - not a resolver run", then "jinja2 needs markupsafe >=0.23" would bleed, then "Impact incomplete - unknown fog in: markupsafe". The copy is honest. The banner takes about 160 px from the top of the slab, the graph re-fits smaller, and node labels shrink to about 8 px, which is hard to read at 1440x900.
- Plan A and Operate (one run): the tray received 3 Set pin operations and pip answered in about 3.5 s. The card says "The patient survives - Constraints satisfied - runtime not tested", shows an exact 3-line diff (lines 5, 6, 9), "45 before -> 44 after" known OSV findings and the resolved versions. The wording follows the project's honesty principles closely.
- `j1-06-operate-planA.png`: the result card sits below the three plan cards, well below the fold.
- `j1-07-after-state.png`: the slab switches to a cyan "After the surgery (simulation)" overlay, and the monitor turns cyan with "Survives the surgery". The header chips still read "2 Conflict / 5 Vulnerable" (the uploaded state) next to a monitor that says the artery is closed. The overlay banner shrinks the graph labels to about 8 px again.
- `j1-08-mobile-patient.png` and `j1-09-mobile-graph.png` (390x844): no horizontal overflow (scrollWidth 375 equals clientWidth 375). The graph fits the width, but its labels are about 6 px and unreadable. On a phone the organ list is the real interface.
- `j1-10-mobile-drawer.png`: 1.5 s after the click, the drawer was still in its opening transition, with page text showing through it. `j1-11-mobile-drawer-settled.png`, taken about 4 s after the click, shows the drawer settled and readable. The transition is slow but not broken.
- Console on the live app: no errors or warnings during any step.
- YouTube (`j1-12-youtube.png`, `j1-13-video-*.png`): the title is "PostMortem 2.0 – Dependency surgery lab built with Kiro (Kiroween 2026)", the length is 156.1 s (2:36), and the video plays. The video has burned-in captions, and YouTube's caption button was on by default in my session (`aria-pressed="true"`), so a second caption track overlaps them. In `j1-13-video-003s.png` the line "You inherit a Python app from 2018..." is drawn over "PostMortem 2.0 lets you rehearse the surgery". In `j1-13-video-100s.png` the two tracks overlap again. `j1-13-video-065s.png` shows the YouTube track mis-hearing words ("after the agent inventive field"). The Kiro section (65 s) is a GitHub file listing of `.kiro/hooks`, not the Kiro IDE running. The end card (152 s) shows the tagline, both URLs and "Built with Kiro".
- `j1-13-video-100s.png` also shows that the Compare result prints its summary sentence twice, once small and once in bold ("All three close the torn artery..."). I did not click Compare live, so this is likely, not confirmed, on the current build.
- Devpost (`j1-14-devpost.png`): it has the title, the tagline, the embedded video with a strong thumbnail ("SURGERY - Will your requirements.txt survive the upgrade?"), 9 gallery images, all the standard story sections, Built With tags, and links to GitHub and the live site. The "Created by" box says: "I used Claude Code as an assistant for planning, live verification, some git commits". `docs/KIRO_LOG.md:44` says Claude outside Kiro was used "only to create 15 git commits". The two statements disagree.

## Stage One: PASS

Theme: the gothic autopsy table carries the data instead of decorating it. Red torn arteries mark conflicts, green infection marks OSV findings, grey fog marks Unknown, and the heart monitor shows the patient's state (`j1-02-patient.png`). This is a clear fit for "spooky design elements that enhance your app's function".

Kiro: the project applies Kiro heavily. `.kiro/specs/postmortem/` holds a requirements/design/tasks spec (`requirements.md` 22 KB, `design.md` 70 KB, `tasks.md` 32 KB, `tasks.meta.json` with execution history). There are 7 steering files, including a `fileMatch` file (`apis.md`) and two manual commands, 3 hook files, and a Playwright MCP config (`.kiro/settings/mcp.json`). `docs/KIRO_LOG.md` dates each step to a commit.

## Stage Two scores

### 1. Potential Impact: 6/10

The problem is real. Developers who inherit a legacy `requirements.txt` cannot easily rehearse an upgrade. The demo shows the product solving that: I saw a real conflict, real evidence, and a real pip dry-run with an exact diff (`j1-06-operate-planA.png`). The scope keeps the score down. The tool accepts only `requirements.txt`; it does not read `pyproject.toml`, Poetry or uv lock files, which most active projects use. It analyses one fixed target (manylinux2014, CPython 3.12). The demo has 11 packages. A developer with access to a shell can get most of the same answers from `pip-audit` plus `pip install --dry-run --report`, so the gain is the evidence view and the guided tray, not new capability. The tool is usable on a phone only through the organ list, because the graph labels are unreadable there (`j1-09-mobile-graph.png`). Someone would try it once on a legacy project. Few would come back weekly.

### 2. Technological Implementation (Kiro): 8/10

This is among the most thorough Kiro uses I would expect to see. The spec uses EARS criteria with stable ids that the tests cite. It grew from R1-R9 to R11 with 19 tasks, and the spec-task sub-agent ran them (`tasks.meta.json`). The steering is targeted: `apis.md` was written after the agent invented a PyPI field and called the wrong endpoint, and `KIRO_LOG.md` credits it with stopping that kind of error. Hypothesis covers properties P1-P17, and P7 caught three real bugs. The Playwright MCP was used against the live site, and console errors it captured led to fixes (a favicon 404, and a 502 that led to the R2.14 retry rule). Reviewer sub-agents ran in rounds. The log records the mistakes as well as the successes, which is credible.

The score loses points for the following:
- `docs/KIRO_LOG.md:57` admits "No run of a hook inside the Kiro IDE has been captured as evidence yet". The hooks came late and did not shape the build.
- The video shows Kiro only as a GitHub file listing (`j1-13-video-065s.png`), not the IDE at work.
- The Devpost "Created by" box mentions Claude Code for "planning, live verification", which contradicts `KIRO_LOG.md:44` ("only to create 15 git commits"). A strict judge will read this as part of the work happening outside Kiro.

### 3. Design: 7/10

The product is complete and coherent: an empty state, the patient view, drawers, Force remove, the operating theatre with a tray, plans, a verdict, the after-state overlay, and report export. The costume encodes data consistently, the legend names every visual signal, and the copy is disciplined ("Constraints satisfied - runtime not tested"). The heart monitor changing colour and rhythm after surgery is the memorable touch.

These problems cost points against polished Costume entries:
- The graph is the centrepiece, and it shrinks at the key moments. When the Force remove or after-surgery banner appears, node labels drop to about 8 px (`j1-05-force-remove.png`, `j1-07-after-state.png`). On a phone they drop to about 6 px (`j1-09-mobile-graph.png`).
- The page is one long, text-heavy scroll. The Operate result lands below the fold, under three paragraph-length plan cards (`j1-06-operate-planA.png`). Almost every panel carries a disclaimer paragraph. That is honest, but it reads like documentation more than a haunting interface.
- After surgery, the header chips (2 Conflict, 5 Vulnerable) contradict the monitor ("Survives the surgery") without a label saying the chips show the uploaded state (`j1-07-after-state.png`).
- The Set pin picker is an unfiltered `<select>` with about 100 releases (`j1-03-drawer-urllib3.png`).
- The video frame at 100 s shows the Compare summary sentence twice (`j1-13-video-100s.png`, likely).
- There is no sound and little motion beyond the monitor and node breathing. For "unforgettable", top entries will go further.

### 4. Innovation / Idea: 7/10

Treating a dependency upgrade as surgery you rehearse first is a fresh framing, and "Unknown is never green" (grey fog) is a sharp idea that existing scanners lack. The project combines public resources in a careful way: PyPI JSON, PEP 658 `.metadata` files, the PEP 691 Simple API, OSV batch queries with alias merging, and an isolated pip dry-run. Underneath, the capabilities are known ones (pip's resolver, OSV, a dependency graph). The novelty is in how they are presented and joined, not in new analysis.

### 5. Presentation: 7/10

The video is 2:36, plays, and shows the full journey: the cold slab, the patient, the drawer, Force remove, plans and Compare, the Kiro artefacts, and the end card with links (`j1-13-video-*.png`). The pitch opens on the problem ("You inherit a Python app from 2018. A scanner gives you a list."), and the thumbnail on Devpost is strong (`j1-14-devpost.png`). The Devpost story is complete, with 9 images and both links.

These problems cost points:
- The burned-in captions and YouTube's own caption track overlap when CC is on (it was on by default for me), which makes the opening hard to read (`j1-13-video-003s.png`, `j1-13-video-100s.png`).
- The Kiro segment is a static GitHub file listing (`j1-13-video-065s.png`).
- Most frames are dense, small-text screen captures at 990 px. The key moments (torn artery, verdict) would land better zoomed in.

### Total: 35/50

## Top 3 risks against the top entries

1. **The graph becomes unreadable at the moments that matter.** Labels drop to about 8 px when a banner appears (Force remove, after surgery) and to about 6 px on a phone. The costume's centrepiece loses its legibility exactly when a judge looks at it (`j1-05`, `j1-07`, `j1-09`).
2. **The UI reads as text-heavy documentation more than a haunting interface.** The page is a long scroll, the Operate result sits below the fold, paragraphs of disclaimers fill every panel, and the header chips contradict the after-surgery state. Costume winners tend to be more visual and more immediate (`j1-06`, `j1-07`).
3. **Parts of the Kiro story exist only on paper, and one statement contradicts another.** No hook run in the IDE was captured (`KIRO_LOG.md:57`), the video shows Kiro as a GitHub listing, and the Devpost "Created by" box mentions Claude Code for planning and live verification, against `KIRO_LOG.md:44`. Overlapping video captions add to a weaker presentation.

## Fix list

### P0 (costs points or breaks the demo; under 30 minutes; low risk)

1. **Align the Claude disclosure.** Make the Devpost "Created by" text and `docs/KIRO_LOG.md:44` / `docs/DEVPOST.md` say the same thing about what Claude Code did outside Kiro. This is a text-only change.
2. **Fix the overlapping YouTube captions.** In YouTube Studio, unpublish the automatic captions, or upload a caption file that matches the burned-in text, so viewers with CC on do not see two tracks.
3. **Label the header chips during the after-surgery overlay.** Add "as uploaded" to the chips (or a short note beside them) while the overlay is on, so "2 Conflict" does not contradict "Survives the surgery" (`j1-07`).
4. **Remove the stale placeholder line from `docs/DEVPOST.md:3`.** "Replace the video placeholder before submitting" is still in the repo copy, while the video is live.

### P1 (small, nice to fix)

1. Stop the banners from shrinking the graph. Overlay the Force remove and after-surgery banners on the graph (or give the graph a fixed minimum height), or set a minimum label font size in Cytoscape (`j1-05`, `j1-07`).
2. After Operate, scroll the result card to the top of the viewport, or show a compact verdict near the tray (`j1-06`).
3. On narrow screens, hide graph labels and point users to the organ list, or offer a "list view" toggle (`j1-09`).
4. Limit or group the Set pin picker: show only releases with a wheel for the target by default and put the rest behind a toggle (`j1-03`).
5. Remove the duplicated Compare summary sentence (`j1-13-video-100s.png`; check it on the current build first).
6. Shorten the mobile drawer transition. It was still mid-animation 1.5 s after the click (`j1-10`).
7. Trim the repeated disclaimers to one line per panel, with the detail behind a "Why?" toggle.

### P2 (too big or risky before the deadline; list only)

- Accept `pyproject.toml`, Poetry and uv lock files as input.
- Support more than one target environment, or let the user choose it.
- Re-cut the video with a Kiro IDE segment (spec task run, hook firing) and zoomed key moments.
- Add sound design or richer motion for the costume.
- Scan a GitHub URL directly, or run as a CI or pull-request check.

## Best Startup Project

There is a modest case. "Rehearse an upgrade with evidence before you merge it" could become a paid CI or pull-request check for teams maintaining legacy Python. But the demo has no users, no pricing and no validation, it accepts only `requirements.txt`, and free tools (pip-audit, Dependabot, Renovate) cover much of the need, so it is not a credible startup entry yet.
