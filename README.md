# PostMortem 2.0

**A dependency surgery lab for Python projects: upload a `requirements.txt`, see the patient on a gothic autopsy table, and test a change in a bounded simulation before you touch the repo.**

> Don't just scan your dependencies. Perform surgery before you change them.

Kiroween 2026 · Costume Contest

![PostMortem 2.0 autopsy table (screenshot placeholder)](docs/screenshots/autopsy-table.png)

**Live demo:** https://postmortem-md8d.onrender.com (deploys from `main`). The Render free tier sleeps when idle, so the first request after a wake-up is slow. Load the sample patient once before judging.

Backup: Hugging Face Space (link added after deploy)

**Video:** _placeholder: not recorded yet._

## Quick start

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```powershell
python -m uv sync
python -m uv run uvicorn app.main:app
```

Open http://127.0.0.1:8000 and click **Summon the demo patient** (`samples/legacy_flask_requests.txt`, a Flask 0.12 project from 2018), or upload your own `requirements.txt`.

Run the tests:

```powershell
python -m uv run pytest
```

Optional: set `POSTMORTEM_CACHE_DB` to choose where the SQLite cache of PyPI and OSV responses lives.

## Features

**Diagnose**
- Strict input validator. It accepts only `name[extras] specifier [; marker]` lines and refuses `-r`, `-c`, `-e`, `--index-url`, URLs, VCS references and local paths, naming the line.
- Metadata recovery in three stages: PyPI JSON for the exact pinned version, then the wheel's `.dist-info/METADATA` (read, never executed), then **Unknown**. Flask 0.12.2 is the real case: its PyPI JSON lists no dependencies, but its wheel does.
- A declared graph evaluated for one fixed target, CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17). Manifest lines whose marker does not apply to that target are listed as "not installed on the target".
- Conflict detection with `packaging` specifier semantics. The demo shows a torn artery: `requests==2.19.0` needs `urllib3<1.24,>=1.21.1`, but the file pins `urllib3==1.24.1`.
- Known OSV findings from the OSV batch and detail APIs, showing the raw record count and the count after alias deduplication. Severity comes only from `database_specific.severity` or a CVSS v3 vector; anything else is "severity unknown".
- An evidence drawer for every organ: the source (PyPI JSON, wheel METADATA, OSV record id, pip report), its URL and when it was fetched.

**Operate**
- Force Remove: which packages declare this one as a requirement, and which would be orphaned if it went.
- The surgery tray: Set pin and Remove pin, plus **Suggest a cure**, which picks versions from the PyPI Simple API.
- **Operate** runs an isolated `pip --dry-run` and shows the verdict ("The patient survives" or "The patient dies on the table"), the exact manifest diff and OSV findings before and after.

**Compare**
- Plan A and Plan B for the demo patient, side by side: verdict, changed lines and OSV counts for each.

The costume encodes data. Organs are packages and arteries are declared requirements. A torn red artery is a conflict, a green infection glow is a known OSV finding, and grey fog is Unknown. The heart monitor shows the patient's state. Breathing speed follows urgency: conflicts and critical or high findings breathe fastest, unknown severity slowest, and healthy organs stay dim and almost still, so the eye goes to what needs surgery first. Motion stops under `prefers-reduced-motion`, and a test checks that text contrast stays at or above 4.5:1.

**Report**
- **Download the autopsy report** as Markdown or JSON (`GET /api/patients/{id}/report.md` and `/report.json`): patient summary, conflicts with evidence URLs, known OSV findings with ids and severity, unknowns with reasons, and the last rehearsed surgery with its diff and honesty line. Both files are rendered from one model, so they cannot disagree.

## Honesty principles

From [`.kiro/steering/principles.md`](.kiro/steering/principles.md). The UI copy follows them.

1. **Evidence over assumptions.** Every claim shows its source.
2. **Simulation over promises.** A resolver success is shown as "Constraints satisfied - runtime not tested". It never means "your app will run".
3. **Unknown is never green.** Missing metadata is grey fog, never healthy.
4. **Decoration serves decision.** Every visual effect encodes severity, conflict or uncertainty.

Other terms are kept separate in the same way. A known OSV finding is not proof of exploitability, and "no known OSV records" does not mean safe. The graph on screen is a declared graph, not a resolved one.

## Limitations

- The analysis target is fixed: CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17). Wheel choices for assumed versions and the resolver's `--platform manylinux2014_x86_64` both follow it.
- On newer Linux (glibc 2.28+), pip may pick a newer release with different findings.

## How Kiro was used

The full dated story, with commit hashes, is in [`docs/KIRO_LOG.md`](docs/KIRO_LOG.md).

- **Spec-driven development.** [`requirements.md`](.kiro/specs/postmortem/requirements.md) (R1-R9 with numbered acceptance criteria), [`design.md`](.kiro/specs/postmortem/design.md) (architecture, models, correctness properties P1-P14) and [`tasks.md`](.kiro/specs/postmortem/tasks.md) (15 tasks with checkpoints). Each task was run by Kiro's task-execution sub-agent, and the tests cite the criteria they check.
- **Steering.** [`product.md`](.kiro/steering/product.md), [`tech.md`](.kiro/steering/tech.md), [`structure.md`](.kiro/steering/structure.md), [`principles.md`](.kiro/steering/principles.md) and [`apis.md`](.kiro/steering/apis.md). `apis.md` was added after generated code called PyPI's latest-release endpoint and read an invented `files` key. It records the real PyPI and OSV response shapes, with links to the docs they came from.
- **Hooks.** [`run-related-tests.json`](.kiro/hooks/run-related-tests.json) runs the tests related to a saved `app/` or `tests/` file, found by tracing imports ([script](scripts/hooks/run_related_tests.py)). [`self-autopsy.json`](.kiro/hooks/self-autopsy.json) runs PostMortem on its own `uv.lock` and writes [`docs/self-autopsy.md`](docs/self-autopsy.md) ([script](scripts/self_autopsy.py)). It runs on demand, or in the IDE through the [`/self-autopsy`](.kiro/steering/self-autopsy.md) steering command, and again when `pyproject.toml` or `uv.lock` is saved.
- **Property-based tests.** Hypothesis tests in [`tests/property/`](tests/property/) cover the properties from the design (P1-P8, P11-P13). P7 found two line-ending bugs in manifest editing that the unit tests had missed; both counterexamples are now regression tests.
- **Reviewer agents.** Three independent Kiro `semantic_reviewer` sub-agents judged the project: [judge A](docs/reviews/judge-A.md), [judge B](docs/reviews/judge-B.md), [judge C](docs/reviews/judge-C.md) and the [summary](docs/reviews/summary.md). Their findings drove the fixes in commit `d98824d` and the Operating theatre in `a2e59aa`.

MCP servers and Kiro powers were not used.

## Security notes

- **Input.** Uploads are capped at 64 KB and 200 lines, validated against the narrow grammar above, and kept in memory only, never written to disk.
- **pip.** pip never sees user-controlled options. The argument list is built in code: `--isolated --dry-run --ignore-installed --only-binary=:all: --python-version 3.12 --platform manylinux2014_x86_64 --implementation cp --target <temp dir> --index-url https://pypi.org/simple`. The requirements file pip reads is re-serialized from validated objects. `--only-binary=:all:` means no `setup.py` ever runs.
- **Process.** The resolver runs as a subprocess with `shell=False`, closed stdin, a cleared environment and a 60 s timeout, and its temp directory is deleted afterwards. This is process isolation, **not a sandbox**: the worker can reach the network. Strong isolation would need a container.
- **Abuse limits on `/operations`.** The body is capped at 8 KB with at most 10 operations, each IP gets 6 requests per minute, and there is a single resolver slot. A busy resolver returns HTTP 429 with `Retry-After`.
- **Front end.** Text is set only through `textContent`, and only `https` links are rendered.
- **Secrets.** None are needed, and none are logged.

## Project layout

```
app/            FastAPI app: validate, metadata, graph, osv, surgery/, templates, static
tests/          unit/ and property/ (pytest + Hypothesis)
samples/        legacy_flask_requests.txt, the demo patient
scripts/        self_autopsy.py and the hook scripts
.kiro/          specs, steering and hooks
docs/           KIRO_LOG.md, self-autopsy.md, reviews/, plan/
```

## License

MIT, copyright (c) 2026 PostMortem 2.0 contributors. See [LICENSE](LICENSE).