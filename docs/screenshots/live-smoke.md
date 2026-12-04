# Live smoke check: PASS

Date: 4 Dec 2026, 01:05-01:08 UTC. Site: https://postmortem-md8d.onrender.com, serving commit `4cd2a8b`. Run by the Kiro agent with the Playwright MCP (Chrome, isolated profile), following `.kiro/steering/live-smoke.md`.

| Step | Result |
|---|---|
| Page and headers | 200; coffin logo present; Content-Security-Policy header present; `/favicon.ico` 200 |
| Summon the demo patient | "The patient is on the slab"; chips: 2 Conflict, 5 Vulnerable, 2 Unknown, 2 Healthy |
| Compare A, B and C | All three survive. Plan A and B: 3 changed lines, 44 known OSV findings left. Plan C: 10 changed lines, 0 left. Constraint pass only; runtime not tested. |
| Operate Plan C | After-surgery overlay shown ("After the surgery (simulation)") |
| Reports | report.md 200 (includes Plan C and the honesty line); report.json 200 |
| Console | 0 errors, 0 warnings for the whole session |

Screenshots: [live-smoke-patient.png](live-smoke-patient.png), [live-smoke-after-plan-c.png](live-smoke-after-plan-c.png).