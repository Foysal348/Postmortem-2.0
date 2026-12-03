---
inclusion: manual
---

# /self-autopsy

Run PostMortem 2.0's own analysis on this repository's dependencies:

1. Run `python -m uv run python scripts/self_autopsy.py` (PowerShell: no `&&`).
2. Read `docs/self-autopsy.md` and summarize: organs by status, torn arteries (conflicts), Unknowns, lines whose
   marker does not apply to the target, and known OSV findings with their ids.
3. Follow `principles.md`: a known OSV finding is not proof of exploitability, no OSV record does not mean safe,
   and a declared graph is not a resolver result.
4. Do not change dependencies on your own; propose upgrades and let the user decide.

The same command runs from `.kiro/hooks/self-autopsy.json` when the Kiro agent saves `pyproject.toml` (or `uv.lock`).
Manual editor saves and `uv.lock` rewrites by `uv` itself do not trigger it; use this command then.
