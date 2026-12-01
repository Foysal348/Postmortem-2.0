# Judge B — PostMortem 2.0 review

Scope reviewed: working tree at HEAD `93430e2` (diff from first commit `d3bffb5`). I read
`.kiro/**`, `README.md`, `docs/KIRO_LOG.md`, `pyproject.toml`, all of `app/**`, and the
test tree. I ran the suite with `python -m uv run pytest -q`.

Rubric caveat: the official 2026 rules page returned 403, so the criteria below are the
reconstructed ones from the task brief. Where a weight or threshold is a guess I say so.

---

## 1. Scores

| # | Criterion | Score | Rationale (with files) |
|---|-----------|:---:|------------------------|
| 1 | Potential value | 4/5 | Real pain (inherited legacy manifests), and the "simulate before you edit" angle plus explicit Unknowns is genuinely more useful than a flat scan. `app/surgery/*`, `osv.py`, `graph.py` all deliver. Loses a point because value hinges on P1 surgery, and the resolver can't safely run on the planned free host (`worker.py` docstring admits "not a sandbox"). |
| 2 | Implementation of Kiro | 3/5 | Spec-driven work is strong: EARS `requirements.md` (R1–R9), 56 KB `design.md`, `tasks.md` with P1–P14 traceability, and `tasks.meta.json` recording per-task `executionHistory` + `pbtResults` (real Kiro agent runs). Five steering files, including a bespoke `apis.md` added after Kiro invented a field. **But the two planned hooks don't exist, `KIRO_LOG.md` is an empty template, and there's no MCP / power / Crew evidence** — exactly the artifacts the 2026 page highlights. |
| 3 | Quality / creativity of idea | 5/5 | The autopsy metaphor is bound tightly to data: `visual.py` maps every status to a class, severity drives breath rate, Unknown is fog by default. The three verbs (diagnose/operate/compare) are coherent and the strict definitions in `principles.md` keep it honest. |
| — | Costume Contest (UI makes it *more* useful) | 4/5 | Decoration-serves-decision is real in code: data-driven classes, `prefers-reduced-motion` handling and a keyboard path in `app.js`/`drawer.js`, contrast tests in `tests/unit/test_accessibility.py`. Rendered polish is **unverified** (no running URL; I read code and tests, not pixels). |

**Overall estimate: ~3.7 / 5.** A technically excellent P0 with an honest, creative concept,
held back on the Kiro-evidence axis by missing hooks and an empty usage log, and on
shippability by the undeployed state and one red property test.

---

## 2. Bugs and security issues

### B1 — P7 property test fails: diff round-trip corrupts CRLF manifests (HIGH, correctness)
`app/surgery/operations.py` + `tests/property/test_operations_p7.py:61`.
Reproduce: `python -m uv run pytest tests/property/test_operations_p7.py`. Hypothesis
falsifying example: original `'Flask\r\n'`, ops `remove_pin(Flask)` then
`set_pin(Flask, ==1.0)`. `build_edited_manifest` produces `'flask==1.0\n'` (after the
only line is removed the text is empty, so `apply_operation`'s `_newline("")` defaults to
`\n`), but `apply_diff` recomputes the newline from the *original* via
`_newline(original_text)` → `\r\n`, yielding `'flask==1.0\r\n'`. The two disagree, so
P7 (diff applied to original == edited manifest) is violated.
Why it matters: this is the headline property-based-testing win for the Kiro write-up, and
it is currently committed red. The displayed diff and `unified_diff` can also mislabel
line endings on CRLF uploads.
Fix sketch: make newline handling single-sourced. Either carry the original's newline
through every `apply_operation` call (pass `newline=_newline(original_text)` instead of
recomputing on the possibly-empty intermediate), or have `apply_diff` default its newline
from the *edited* text's own endings rather than the original.

### B2 — Resolver endpoint is unauthenticated and each call blocks a worker thread (MEDIUM, DoS)
`app/main.py` `operations_route` → `app/surgery/worker.py` `run_resolver`.
`resolve()` guards concurrency with `threading.BoundedSemaphore(2)` and a 60 s timeout, and
`run_resolver` runs under `asyncio.to_thread`. But the route has no auth and no per-client
limit, so N concurrent `/operations` requests each spin a pip subprocess attempt; beyond 2
they sit blocked holding default-threadpool threads for up to 60 s each. A handful of slow
requests can stall the thread pool and starve other requests (the OSV `after` re-query runs
on top). On the planned Render free instance this is easy to trip.
Why it's only medium: the 60 s timeout and semaphore bound the blast radius, and the memo
cache collapses repeats. Fix sketch: cap in-flight resolver work explicitly (reject with
429 when the semaphore would block, or an `asyncio.Semaphore` gate at the route), and/or
require the operation surface to be a labelled recorded-case mode on the public host, as
`tech.md` already contemplates.

### B3 — Wheel download has no size cap (LOW, memory DoS)
`app/metadata.py` `_read_wheel_metadata` → `wheel_response.content` and
`_extract_metadata_from_wheel` load the whole wheel into memory. `_pick_wheel` prefers the
smallest listed wheel, and the source is PyPI (trusted), so this is low. But a single huge
wheel (or a slow transfer within the 10 s httpx timeout) is unbounded memory. The PEP 658
`.metadata` path is small and sha256-checked; only the full-wheel fallback is exposed.
Fix sketch: stream with a hard byte ceiling (e.g. refuse > a few MB) and fall to Unknown if
exceeded; wheels of one release share Requires-Dist, so a cap rarely bites.

### B4 — Raw resolver reports persist in the temp dir across sessions (LOW, hygiene)
`app/surgery/worker.py` `_keep_report` copies each successful report to
`%TEMP%/postmortem-reports/` and keeps the newest 50. `tech.md` says "do not store
uploaded files beyond the session". These are pip's resolved-package JSON, not the upload
and not secrets, so impact is low, but they do outlive the session on disk. Fix: gate
retention behind a debug flag, or delete on patient eviction.

### Security checks that passed (verified, no action)
- **XSS:** no `innerHTML`/`insertAdjacentHTML`/`document.write` anywhere in `app/static/js/*`;
  `drawer.js`/`app.js` build DOM with `createElement` + `textContent`, `httpsLink` admits
  only `https:` URLs with `rel="noopener noreferrer"`, `osvLink` regex-validates the id.
  `index.html` uses no `| safe` and Jinja autoescape is on.
- **pip argument building (`worker.py`):** argv is constants only; `requirement_lines`
  re-serializes from parsed `ParsedRequirement`s and re-rejects any line with newline/`#`/`\`
  or a leading `-`; `--isolated --only-binary=:all: --dry-run`, cleared env, `shell=False`,
  `stdin=DEVNULL`, fixed index. Matches `tech.md` Security.
- **SSRF (`metadata.py`/`osv.py`):** wheel URLs come only from PyPI JSON `urls[]` and must
  start with `https://`; the one derived URL (`<wheel>.metadata`) is sha256-verified; OSV
  ids are regex-constrained and `quote()`d.
- **Upload limits (`main.py`):** body read is capped before full read (413), UTF-8 enforced,
  multipart `max_files=1`, validator enforces 64 KB / 200 lines, `MAX_PATIENTS=200` eviction.

---

## 3. Weaknesses against the rubric (ordered by score gained per hour)

1. **Empty `KIRO_LOG.md` → weak Kiro write-up (criterion 2).** Impact: high; this is the
   primary evidence a Kiro judge reads, and it's a blank template. Fix: back-fill 6–10
   dated entries from real moments already visible in git — the `apis.md` steering added
   after a hallucinated field (commit `2921632`), the P7 CRLF bug a property test just
   caught, the perf fix (`af311b4`, 42 s → 0.3 s). Effort: **1–2 h.**
2. **No agent hooks (criterion 2).** Impact: high; `05-kiro-start-guide.md` planned two and
   the rubric highlights hooks. Fix: add the two `.kiro/hooks` the guide describes (run
   tests on save of `app/**`/`tests/**`; self-autopsy on `pyproject.toml` change) and show
   them firing in the demo. Effort: **1–2 h.**
3. **Fix the red P7 test (B1) (criteria 2 & 3).** Impact: high per hour; a failing committed
   property test undercuts the "simulation is exact" claim and the PBT story. Effort: **1 h.**
4. **No public URL / deployment (submission gate).** Impact: blocking — without a working
   URL the entry is incomplete. Fix: deploy to Render; on the free host, ship the resolver
   as clearly-labelled recorded cases (per `tech.md`) rather than live pip, and warm the
   instance before judging. Effort: **3–5 h.**
5. **README is a stub + no YouTube demo (submission gates).** Impact: blocking for the
   write-up and the <3 min video. Fix: expand README (what/why, screenshots, the four
   principles, run instructions, live URL) and record the core journey. Effort: **3–4 h.**
6. **Task 15 (report export) unimplemented.** `app/report.py` does not exist; tasks.md marks
   15.1/15.2 `[~]`, and R8/P7-report are P1. Impact: low (P1, out of P0 scope) but it's the
   last listed open task and the "export a surgical report" promise in the product brief.
   Fix: implement `export_report` from the existing `SurgeryReport` model. Effort: **2–3 h.**

---

## 4. Top 5 things to do before submission (in order)

1. **Deploy a working public URL** (Render), with the resolver in recorded-case mode on the
   free tier; confirm the demo patient loads warm. *(Submission gate; also mitigates B2.)*
2. **Fix the P7 CRLF round-trip bug (B1)** so the full suite is green, then re-run
   `python -m uv run pytest -q`.
3. **Back-fill `KIRO_LOG.md`** with concrete dated entries (spec, steering/`apis.md`, the
   P7 PBT catch, the perf fix) — this feeds the write-up.
4. **Add the two planned agent hooks** under `.kiro/hooks` and show them in the video.
5. **Write the README + record the <3 min YouTube demo** of the diagnose → operate → compare
   journey.

---

### Verification notes
- Test run: **1 failed, 879 passed in 33.7 s** (`test_operations_p7.py`). Slowest tests are
  Hypothesis/OSV suites (~2–3 s each); nothing flaky observed in a single run.
- Tests check real behaviour, not tautologies: P5 cross-checks the conflict detector against
  `packaging.SpecifierSet.contains`, P8 proves dedup soundness/completeness over alias sets,
  P12 confirms severity comes only from documented fields, and the CVSS v3 scorer in `osv.py`
  is exercised by `test_osv_p12.py`. The P7 generator is what surfaced B1 — a point in the
  suite's favour, not against it.
- Could **not** verify: live rendered UI polish, accessibility in a real browser, and the
  deployed resolver behaviour (no running instance). Marked unverified above.
- `report.py` absent (task 15 genuinely open). No hooks dir exists. MIT `LICENSE` present
  and `.kiro/` is at repo root — those two submission items are satisfied.
