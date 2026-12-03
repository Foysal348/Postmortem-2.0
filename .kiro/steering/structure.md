# PostMortem 2.0 - Structure

## Layout
```
app/
  main.py            FastAPI routes, analysis pipeline, R11 limits, security headers
  validate.py        R1 input validator
  metadata.py        R2 PyPI JSON -> wheel METADATA -> Unknown
  cache.py           R2.5 SQLite cache with TTL (PyPI, OSV, version lists)
  graph.py           R3/R4/R6 declared graph, conflicts, force remove
  assumed.py         R10 assumed-latest version choice (pure, no I/O)
  osv.py             R5 OSV batch + details + dedup
  visual.py          R9 visual language: data field -> CSS class + legend label
  report.py          R8 surgical report (Markdown + JSON)
  surgery/
    operations.py    R7.1 edited manifest + exact line diff
    worker.py        R7.2-R7.4 isolated pip dry-run (subprocess, timeout, fixed target)
    versions.py      PyPI Simple API (PEP 691) release list + "wheel for the target"
    suggest.py       "Suggest a cure": candidate operations from the declared graph
    plans.py         built-in candidate plans (A, B) for the demo patient, verified live
  models.py          Package, DependencyEdge, Evidence, Advisory, Conflict, Operation, ResolutionResult, SurgeryReport
  templates/         index.html (Jinja2)
  static/
    css/app.css
    js/              app.js (shell), graph.js (Cytoscape organ map), layout.js (pure layout),
                     drawer.js (evidence drawer + force remove), theatre.js (operate, compare,
                     report links), visual.js (mirror of visual.py rules)
    vendor/          Cytoscape.js (vendored, no CDN)
tests/
  unit/              example tests (test_<module>.py), JS tests run under Node
  property/          Hypothesis properties P1-P17 (test_<module>_p<N>.py)
scripts/
  measure_fog.py     cold/warm timing + Unknown share -> docs/fog-baseline.md
  self_autopsy.py    PostMortem on its own uv.lock -> docs/self-autopsy.md
  hooks/             run_related_tests.py (used by .kiro/hooks/*.json)
samples/             legacy_flask_requests.txt (demo patient), unpinned_30.txt (R10.6 timing)
docs/                KIRO_LOG.md, fog-baseline.md, self-autopsy.md, screenshots/, plan/, reviews/
```

## Module responsibilities
- **validate.py** - Strict PEP 508 subset input validator. Reject `-r`, `-c`, `--index-url`, `--extra-index-url`, URLs, VCS, local paths, `-e`, any pip option; enforce size and line limits.
- **metadata.py** - Recover metadata: PyPI release JSON -> wheel `.dist-info/METADATA` (PEP 658 `.metadata` file first; read only, never execute) -> else Unknown. Downloads only from `files.pythonhosted.org`, with byte caps (R11.4).
- **cache.py** - SQLite cache with TTL; failures are cached short or as a durable Unknown, never as success.
- **graph.py** - Declared graph with markers evaluated for one fixed target env (CPython 3.12, Linux x86_64); conflict detector; Force Remove impact ("what dies if I remove this").
- **assumed.py** - Pick the Assumed version for an unpinned package: newest non-yanked release with a target wheel that every declared specifier allows. Never healthy.
- **osv.py** - OSV batch query + per-id details; show raw count and alias-deduplicated count.
- **visual.py** - One table from data to class names and legend labels; `static/js/visual.js` mirrors its rules (parity test).
- **surgery/operations.py** - Build edited manifest + diff per operation; before/after comparison.
- **surgery/worker.py** - Isolated pip dry-run in a separate process with a cleaned environment, fixed target and 60 s timeout.
- **surgery/versions.py** - Release versions from the PyPI Simple API, with yanked and target-wheel flags (version picker, R10).
- **surgery/suggest.py** - Candidate operations for conflicts and lines with no target wheel. Candidates, not recommendations.
- **surgery/plans.py** - Curated demo plans, each verified with a live pip dry-run.
- **report.py** - Surgical report export (Markdown and JSON) from the API payload.
- **models.py** - All shared data models. Package, DependencyEdge, Evidence, Advisory, Conflict, Operation, ResolutionResult, SurgeryReport.
- **scripts/hooks/run_related_tests.py** - Picks the tests related to changed files for the Kiro hooks.
