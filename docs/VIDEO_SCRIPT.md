# Demo video script (target 2:50, hard limit 3:00)

Based on the outline in [judge A's round-2 review](reviews/round2/judge-A.md) and the three moments in [judge D's](reviews/round2/judge-D.md), using the current flow. On-screen texts in quotes are the real UI strings. Narration is about 400 words, which fits 2:50 at a calm pace. Cut every wait in the edit; say nothing that the principles in `.kiro/steering/principles.md` forbid (a pass is a constraint pass, a finding is not proof of exploitability).

## Pre-recording checklist

- [ ] **Warm the Render URL.** Open https://postmortem-md8d.onrender.com, wait for "Summon the demo patient", summon the demo patient once and run "Compare A, B and C" once. This fills the cache and the resolver's one-hour memory of identical runs, so the takes are fast. Then wait a minute (rate limit, below). If you record locally instead, restart the server first so it runs the current code, and say "running locally" once in the narration.
- [ ] **Reduced motion off.** Windows: Settings > Accessibility > Visual effects > Animation effects **On**. The breathing and the heart monitor stop under `prefers-reduced-motion`.
- [ ] **Window 1440x900**, browser zoom 100 %, no bookmarks bar, dev tools closed, a fresh tab (empty tray).
- [ ] **Rate limit.** `/operations` allows 6 requests per minute per address, and Compare A, B and C uses 3. One full take uses 5 (Plan A Operate, Compare, Plan C Operate). Wait a minute between takes, or a 429 "Easy, doctor" message appears.
- [ ] **Have ready in Kiro:** `.kiro/specs/postmortem/requirements.md` (scrolled to R11), `.kiro/steering/apis.md`, the `.kiro/hooks/` folder, `.kiro/settings/mcp.json`, `tests/property/`, `docs/reviews/round2/priority-list.md`.
- [ ] Microphone check; record the screen at 1440x900 or larger.

## Script

| Time | On screen | Narration |
|---|---|---|
| 0:00-0:12 | Landing page. Slow push on the tagline and the flat heart monitor ("Waiting for a patient"). | "You inherit a Python app from 2018. A scanner gives you a list. PostMortem lets you rehearse the surgery before you touch the repo." |
| 0:12-0:35 | Click **Summon the demo patient**. The graph appears; the monitor flips to "Arrhythmia - 1 torn artery". Hold 3 s on the red dashed artery requests to urllib3 and its plate "torn: needs <1.24,>=1.21.1 / pinned 1.24.1". Pan over green-glowing organs and the two grey fogged squares. | "Every effect is data. A torn red artery is a version conflict: requests 2.19 needs urllib3 below 1.24, and the file pins 1.24.1. A green glow is a known OSV finding, and the worst severity is written in the label. Grey fog is Unknown. Unknown is never green." |
| 0:35-1:00 | In the organ list, open **requests**. Evidence comes first in the drawer: the torn artery with its source, URL and fetched time (UTC), then the known OSV findings with ids and severity; the buttons come last. Close; open **flask** (dependencies from wheel METADATA); then **markupsafe** in fog ("No wheel found on PyPI"). | "Every claim shows where it came from: the source, the URL, the time it was fetched. PyPI's JSON says Flask 0.12.2 has no dependencies. Its wheel says otherwise, so we read the wheel, without running it. Where there is no evidence, we say so." |
| 1:00-1:10 | Open **urllib3**, click **Force remove (hypothetical)**. Banner "Hypothetical removal - not a resolver run"; requests is outlined, bystanders dim. Click **Restore**. | "What dies if I cut this out? On paper only. Nothing changes." |
| 1:10-1:30 | Scroll to the operating theatre. Click **Load Plan A into the tray** (or **Suggest a cure**), then **Operate**. Card: "The patient survives", "Constraints satisfied - runtime not tested", "44 known OSV findings remain", 3 changed lines in the diff. | "Operate runs a real pip dry-run: binary wheels only, a fixed target, no install, options built in code. The patient survives, which means the constraints fit. It does not mean the app runs. And 44 known findings remain." |
| 1:30-1:55 | Click **Compare A, B and C**. Three cards. Hold on the comparison line above them. | "Three cures, side by side. Plans A and B close the torn artery with three changed lines and leave 44 known findings. Plan C modernises the stack: ten lines, and no known findings left. Closing the conflict is not the same as healing the patient." |
| 1:55-2:15 | Click **Load Plan C into the tray**, **Operate**, scroll up to the graph. Overlay "After the surgery (simulation)": versions old to new, "closed (simulation)" on the artery. Click **Show the patient as uploaded**. | "After the surgery, the graph shows what would change: ten organs get new versions, and the torn artery closes. It is labelled as a simulation. Your manifest is unchanged, and Flask 0.12 code would very likely need work for Flask 3." |
| 2:15-2:27 | Click **Download the autopsy report**. Open the Markdown and scroll for 2 s: conflicts with evidence URLs, findings with ids, unknowns, the last surgery with its diff and honesty line. | "The report carries the same facts and the same evidence, as Markdown or JSON." |
| 2:27-2:48 | Kiro, fast cuts, about 3 s each: `requirements.md` with R-ids up to R11; `apis.md`; the three hook files; `mcp.json` (Playwright); `tests/property/` (P1-P17); the round-2 priority list. | "Built in Kiro, spec first: eleven requirements, eighteen tasks. Steering with the real PyPI and OSV shapes, written after the agent invented a field. Hooks that run the related tests and autopsy our own lockfile. Playwright MCP for live checks. Seventeen properties in Hypothesis. And reviewer agents, whose 47 issues drove the last round of fixes." |
| 2:48-2:55 | Title card: tagline, live URL, repo URL. | "Don't just scan your dependencies. Perform surgery before you change them." |

## Notes for the edit

- If Compare takes several seconds per card, cut the wait; do not speed up the heart monitor.
- Keep the honesty line readable on screen whenever a verdict is shown.
- The numbers in the narration (44, 10 lines, 0 left) are from the run of 3 Dec 2026. If the comparison line on screen shows different numbers on the day (new releases or new OSV records), read the screen, not this script.
- Do not say all 47 issues are fixed: some items in the Status section of `docs/reviews/round2/priority-list.md` are owner steps, and the video itself is one of them.
