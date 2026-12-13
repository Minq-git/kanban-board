## Summary
<!-- Describe what changed, why, and any backwards-compatibility notes. -->

## Security & Supply-Chain Checklist
- [ ] **Zero Runtime Dependencies & Zero Trackers:** `pyproject.toml` `dependencies` remains empty (`[]`), no analytics/telemetry SDKs or external CDN `<script>` tags introduced (`python scripts/check_compliance.py` passes).
- [ ] **HTTP, CSRF & URL Hygiene:** Preserves strict CSP (`default-src 'self'`, `img-src 'self' data: blob:`), `Host`/same-origin/CSRF checks, non-loopback auth-token enforcement, and remote URL credential stripping.
- [ ] **No Secrets or Runtime Artifacts:** No keys, tokens, `.env`, or local database/board test artifacts committed.

## Quality Checks
- [ ] `ruff check .` & `ruff format --check .`
- [ ] `basedpyright`
- [ ] `pytest`
- [ ] `python scripts/check_compliance.py`
