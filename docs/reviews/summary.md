# Review summary: three independent judges

Date: 30 Nov 2026. Full reports: `judge-A.md` (value, idea, submission readiness), `judge-B.md` (Kiro evidence, correctness, security, tests), `judge-C.md` (Costume Contest UI, usability, copy honesty, accessibility, front-end bugs).

Limits of this review:
- The official Kiroween 2026 rules page returns HTTP 403 to our tools. The rubric was reconstructed from last year's criteria (potential value, implementation of Kiro, quality of the idea), the Costume Contest description and the team's own notes. Check the submission requirements on the real page.
- No judge saw the page in a browser. UI scores come from reading the code.

## Scores (1-5)

| Criterion | A | B | C | Mean |
|---|---|---|---|---|
| Potential value | 3 | 4 | 3 | 3.3 |
| Implementation of Kiro | 3 | 3 | 3 | 3.0 |
| Quality / creativity of the idea | 4 | 5 | 4 | 4.3 |
| Costume Contest UI | 4 | 4 | 3 | 3.7 |
| Overall | 3.4 | 3.7 | 3.3 | ~3.5 |

Judge A estimates about 4.0-4.2 if the actions below ship.

## Where all three agree

1. **Operate/Compare is not in the UI.** `POST /api/patients/{id}/operations` works, but nothing in the page calls it, so the "perform surgery" half of the tagline is invisible.
2. **Kiro evidence is thin beyond specs and steering.** Two hooks were planned (`docs/plan/05-kiro-start-guide.md`) and none exist. `docs/KIRO_LOG.md` is empty and the README says nothing about Kiro. The spec and steering themselves were rated highly.
3. **Submission items are missing:** deploy config and public URL, README (still "Work in progress"), video. `LICENSE` names the wrong holder.
4. **The demo resolver fails for a different reason.** `MarkupSafe==1.0` has no wheel, so pip stops there and never reaches the urllib3 conflict. Judge C verified two plans live; both survive with exactly 3 changed lines:
   - Plan A: `urllib3==1.23`, `MarkupSafe==2.1.5`, `itsdangerous==1.1.0`
   - Plan B: `requests==2.20.0` plus the same two pins
5. **Property test P7 fails on CRLF files** (confirmed by re-running): `Flask\r\n`, remove the pin, then pin it again, gives `\n` instead of `\r\n`.

## Bugs (merged from the three reports)

| Severity | Problem | Fix |
|---|---|---|
| High | P7 CRLF: line endings lost once the manifest becomes empty during a sequence of operations | Keep the original file's line ending through all operations (`app/surgery/operations.py`) |
| Medium | Clicking a torn-artery edge shows nothing | Open the requirer's drawer with the conflict section first |
| Medium | Opening another organ while a force remove is in flight starts a second request; a late response reopens the banner, even on a new patient | Per-request token; ignore stale responses |
| Medium | `/operations` has no body limit or throttle; the resolver can be tied up (DoS) on a public URL | Body cap, per-IP rate limit, single-slot resolver queue; recorded mode on the hosted demo |
| Medium | Markers on manifest lines are ignored (`app/graph.py` ~148-155), so a Windows-only pin enters the Linux target graph | Evaluate root markers against `TARGET_ENV` |
| Low-Medium | Evidence "Fetched at" shows analysis time even for cached data (breaks "evidence over assumptions") | Keep the real fetch time in the cache and show it |
| Low-Medium | Fog animation overrides force-remove dimming | No animation on dimmed or removed nodes |
| Low | Errors read "Line 0: Line 0: ...": 0-based and prefixed twice | 1-based line numbers, prefix once |
| Low | Uncapped wheel download; resolver reports stay in temp; patients outlive the session | Size cap; TTL |
| Low | Skip link points into a hidden section; errors are announced twice to screen readers | One-line fixes |

UI points from judge C:
- **Inverted hierarchy:** healthy organs are the brightest objects, so the eye goes to the least important nodes.
- **Colours with two meanings:** green means "infected" on organs but "steady" on the monitor, and amber has two meanings too.
- **Severity has no visual:** the brief promised breathing speed by severity; every vulnerable organ breathes at the same rate today.

## The 5 things to do before submission

1. **Deploy (1.5-2 h).** Add `render.yaml`, run the sample, force remove and Plan A on the live URL. Decide whether the hosted resolver runs live (rate-limited) or shows clearly labelled recorded results.
2. **Quick fixes (2-3 h):**
   - P7 CRLF, so the suite is green
   - the `LICENSE` holder
   - line numbers
   - torn-artery click
   - the force-remove race
   - fog dimming
3. **"Operating theatre" UI (6-8 h, before the 2 Dec freeze):**
   - Set pin and Remove pin in the drawer
   - a Plan A/B tray
   - Operate shows the verdict with "runtime not tested" next to it
   - the diff as sutures, and OSV before vs after, side by side
4. **Kiro evidence (about 3 h):**
   - two hooks in `.kiro/hooks`
   - real `KIRO_LOG.md` entries: the `apis.md` correction, the flask METADATA fallback, P7 catching CRLF, 42 s to 0.3 s, the stale banner
   - "How Kiro was used" in the README
5. **Finish:** README, a video under 3 minutes, and submit early on 4 Dec.