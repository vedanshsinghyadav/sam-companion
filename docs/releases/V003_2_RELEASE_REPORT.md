# SAM V3 (`v0.3.2`) — Release Report

> **Type:** Fix release on top of `v0.3.1`. No new features.

## 1. What Is Fixed

| ID | Severity | Problem in `v0.3.1` | Now |
|---|---|---|---|
| A-10 | Medium | Short-term memories never expired by default, and expired ones stayed searchable | They expire after 24 hours, and expired ones are deleted before any read |
| A-11 | Medium | A damaged search index, or a changed `memory.vector_dim`, blocked all memory | The index is rebuilt from the primary database |
| A-12 | Medium | One damaged record broke list, search, export, and backup | Healthy memories still work, and damaged IDs are reported |

See the [changelog](../../CHANGELOG.md) for behavior changes.

## 2. Verification

Windows 11, Python `3.12.10`, synthetic data only.

| Gate | Result |
|---|---|
| `pytest` | 252 passed, 2 skipped, 0 failed (`v0.3.1`: 231 passed) |
| Coverage | 86% including branches |
| `ruff`, `bandit`, `pip-audit` | Clean |
| `detect-secrets` | 2 known false positives |
| Regression proof | New tests for each finding fail on `v0.3.1` code |
| Live upgrade and rollback | A store made by `v0.3.1` worked under `v0.3.2`, including after index and record damage, and `v0.3.1` could read it afterwards |

**Not tested:** real power loss, a second Windows account or PC, and multi-hour runs.

## 3. Known Open Issues

- A-14, A-15, A-16, A-20, A-21, and the low-severity findings in the [`v0.3.1` report](V003_1_RELEASE_REPORT.md) remain open.
- Damage to a record's key-version number, rather than its content, may still block opening memory (found by code review, not tested).
- `sam memory status --verify` is read-only, so it reports a damaged index as `failed` until another command rebuilds it.
- Short-term memories saved by `v0.3.1` or earlier without an expiry are kept.

## 4. Upgrade and Rollback

No data migration is needed. Close every SAM process and back up memory before changing versions. To roll back, check out tag `v0.3.1`; the store and backups stay readable.
