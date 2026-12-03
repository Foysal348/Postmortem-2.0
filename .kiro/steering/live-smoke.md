---
inclusion: manual
---

# /live-smoke

Smoke-test the deployed app through the Playwright MCP server (`playwright` in `.kiro/settings/mcp.json`:
`@playwright/mcp@0.0.86`, Chrome, `--isolated`, 1440x900). Only our own site:
**https://postmortem-md8d.onrender.com**. Do not open any other URL, submit other forms, or upload files other
than the built-in demo patient.

## Steps
1. **Warm it.** `browser_navigate` to the URL. Render's free instance sleeps when idle and the first request can
   take 30-60 s. If the page is a Render loading screen or times out, `browser_wait_for` the text
   "Summon the demo patient" (up to 90 s), retrying the navigation once.
2. **Console.** `browser_console_messages`: record every error. A `favicon.ico` 404 is known; anything else fails.
3. **Summon.** `browser_click` "Summon the demo patient", then `browser_wait_for` "The patient is on the slab"
   (up to 60 s on a cold cache). Screenshot `live-smoke-01-patient.png`.
4. **Drawer.** In the organ list, click `requests`. Check the drawer title is requests, it shows the torn artery
   to urllib3 (`<1.24,>=1.21.1` against the pin 1.24.1) with its evidence source, and known OSV findings carry
   ids. Screenshot `live-smoke-02-drawer-requests.png`. Close the drawer (Esc).
5. **Compare.** Click "Compare A vs B" and wait until both result cards are shown (each one is a pip dry-run,
   run one after the other; allow up to 120 s). If the plan list has a Plan C, run it too (its own button, or
   the compare button if it now covers C). Screenshot `live-smoke-03-compare.png`.
6. **Verdict and honesty lines.** For every result card, read the verdict ("The patient survives" or
   "The patient dies on the table") and check the honesty line next to it: "Constraints satisfied - runtime not
   tested" for a pass, "Constraints not satisfied for ... - runtime not tested" for a failure. Also check each card
   lists the exact changed manifest lines. A verdict without its honesty line fails the smoke test.
7. **Reports.** Click "Download the autopsy report (Markdown)" and the "JSON" link. Note the saved file paths
   Playwright reports. If a download is not reported, use `browser_evaluate` to `fetch` each link's `href`
   (same origin) and check: HTTP 200, the Markdown starts with `#` and mentions the last surgery, the JSON parses.
8. **Console again.** `browser_console_messages` after the journey; record any new errors.
9. **Screenshots.** Save them under `docs/screenshots/` with the `live-smoke-` names above (if the MCP server
   writes to `.playwright-mcp/`, copy them over). Do not overwrite other files in `docs/screenshots/`.
10. **Note.** Write `docs/screenshots/live-smoke.md`: date and time in UTC, URL, PASS or FAIL per step with one line
    of evidence each (texts seen, timings, console errors, report sizes), and the screenshot names. Then
    `browser_close` and summarize the result in chat.

## Rules
- Follow `principles.md`: a "survives" verdict is a constraint pass, not proof the app runs; a known OSV finding
  is not proof of exploitability.
- Report what you saw; do not fix code during the smoke test. Propose fixes for failures and let the user decide.
- Do not commit; the user reviews the screenshots first.
