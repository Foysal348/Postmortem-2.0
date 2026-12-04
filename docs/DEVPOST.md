# Devpost write-up (draft, ready to paste)

Kiroween 2026 · Costume Contest. Every number below comes from the repo: [README](../README.md), [KIRO_LOG](KIRO_LOG.md), [fog-baseline.md](fog-baseline.md), [self-autopsy.md](self-autopsy.md), the [round-3 reviews](reviews/round3/summary.md) and `app/surgery/plans.py`.

- **Live demo:** https://postmortem-md8d.onrender.com (Render free tier; if the first page takes up to a minute, the instance is waking up)
- **Repository:** https://github.com/Foysal348/Postmortem-2.0 (MIT)
- **Video:** https://youtu.be/5n17ppizUOE (2:37)

---

## Inspiration

Inheriting an old Python project usually starts with a `requirements.txt` from years ago and a question: what can I change without breaking it? pip-audit gives a list of advisories, pipdeptree gives a tree, and Dependabot opens pull requests. None of them let me rehearse a change first and see exactly what it does. They also rarely say what they do not know: a package with no metadata often just looks fine.

I wanted a tool that diagnoses with evidence, lets me operate in a simulation before I touch the repo, and says "unknown" when it does not know. An autopsy table fit: the patient is the dependency graph, and the costume can carry the data.

## What it does

PostMortem 2.0 is a dependency surgery lab. You upload a `requirements.txt` (or summon the demo patient, a Flask 0.12 project from 2018) and it lays the project out on a gothic autopsy table.

**Diagnose.** Every package is an organ and every declared requirement an artery. The graph is evaluated for one fixed target, CPython 3.12 on Linux x86_64 (manylinux2014 / glibc 2.17).
- A **torn red artery** is a version conflict. In the demo, `requests==2.19.0` needs `urllib3<1.24,>=1.21.1`, but the file pins `urllib3==1.24.1`.
- A **green infection glow** is a known OSV finding, with the worst severity written in the label ("Vulnerable: HIGH").
- **Grey fog** is Unknown: no wheel, no metadata, no evidence. It is never drawn as healthy.
- An unpinned package is examined at an **assumed** version (the newest release every declared specifier allows, with a wheel for the target), drawn with a dashed border and never called healthy. A conflict that rests on an assumed version, on either side, says so: pip may pick another version, and the conflict may not exist for pip.
- A pinned version with **no wheel for the target** gets its own marker, read from PyPI's file list: pip cannot install that version there.
- The **heart monitor** shows the patient's state ("Arrhythmia - 1 torn artery"), and breathing speed follows urgency.

Click any organ and the evidence drawer shows where each claim came from: PyPI JSON, the wheel's METADATA, an OSV record id or a pip report, with the URL and the UTC time it was fetched. Flask 0.12.2 is the real example: its PyPI JSON lists no dependencies, but its wheel does, so PostMortem reads the wheel (without running anything).

**Operate.** Force Remove shows which packages would bleed if a package were cut out, on paper only. The surgery tray takes Set pin and Remove pin operations, and **Suggest a cure** proposes pins for the conflict and for releases with no wheel for the target. **Operate** runs a real `pip install --dry-run` with binary wheels only, the fixed target and an argument list built in code. The verdict is "The patient survives", "The patient dies on the table" (with pip's message) or "The surgery was inconclusive" if pip did not finish. A pass is always labelled "Constraints satisfied - runtime not tested". Each card shows the exact manifest lines that changed and the known OSV findings before and after. After a passing Operate, the graph shows the after state as an overlay titled "After the surgery (simulation)": each changed organ shows its new version, "Conflict closed (simulation)" where the pass closed a torn artery, and the known OSV findings for the version pip picked.

**Compare.** For the demo patient, three plans run one after the other, each card appearing as soon as its run ends, and one line computed from the live results compares them. In the run of 3 Dec 2026, all three survived. Plans A and B close the torn artery with 3 changed lines and leave 44 known OSV findings. Plan C modernises the stack (Flask 3, requests 2.34, urllib3 2) with 10 changed lines and leaves 0 known findings (45 before). The page says plainly that closing the conflict is not the same as healing the patient, and that the Flask 0.12 code would very likely need changes for Flask 3.

**Report.** The autopsy report downloads as Markdown or JSON, both rendered from one model: conflicts with evidence, findings with ids and severity, unknowns with reasons, and the last rehearsed surgery with its diff and honesty line.

## How I built it

The app is Python 3.12 and FastAPI with Jinja2 templates, `packaging` for requirements, specifiers and markers, `networkx` for the graph, `httpx` for PyPI and OSV, a SQLite cache, and Cytoscape.js for the graph. The front end is plain HTML, CSS and JavaScript, with no framework and Cytoscape.js vendored (no CDN). It runs on Render's free tier.

**With Kiro, spec first.** PostMortem 2.0 was built in Kiro IDE.
- **Spec.** The requirements-first spec workflow turned my brief into `requirements.md` (R1-R11, EARS acceptance criteria with stable ids), `design.md` (architecture and correctness properties P1-P17) and `tasks.md` (20 top-level tasks with checkpoints). Kiro's `spec-task-execution` sub-agent ran the tasks from the list, including the subtasks of tasks 18, 19 and 20, which group the review fixes. `tasks.meta.json` has an execution entry for each task, and property-test results for 11 of the 17 properties. Not every entry was written when the work was done: subtasks 2.2-2.6 and 4.4 were ticked in one batch on 3 Dec (05:11 UTC), after their tests already existed. The tests cite the criteria they check. When the project needed more, the new requirements went into the spec with their own tasks: R10 for assumed versions (committed 2 Dec), R11 for deployment hardening (committed 3 Dec), and the round-3 criteria in task 19.
- **Past my own freeze.** My steering set a feature freeze for 2 Dec. Plan C and the after-surgery overlay were added on 3 Dec, and the task-19 and task-20 fixes after that, because the reviewer agents asked for them. I kept them in the spec as tasks 18.6, 19 and 20 rather than hide them.
- **Steering.** Seven steering files. `principles.md` defines terms such as "constraint pass" and "known OSV finding", which is why every verdict carries an honesty line. `apis.md` records the real PyPI and OSV response shapes, with links to the docs they came from. I wrote it after generated code called PyPI's latest-release endpoint for a pinned version and read a field that does not exist. It is now included only when the agent works on the files that call those APIs.
- **Hooks.** Three hook files with four hooks. One runs only the tests related to a file the agent saves, found by tracing imports. For `app/report.py` it ran 179 tests in 24.6 s in a round-2 reviewer's run (`docs/reviews/round2/judge-B.md`). The first version of the hook ran the whole suite, which took 194 s on 1 Dec (`docs/KIRO_LOG.md`); the whole suite now has 1387 tests and takes about 5 minutes on my machine (a round-4 reviewer measured 1377 passed in 320.5 s, `docs/reviews/round4/judge-2.md`). The hook gets the saved path through the `{{filePath}}` template variable. One runs the related tests after each spec task. One re-runs a "self-autopsy": PostMortem analysing its own `uv.lock`.
- **MCP.** The Playwright MCP server let Kiro drive Chrome. It took the reviewers' screenshots of the live Render site and of the local server, and the README screenshots, and checked Compare A, B and C and the after-surgery overlay in a real browser. Its console logs caught a `favicon.ico` 404 on the live site, which was then fixed, and a one-off 502 from a PyPI release-list fetch, which led to retrying PyPI and OSV requests once.
- **Property-based tests.** Hypothesis tests cover all 17 properties (1387 tests collected in total). P7 found three manifest-editing bugs that hand-written tests had missed.
- **Reviewer agents.** Kiro `semantic_reviewer` sub-agents judged the build in three rounds: three judges, then four with real screenshots, then four more. Round 2 produced 47 unique issues, and task 18 worked through them; task 19 worked through round 3. On 4 Dec two more reviewer agents judged the submission by the official rules, and task 20 worked through their findings.

The dated log with commit hashes is in `docs/KIRO_LOG.md`. Claude (Anthropic) helped with planning, live verification on the deployed site, the demo video (recording, narration, subtitles) and made 15 commits early on; the application code, specs, steering and hooks were written with Kiro.

## Challenges I ran into

- **Plausible but wrong data.** The first metadata code called `https://pypi.org/pypi/{name}/json`, which returns the latest release, so `flask==0.12.2` would have been analysed with today's Flask dependencies. It also read a `files` key that PyPI does not return. Both bugs produce believable graphs, the worst failure for a tool built on evidence. The fix was the versioned endpoint and a steering file of real API shapes, which was itself corrected once against the OSV docs.
- **Python 3.14.** I moved the project to Python 3.14 early on. `pydantic-core` 2.27.2 had no wheel for it, so `uv` tried to build it from source, which needs Rust and MSVC. I went back to 3.12 and wrote the exact test command into the steering.
- **Speed.** Before the performance work, the demo took 18.9 s cold and 14.2 s warm. Concurrent fetching, a wheel METADATA cache, PEP 658 `.metadata` files instead of whole wheels, and one kept SQLite connection brought it to 3.0 s cold and 0.02 s warm, and a Django manifest from 110.2 s cold / 31.3 s warm to 5.9 s / 0.05 s (commit `af311b4`; its title says "42s -> 0.3s", but no recorded measurement in the repo shows those two figures, so the numbers here are the logged ones). A 30-line unpinned manifest still takes about 10 s cold, mostly downloading PyPI release lists, and one reviewer's 5-line file took 13.7 s on a cold cache. Cold time depends on the network, and I say so in the docs.
- **The resolver disagreed with my plan.** The demo was built around the urllib3 conflict, but the first live pip run stopped earlier: MarkupSafe 1.0 and itsdangerous 0.24 have no wheel, and binary-only pip refuses them. The UI shows pip's real reason, and the plans move those two lines to releases that have a wheel.
- **Diffs that lied.** The P7 property ("applying the diff gives the edited manifest exactly") failed three times: twice on line endings, and once on manifests with repeated lines, where a text diff matched the wrong copy. The diff is now built from each line's original position, and each counterexample is a regression test.
- **Which Linux?** "Linux x86_64" is not one target. The resolver uses manylinux2014 (glibc 2.17), so the UI, report and spec now name it in full, and say that on glibc 2.28+ pip may pick newer releases with different findings.
- **Public demo limits.** A reviewer agent showed that the rate limit trusted a client-supplied `X-Forwarded-For` value. It now keys on the entry Render's proxy appends, with a global cap on resolver runs, an upload limit, a cap on concurrent analyses, security headers and byte caps on downloads. Round 3 added limits on the release-list and Suggest a cure endpoints, at most 3 full wheel downloads at once, 4xx answers (not 500) for deeply nested JSON, security headers on every 500, and, on Linux only, memory and CPU limits on the pip child.
- **Hosting.** A Hugging Face Docker Space was set up as a backup host, then dropped when Docker Spaces needed a paid plan. The Dockerfile stays for local runs.

## Accomplishments that I'm proud of

- Every claim on screen links to its evidence: a source, a URL and a UTC fetch time.
- Missing information is shown as Unknown fog, never as green, and an assumed version is never called healthy.
- The verdict wording never overclaims: "Constraints satisfied - runtime not tested", and "inconclusive" when pip did not finish.
- The costume carries the data. Severity is also written as text, so a still frame or reduced motion loses nothing, and a test keeps text contrast at or above 4.5:1.
- Compare shows a real trade-off: three changed lines and 44 known findings left, or ten changed lines and none known.
- PostMortem examined its own dependencies and found starlette 0.41.3 (7 findings, worst HIGH) and jinja2 3.1.5 (1 MODERATE). After the upgrade its self-autopsy shows 0 known OSV findings in 45 packages.
- 1387 tests, including Hypothesis tests for all 17 correctness properties.

## What I learned

- A spec with stable ids makes tests traceable, and it can grow: R10 and R11 were added when the project needed them, instead of being coded around the spec.
- Steering is only as good as its source. Writing down the real API shapes, with links, stopped invented fields, but only after I checked the shapes themselves.
- Property tests find the states nobody writes by hand: an empty manifest in the middle of a sequence of edits, or a manifest with repeated lines.
- Independent reviewer agents with separate briefs found problems I had stopped seeing, including false statements in my own docs.
- Honest wording is a design constraint. "The patient survives" has to be followed, every time, by what it does not mean.

## What's next for PostMortem 2.0

- Read `pyproject.toml` and lock files, not only `requirements.txt`.
- Run the resolver in a container, which Render's free tier cannot do.
- Offer curated plans for any patient, not only the demo.
- More targets, such as glibc 2.28+, macOS and Windows, compared side by side.
- Test the infection colour with users: some developers read green as "OK".
- A load test of concurrent analyses on the hosted instance.

## Built with

Kiro, Python 3.12, FastAPI, Jinja2, packaging, networkx, httpx, SQLite, Cytoscape.js, pytest, Hypothesis, uv, pip, PyPI JSON API, PyPI Simple API (PEP 691), OSV API, Playwright MCP, Render
