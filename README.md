# PostMortem 2.0

**A dependency surgery lab for Python projects: upload a `requirements.txt`, see the patient on a gothic autopsy table, and test a change in a bounded simulation before you touch the repo.**

> Don't just scan your dependencies. Perform surgery before you change them.

Kiroween 2026 · Costume Contest

![PostMortem 2.0: the demo patient on the autopsy table, with the torn artery between requests and urllib3, the worst severity in every label, and the organ list](docs/screenshots/autopsy-table.png)

**Live demo:** https://postmortem-md8d.onrender.com (auto-deploys from `main`). The Render free tier sleeps when idle. An UptimeRobot monitor pings it to keep it awake, but if the first page still takes up to a minute, the instance is waking up. Load the sample patient once before judging.

**Video:** https://youtu.be/5n17ppizUOE (2:37).

**Screenshots** (taken with the Playwright MCP from a local server running the current code, 3 Dec 2026): [the demo patient](docs/screenshots/autopsy-table.png) · [Compare A, B and C, all three survive](docs/screenshots/compare-a-b-c.png) · [the graph after Plan C, shown as a simulation](docs/screenshots/after-surgery-plan-c.png).

## Quick start

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```powershell
python -m uv sync
python -m uv run uvicorn app.main:app
```

Open http://127.0.0.1:8000 and click **Summon the demo patient** (`samples/legacy_flask_requests.txt`, a Flask 0.12 project from 2018), or upload your own `requirements.txt`.

Or with Docker (serves on port 7860):

```powershell
docker build -t postmortem .
docker run -p 7860:7860 postmortem
```

Then open http://127.0.0.1:7860.

Run the tests (1387 are collected, unit and property tests):

```powershell
python -m uv run pytest
```

Optional: set `POSTMORTEM_CACHE_DB` to choose where the SQLite cache of PyPI and OSV responses lives.

## Features

**Diagnose**
- Strict input validator. It accepts only `name[extras] specifier [; marker]` lines and refuses `-r`, `-c`, `-e`, `--index-url`, URLs, VCS references and local paths, naming the line.
- Metadata recovery in three stages: PyPI JSON for the exact pinned version, then the wheel's `.dist-info/METADATA` (read, never executed), then **Unknown**. Flask 0.12.2 is the real case: its PyPI JSON lists no dependencies, but its wheel does.
- Assumed-latest versions (R10). An unpinned line, or a dependency the manifest does not pin, is examined at the newest release that every declared specifier allows, that is not yanked and that has a wheel for the target. Such an organ has a dashed border, the drawer says `Assumed: newest version allowed by <specifier>, not pinned`, and its best status is "unpinned-ok", never healthy. Expansion stops at 3 levels and 60 assumed packages; anything beyond stays Unknown with the reason shown.
- A declared graph evaluated for one fixed target, CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17). Manifest lines whose marker does not apply to that target are listed as "not installed on the target".
- Conflict detection with `packaging` specifier semantics. The demo shows a torn artery: `requests==2.19.0` needs `urllib3<1.24,>=1.21.1`, but the file pins `urllib3==1.24.1`.
- Conflicts on an assumed version are marked as such (R4.3), whichever side is assumed. If the requirer is at an assumed version (an unpinned `pandas` examined at its newest release against a pinned `numpy`), the drawer, the report and Suggest a cure say so: pip may pick an older requirer that accepts the pin. The JSON names the side (`assumed_side`) and the requirer's version (`requirer_version`).
- No wheel for the target (R2.13). A pinned version whose PyPI file list (`urls[]` in the versioned JSON) has no wheel for CPython 3.12 manylinux2014_x86_64 gets a "No wheel for the target" marker (a crossed circle in the label and a dashed red outline): pip cannot install that version there. A release with no wheel at all stays Unknown.
- One retry (R2.14). A PyPI or OSV request that times out, fails to connect or gets an HTTP 5xx is retried once after 0.5 s before PostMortem reports Unknown. A 4xx or a refused download is not retried, and failures are not cached.
- Known OSV findings from the OSV batch and detail APIs, showing the raw record count and the count after alias deduplication. Severity comes only from `database_specific.severity` or a CVSS v3 vector; anything else is "severity unknown".
- Severity as text. Every graph label and organ list entry names the worst severity ("Vulnerable: HIGH", "Conflict, also infected (HIGH)"), so a still frame or reduced motion loses no information (R9.4).
- An evidence drawer for every organ. Evidence comes first: the source (PyPI JSON, wheel METADATA, OSV record id, pip report), its URL and when it was fetched (UTC). On a phone (below 900 px) the drawer is modal.

**Operate**
- Force Remove: which packages declare this one as a requirement, and which would be orphaned if it went.
- A call to action under the graph leads to the operating theatre when the patient has a torn artery or a known OSV finding.
- The surgery tray: Set pin and Remove pin, plus **Suggest a cure**, which proposes a pin (or a pin removal) for each conflict and each line with no wheel for the target, from the release lists of the PyPI Simple API. Suggestions are candidates, not recommendations.
- **Operate** runs an isolated `pip --dry-run` and shows the verdict with its honesty line, the exact manifest diff and the known OSV findings before and after. A surviving verdict says how many known OSV findings remain.
- Three outcomes: "The patient survives" (constraints satisfied), "The patient dies on the table" (pip found no installable set, with pip's message), or "The surgery was inconclusive" when pip did not finish (timeout, failed start, network or index error). An inconclusive run never counts as a death, gets no guessed hint and is not cached (R7.6).
- After an Operate that passes, the graph shows the after state as an overlay titled "After the surgery (simulation)": each organ whose version would change (old to new) and each torn artery the edit would close. Each changed organ shows its after state instead of its uploaded status (R7.8): "Conflict closed (simulation)" and the known OSV findings for the version pip picked, or "No known OSV record (does not mean safe)". "Show the patient as uploaded" removes it. The manifest is never changed (R7.7).

**Compare**
- Plans A, B and C for the demo patient, side by side, with one comparison line computed from the live results. The server runs one resolver at a time, so each plan's card appears as soon as its run ends, under a line naming the plan still in surgery ("Rehearsing Plan B (2 of 3)"). In the run of 3 Dec 2026 all three survived: Plans A and B close the torn artery with 3 changed lines and leave 44 known OSV findings; Plan C modernises the stack (Flask 3, requests 2.34, urllib3 2) with 10 changed lines and leaves 0 known OSV findings (45 before). The page adds that closing the conflict is not the same as healing the patient, and Plan C's description says the app's Flask 0.12 code would very likely need changes for Flask 3.

**Report**
- **Download the autopsy report** as Markdown or JSON (`GET /api/patients/{id}/report.md` and `/report.json`): patient summary, conflicts with evidence URLs, known OSV findings with ids and severity, unknowns with reasons, an "Assumed" column, and the last rehearsed surgery with its diff and honesty line. Both files are rendered from one model, so they cannot disagree. The Markdown never turns a non-https URL into a link, including through GitHub's bare-URL autolinking (R11.6).

The costume encodes data. Organs are packages and arteries are declared requirements. A torn red artery is a conflict, a green infection glow is a known OSV finding, and grey fog is Unknown. An organ that is both in conflict and infected keeps the red glow. The heart monitor shows the patient's state. Breathing speed follows urgency: conflicts and critical or high findings breathe fastest, unknown severity slowest, and healthy organs stay dim and almost still, so the eye goes to what needs surgery first. The legend collapses once a patient is loaded, so the graph gets the space. Motion stops under `prefers-reduced-motion`, and a test checks that text contrast stays at or above 4.5:1.

## Honesty principles

From [`.kiro/steering/principles.md`](.kiro/steering/principles.md). The UI copy follows them.

1. **Evidence over assumptions.** Every claim shows its source.
2. **Simulation over promises.** A resolver success is shown as "Constraints satisfied - runtime not tested". It never means "your app will run".
3. **Unknown is never green.** Missing metadata is grey fog, never healthy.
4. **Decoration serves decision.** Every visual effect encodes severity, conflict or uncertainty.

Other terms are kept separate in the same way. A known OSV finding is not proof of exploitability, and "no known OSV records" does not mean safe. The graph on screen is a declared graph, not a resolved one.

## Limitations

- Only `requirements.txt` is read, in the narrow grammar above. `pyproject.toml`, `uv.lock`, `poetry.lock` and `-r` includes are not.
- Releases with no wheel (sdist only, such as MarkupSafe 1.0 and itsdangerous 0.24) stay Unknown, because no `setup.py` is ever run. The resolver stops on them too (`--only-binary=:all:`).
- Assumed-latest expansion stops at 3 levels and 60 packages. A cold analysis of a 30-line unpinned manifest took 9.5-10.6 s in the recorded runs and more on a slow connection ([fog-baseline.md](docs/fog-baseline.md)). Cold time depends on the network: in one round-3 reviewer's run, a cold analysis of a 5-line file took 13.7 s. A second analysis of the same packages is served from the cache.
- Release lists from the PyPI Simple API (PEP 691) are recorded under the evidence source `pypi-json`, because the set of evidence sources is fixed (`pypi-json`, `wheel-metadata`, `osv`, `pip-report`, `unknown`). The evidence URL (`https://pypi.org/simple/<name>/`) shows that it is the Simple API.
- The built-in Plans A, B and C exist only for the demo patient. Other patients get Suggest a cure and the tray.
- The resolver is a subprocess, not a sandbox. It can reach the network (it must, to read PyPI). Render's free web service cannot run a nested container, so stronger isolation is not available there.
- The memory and CPU limits on the pip child are set only on Linux (with `resource.prlimit`). On Windows and macOS only the 60 s timeout applies.
- The analysis target is fixed: CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17). Wheel choices for assumed versions and the resolver's `--platform manylinux2014_x86_64` both follow it.
- On newer Linux (glibc 2.28+), pip may pick a newer release with different findings.
- A constraint pass is not a runtime test. The project's own code is never imported or run.
- OSV shows known records only. Patients live in memory (at most 200) and are lost when the instance restarts or sleeps.

## How Kiro was used

The full dated story, with commit hashes, is in [`docs/KIRO_LOG.md`](docs/KIRO_LOG.md).

- **Spec-driven development.** [`requirements.md`](.kiro/specs/postmortem/requirements.md) (R1-R11 with numbered EARS acceptance criteria), [`design.md`](.kiro/specs/postmortem/design.md) (architecture, models, correctness properties P1-P17) and [`tasks.md`](.kiro/specs/postmortem/tasks.md) (20 top-level tasks with checkpoints). R10 (committed 2 Dec), R11 (committed 3 Dec) and the round-3 criteria R2.13, R2.14, R4.3, R7.8, R11.7 and R11.8 were added to the spec later, with their own tasks (17, 18 and 19); task 20 holds the round-4 fixes. The tasks were run from `tasks.md` by Kiro's `spec-task-execution` sub-agent, including the subtasks of tasks 18, 19 and 20, which group the review fixes. `tasks.meta.json` has an execution record for every task and subtask from 1 to 19.5 and for the subtasks of task 20, and property-test run records for 11 of the 17 properties. Subtasks 2.2-2.6 and 4.4 were ticked in one batch on 3 Dec (05:11 UTC), after their tests already existed. The tests cite the criteria they check. `product.md` set a feature freeze for 2 Dec; Plan C and the after-surgery overlay (3 Dec, task 18.6) and the task-19 and task-20 fixes came after it, as changes driven by the reviews.
- **Steering.** Seven files. [`product.md`](.kiro/steering/product.md), [`tech.md`](.kiro/steering/tech.md), [`structure.md`](.kiro/steering/structure.md) and [`principles.md`](.kiro/steering/principles.md) are always included. [`apis.md`](.kiro/steering/apis.md) is included when the agent works on `app/metadata.py`, `app/osv.py`, `app/surgery/versions.py` or `app/graph.py` (`fileMatch`). It was added after generated code called PyPI's latest-release endpoint and read an invented `files` key, and it records the real PyPI and OSV response shapes with links to the docs they came from. [`self-autopsy.md`](.kiro/steering/self-autopsy.md) and [`live-smoke.md`](.kiro/steering/live-smoke.md) are manual slash commands.
- **Hooks.** Three hook files with four hooks. [`run-related-tests.json`](.kiro/hooks/run-related-tests.json) runs the tests related to an `app/` or `tests/` file the agent saves, found by tracing imports ([script](scripts/hooks/run_related_tests.py)). It passes the saved path as `"{{filePath}}"`, the documented template variable, and the script falls back to the event JSON on stdin. [`spec-task-tests.json`](.kiro/hooks/spec-task-tests.json) runs the tests related to the changed files after a spec task finishes (`PostTaskExec`). [`self-autopsy.json`](.kiro/hooks/self-autopsy.json) runs PostMortem on its own `uv.lock` and writes [`docs/self-autopsy.md`](docs/self-autopsy.md) ([script](scripts/self_autopsy.py)): on demand, through the [`/self-autopsy`](.kiro/steering/self-autopsy.md) command, or when the agent saves `pyproject.toml`. After the 3 Dec upgrade (starlette 0.41.3 to 1.3.1, fastapi 0.115.6 to 0.133.1, jinja2 3.1.5 to 3.1.6) it reports 0 known OSV findings in 45 packages, down from 2 vulnerable packages.
  A run inside the Kiro IDE on 4 Dec (spec task 20.2): the agent turn that completed tasks 20.2 and 20.1 shows "2 hooks triggered": the PostTaskExec hook ("Run tests for files changed by a spec task"), once per task ([details](docs/KIRO_LOG.md)).
  ![Kiro IDE showing "2 hooks triggered" during spec task 20.2](docs/screenshots/kiro-hook-run.png)
  ![The two PostTaskExec hook runs ("Run tests for files changed by a spec task") inside the Kiro IDE](docs/screenshots/kiro-hook-run-details.png)
- **MCP.** The Playwright MCP server ([`.kiro/settings/mcp.json`](.kiro/settings/mcp.json): `@playwright/mcp@0.0.86`, Chrome, isolated, 1440x900) let Kiro drive a browser. On 2 Dec it took the round-2 judges' screenshots of the live site; on 3 Dec it took the README and round-3 screenshots from the local server and checked Compare A, B and C and the Plan C after-surgery overlay. On 4 Dec (01:05-01:08 UTC) it ran a [live smoke check](docs/screenshots/live-smoke.md) on Render, which was serving `4cd2a8b`: the demo patient loaded, Compare A, B and C all survived (44, 44 and 0 known OSV findings left), Plan C's Operate showed the after-surgery overlay, both reports answered 200, and the console had 0 errors and 0 warnings. Its console logs led to two fixes: a `favicon.ico` 404 on the live site (now `/favicon.ico` answers with the SVG icon) and a one-off 502 on `/versions/click`, which led to the one-retry rule (R2.14). The agent also opened the kiro.dev hook docs through the MCP browser. `/live-smoke` makes the live check repeatable.
- **Property-based tests.** 15 Hypothesis files in [`tests/property/`](tests/property/) cover all 17 properties, P1-P17. P7 (applying the diff gives the edited manifest exactly) caught three real bugs that unit tests had missed: two line-ending bugs in round 1, and in round 2 a wrong diff on manifests with repeated lines, found when reviewer agents ran the suite. All three counterexamples are now regression tests.
- **Reviewer agents.** Independent Kiro `semantic_reviewer` sub-agents judged the project three times: three in round 1 ([summary](docs/reviews/summary.md)), four in round 2 on 2 Dec, using real screenshots ([summary](docs/reviews/round2/summary.md), [all 47 issues](docs/reviews/round2/priority-list.md)), and four in round 3 on 3 Dec ([summary](docs/reviews/round3/summary.md)). In round 4, on 4 Dec, two more reviewer agents judged the submission by the official rules ([summary](docs/reviews/round4/summary.md)). Round 1 drove commits `d98824d` and `a2e59aa`, round 2 drove task 18, round 3 drove task 19, and round 4 drove task 20.
- **Claude.** Claude (Anthropic) helped with planning, live verification on the deployed site, the demo video (recording, narration, subtitles) and made 15 commits early on; the application code, specs, steering and hooks were written with Kiro. ([Commit details](docs/KIRO_LOG.md#commits-and-the-co-authored-by-trailer).)

Kiro powers and custom agents were not used.

## Security notes

- **Input.** Uploads are capped at 64 KB and 200 lines, validated against the narrow grammar above, and kept in memory only. The resolver writes a requirements file re-serialized from the validated lines into its temp directory, which is deleted after the run.
- **pip.** pip never sees user-controlled options. The argument list is built in code and includes `--isolated --dry-run --ignore-installed --only-binary=:all: --python-version 3.12 --platform manylinux2014_x86_64 --implementation cp --target <temp dir> --index-url https://pypi.org/simple`. The requirements file pip reads is re-serialized from validated objects. `--only-binary=:all:` means no `setup.py` ever runs.
- **Process.** The resolver runs as a subprocess with `shell=False`, closed stdin, a cleared environment (a short allowlist: the Windows system paths, `TEMP`/`TMP` and proxy settings) and a 60 s timeout, and its temp directory is deleted afterwards. On Linux the pip child also gets 1 GiB of address space (`RLIMIT_AS`) and 60 s of CPU time (`RLIMIT_CPU`), set with `resource.prlimit` right after it starts (constants in `app/surgery/worker.py`); Windows and macOS get no such limit. This is process isolation, **not a sandbox**: the worker can reach the network. Strong isolation would need a container.
- **Client address.** Every per-address limit keys on the right-most `X-Forwarded-For` entry, the one Render's proxy appended, never a value the client sets.
- **Limits** (constants in `app/main.py`). Every rate and concurrency limit answers HTTP 429 with `Retry-After`.
  - `/operations`: 6 requests per minute per address. A body over 8 KB gets 413, and more than 10 operations gets 422.
  - Resolver: one run at a time, and at most 20 runs per minute for the whole app, all addresses together.
  - Uploads (`POST /api/patients` and `/api/patients/sample`): 10 per minute per address. At most 2 cold analyses run at once; a third waits up to 15 s for a slot.
  - `GET /api/patients/{id}/versions/{pkg}`: 30 per minute per address. `POST /api/patients/{id}/suggest`: 10 per minute per address (a cold Suggest a cure can fetch about 200 release lists).
- **Bodies.** A malformed or too deeply nested body answers 400 on upload and 422 on `/operations` and force remove, never a 500. The force-remove body is capped at 1 KB (413 above it).
- **Downloads** (constants in `app/metadata.py`). Wheels and PEP 658 `.metadata` files come only from `https://files.pythonhosted.org` (port 443). They are streamed with byte caps: 64 MiB per wheel and 2 MiB per `.metadata` file, and a `.dist-info/METADATA` zip entry over 2 MiB is not read. At most 3 full wheel downloads run at once for the whole app; `.metadata` files are not gated. Each refusal becomes an Unknown reason. PyPI and OSV requests are retried once after a timeout, connection error or HTTP 5xx, never after a 4xx or a refusal.
- **Headers.** Every response carries `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, no `'unsafe-inline'`, Google Fonts allowed, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. That includes the JSON 500 for an unhandled error, which carries no traceback (R11.8).
- **Front end.** Text is set only through `textContent`, and only `https` links are rendered.
- **Secrets.** None are needed, and none are logged.

## Project layout

```
app/            FastAPI app: validate, metadata, assumed, graph, osv, report, surgery/, templates, static
tests/          unit/ and property/ (pytest + Hypothesis)
samples/        legacy_flask_requests.txt (the demo patient), unpinned_30.txt
scripts/        self_autopsy.py, measure_fog.py and the hook scripts
.kiro/          specs, steering, hooks and settings/mcp.json
docs/           KIRO_LOG.md, DEVPOST.md, VIDEO_SCRIPT.md, screenshots/, reviews/, self-autopsy.md,
                fog-baseline.md, plan/ and research/ (early drafts, superseded)
```

## License

MIT, copyright (c) 2026 PostMortem 2.0 contributors. See [LICENSE](LICENSE).
