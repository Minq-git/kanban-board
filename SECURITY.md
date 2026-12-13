# Security Policy & Vulnerability Disclosure

> **Scope:** Covers the `kanban-board` Python package (`src/kanban_board/`), embedded UI template (`ui.html`), standalone HTTP server (`serve_board`), JSON persistence (`RoadmapStore`), and CI/presubmit hygiene gate (`kanban_board.hygiene`).

---

## Reporting a Vulnerability

If you discover a security vulnerability, XSS vector, CSRF bypass, host/origin validation flaw, or secret-handling issue:

1. **Do NOT open a public GitHub issue** with exploit details or reproduction payloads.
2. **Preferred channel:** Report privately via GitHub **Private Vulnerability Reporting (Security Advisories)** on [`Minq-git/kanban-board`](https://github.com/Minq-git/kanban-board/security/advisories/new).

### Response Targets
- **Acknowledgment:** Within **48 hours** of report receipt.
- **Triage & Severity Classification:** Within **5 business days**.
- **Critical Auth / RCE / XSS Fixes:** Prioritized immediately for hotfix release and coordinated disclosure after remediation.

---

## Security & Privacy Architecture

- **Zero Runtime Dependencies:** `kanban-board` uses Python 3.11+ standard library modules only, keeping the runtime supply-chain attack surface minimal and free of analytics or tracking SDKs.
- **Loopback-First Serving:** `serve_board()` and the `kanban-board` CLI bind to `127.0.0.1` by default and refuse non-loopback binds (`0.0.0.0`, LAN interfaces) unless an explicit high-entropy `--auth-token` / `KANBAN_AUTH_TOKEN` is supplied. On non-loopback binds, tokens are never embedded into served HTML pages and `/api/*` `GET` routes require bearer/header auth.
- **HTTP Hardening:** All responses enforce `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and a strict Content-Security-Policy (`default-src 'self'`, `connect-src 'self'`, `img-src 'self' data: blob:`, `object-src 'none'`, `frame-ancestors 'none'`). State-changing `POST` endpoints verify `Host` headers (anti-DNS-rebinding), same-origin `Sec-Fetch-Site` / `Origin` / `Referer` headers, `Content-Type: application/json`, 2 MiB body limits, non-finite JSON rejection (`NaN`/`Infinity`), and constant-time CSRF tokens (`hmac.compare_digest`).
- **Same-Origin Avatar Proxy & Remote URL Sanitization:** Contributor avatars are served via same-origin `/avatar/<handle>` with strict GitHub username validation, HTTPS TLS 1.2+ connections strictly to `avatars.githubusercontent.com`, a 128 KiB size cap, `image/*` MIME checks, and deterministic SVG initials fallback (preserving strict CSP). Git remote URLs restrict schemes to `http`/`https` and strip embedded credentials (`user:pass@`).
- **Automated Verification:** CI enforces SHA-pinned GitHub Actions, Ruff Google style linting, `basedpyright`, cross-platform tests, CodeQL SAST (`python` & `javascript-typescript`), Gitleaks secret scanning, `scripts/check_compliance.py`, `pip-audit --strict`, CycloneDX SBOM verification, and isolated wheel smoke tests.
