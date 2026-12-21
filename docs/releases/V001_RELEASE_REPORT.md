# SAM — V1 (`v0.1.0`) Release Report

- **Roadmap Version:** `V1`
- **SemVer / Git Tag:** `v0.1.0`
- **Branch:** `main` & `version/v001-foundation`
- **Platform Tested:** Windows 11 (`10.0.26300`), AMD64, Python `3.12.10`
- **Runtime Dependencies:** `psutil==7.2.2` *(only 1 runtime package)*
- **Release Status:** **Ready to tag & publish `v0.1.0`** (approved by user)

---

## 1. Plain-Language Summary

V1 builds SAM's lightweight, local-first foundation: clean startup/shutdown lifecycle, validated configuration with Windows atomic writes and backup-before-write, safe local module discovery & registry (no untrusted code execution), read-only Personality Constitution Rev `2.0` loader with fail-closed SHA-256 verification and mode validation, lazy CPU/RAM/disk/battery monitor (optional on-demand GPU VRAM check), privacy-redacted rotating logging, and a beginner-friendly CLI (`version`, `--version`, `start`, `health`, `config`, `modules`, `resources`, `personality`, `diagnose`, `shutdown`).

Zero AI models, voice, avatar, cloud APIs, browser automation, PC control execution, or third-party plugins are included in V1.

---

## 2. All 15 Mandatory Testing & Security Gates

| # | Gate | Status | Evidence / Notes |
|---|---|---|---|
| 1 | Unit testing | **PASS** | `pytest`: **`51 passed`**, `0 failed`, `0 skipped` (`89%` total line coverage) |
| 2 | Integration testing | **PASS** | `tests/test_app_lifecycle.py` & `tests/test_cli.py` verify full app/CLI integration & module discovery |
| 3 | Functional testing | **PASS** | All 9 CLI commands + `--version` flag verified with exit code `0` |
| 4 | Regression testing | **PASS** | Full suite re-run cleanly after final additions; `constitution.json` Rev `2.0` SHA-256 verified |
| 5 | Edge-case & fuzz testing | **PASS** | `hypothesis` fuzz tests on `validate_config` & `redact_text`, corrupt/malformed JSON, invalid personality mode, path traversal, concurrent multi-thread config writes |
| 6 | Failure & recovery testing | **PASS** | Corrupt config recovery, transient Windows `PermissionError` retry, tmp cleanup, log fallback, tamper `safe_mode`, module error isolation |
| 7 | Performance testing | **PASS** | `startup_ms = 14.09 ms`, `diagnose_ms = 15.0 ms` (no GPU) / `2438.42 ms` (waking RTX 5060 via `--gpu`) |
| 8 | Resource consumption testing | **PASS** | `process_rss_mb = 23.85 MB` (no GPU) / `23.92 MB` (`--gpu`); zero background threads; GPU never polled continuously |
| 9 | Privacy testing | **PASS** | `network_mode = offline` enforced; redaction masks tokens, keys, passwords, Bearer, PEM, `conversation`, `memory_content` |
| 10 | Dependency vulnerability scanning | **PASS** | `pip-audit 2.10.1`: `No known vulnerabilities found` (no deps changed since scan) |
| 11 | Secret scanning | **PASS** | `detect-secrets 1.5.0`: **`0` real secrets** (`4` verified false positives listed below) |
| 12 | Static code analysis | **PASS** | `ruff 0.17.8`: `All checks passed!` (`0` errors); `bandit 1.9.4`: `0` issues, `0` warnings |
| 13 | Permission & access-control auditing | **PASS** | Path traversal blocked, secret keys rejected in `config/`, untrusted modules rejected, no privileged execution |
| 14 | Plugin security testing | **N/A** | Third-party plugin execution is intentionally disabled in V1 (`V66–V75` scope) |
| 15 | Manual real-world testing | **USER-APPROVED** | Live CLI run executed (`start`, `personality`, `modules`, `resources --gpu`, `shutdown`, `version`, `diagnose`) |

### Verified `detect-secrets` False Positives (4 Total — 0 Real Secrets)
1. `src/sam/personality/loader.py:16` — Public SHA-256 checksum of `constitution.json` (integrity lock, not a secret).
2. `tests/test_config.py:59` — Fake test string (`"must-not-be-here"`) verifying secret-key rejection.
3. `tests/test_logging.py:17` — Fake PEM block fixture (`abc123`) verifying log redaction.
4. `tests/test_logging.py:20` — Fake keyword fixture (`supersecretpass` / `my_secret_key`) verifying log redaction.

---

## 3. Actual Measured Benchmarks (ROG Strix G16)

| Metric | Measured Value |
|---|---|
| Python version | `3.12.10` |
| Startup time (`diagnose` without GPU) | `14.09 ms` |
| Full `diagnose()` duration (without GPU) | **`15.0 ms`** |
| Full `diagnose()` duration (with `--gpu`) | **`2438.42 ms`** *(proves why lazy on-demand GPU querying matters!)* |
| Process RSS memory | **`23.85 MB`** *(no GPU)* / **`23.92 MB`** *(with `--gpu`)* |
| System RAM available at run | `2732.5 MB` / `15748.5 MB` |
| GPU lazy check (`--gpu` only) | `NVIDIA GeForce RTX 5060 Laptop GPU`, `8151 MB` total, `7899 MB` free, driver `591.91` |
| Background polling threads | `0` |
| Outbound network calls | `0` |

---

## 4. Known Limitations

- Runs with `PYTHONPATH=src` until optional editable install (`setuptools`) is added.
- `--gpu` uses `nvidia-smi` only (no Intel/AMD VRAM query yet).
- `psutil.cpu_percent(interval=None)` returns an unprimed/instantaneous sample unless a caller samples twice.
- `tests/` cover `89%` of statements; `src/sam/__main__.py` (`4` lines) and some rare validation error branches are not yet directly exercised.
- `shutdown` writes a stopped state marker because V1 runs no resident background daemon.

---

## 5. Backup & Restore Instructions

- **Config backup:** Automatic timestamped backups are saved under `backups/config/local_config.<UTC>.json.bak` before every write/reset.
- **Reset config safely:** `.\.venv\Scripts\python.exe -m sam config --reset`
- **Roll back to prior release commit:** Back up `config/` first, then check out the desired tag (`git tag --sort=-v:refname` → `git switch -c rollback/<tag> <tag>`).
