# Self-autopsy: PostMortem 2.0 on its own dependencies

Generated 2026-12-01 11:25 by `scripts/self_autopsy.py` (Kiro hook `.kiro/hooks/self-autopsy.json`) in 10.2 s.

- **Patient:** `uv export` of `uv.lock`, runtime dependencies only (43 requirement lines, 0 refused).
- **Analysed for:** CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17).
- **Kind of graph:** a declared graph from the manifest and package metadata. Not a resolver result, and not proof that the app runs.

## Organs by status

| Status | Count |
|---|---|
| healthy | 40 |
| vulnerable | 2 |
| conflict | 0 |
| unknown | 0 |

Healthy means: pinned, metadata recovered, no conflict and no known OSV record. Not a guarantee.

## Torn arteries (conflicts)

None: every declared requirement accepts the pinned version.

## Unknown: no evidence

None.

## Not installed on the target (marker does not apply)

- colorama (line 21): `sys_platform == "win32"`

## Known OSV findings

A known OSV finding is not proof of exploitability; no OSV record does not mean safe.

| Package | Version | Records | Findings (dedup) | Worst severity | OSV ids |
|---|---|---|---|---|---|
| jinja2 | 3.1.5 | 2 | 1 | MODERATE | [GHSA-cpwx-vrp4-4pq7](https://osv.dev/vulnerability/GHSA-cpwx-vrp4-4pq7) |
| starlette | 0.41.3 | 14 | 7 | HIGH | [GHSA-2c2j-9gv5-cj73](https://osv.dev/vulnerability/GHSA-2c2j-9gv5-cj73), [GHSA-7f5h-v6xp-fcq8](https://osv.dev/vulnerability/GHSA-7f5h-v6xp-fcq8), [GHSA-82w8-qh3p-5jfq](https://osv.dev/vulnerability/GHSA-82w8-qh3p-5jfq), [GHSA-86qp-5c8j-p5mr](https://osv.dev/vulnerability/GHSA-86qp-5c8j-p5mr), [GHSA-jp82-jpqv-5vv3](https://osv.dev/vulnerability/GHSA-jp82-jpqv-5vv3), [GHSA-wqp7-x3pw-xc5r](https://osv.dev/vulnerability/GHSA-wqp7-x3pw-xc5r), [GHSA-x746-7m8f-x49c](https://osv.dev/vulnerability/GHSA-x746-7m8f-x49c) |

No known OSV records (40): annotated-doc 0.0.7, annotated-types 0.8.0, anyio 4.16.0, certifi 2026.11.20, click 8.5.1, dnspython 2.9.2, email-validator 2.4.0, fastapi 0.115.6, fastapi-cli 0.0.34, fastapi-cloud-cli 0.11.0, fastar 0.12.0, h11 0.16.0, httpcore 1.0.9, httptools 0.9.0, httpx 0.28.1, idna 3.20, markdown-it-py 4.3.0, markupsafe 3.0.4, mdurl 0.1.2, networkx 3.4.2, packaging 24.2, pip 26.3, pydantic 2.10.5, pydantic-core 2.27.2, pygments 2.21.0, python-dotenv 1.2.4, python-multipart 0.0.34, pyyaml 6.0.4, rich 15.0.0, rich-toolkit 0.20.6, rignore 0.8.1, sentry-sdk 3.0.1, shellingham 1.5.4, typer 0.29.2, typing-extensions 4.16.0, urllib3 2.8.0, uvicorn 0.34.0, uvloop 0.23.0, watchfiles 1.3.0, websockets 17.4.
