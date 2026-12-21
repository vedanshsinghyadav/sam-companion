# SAM — V1 (`v0.1.0`) Release Report

- **Roadmap Version:** `V1`
- **SemVer / Tag Target:** `v0.1.0`
- **Branch:** `version/v001-foundation`
- **Base Commit:** `49179a8` (`main`)
- **Platform Tested:** Windows 11 (`10.0.26300`), AMD64, Python `3.12.10`
- **Runtime Dependencies:** `psutil==7.2.2` *(only 1 runtime package)*
- **GitHub Status:** Pushed to `main` and `version/v001-foundation` (tag `v0.1.0` pending manual Gate 15 verification)

---

## 1. Plain-Language Summary

V1 builds SAM's lightweight, local-first foundation: clean startup/shutdown lifecycle, validated configuration with Windows atomic writes and backup-before-write, safe local module registry (no untrusted code execution), read-only Personality Constitution Rev `2.0` loader with fail-closed SHA-256 verification, lazy CPU/RAM/disk/battery monitor (optional on-demand GPU VRAM check), privacy-redacted rotating logging, and a beginner-friendly CLI.

Zero AI models, voice, avatar, cloud APIs, browser automation, PC control execution, or third-party plugins are included in V1.

---

## 2. All 15 Mandatory Testing & Security Gates

| # | Gate | Status | Evidence / Notes |
|---|---|---|---|
| 1 | Unit testing | **PASS** | `pytest`: `46 passed`, `0 failed`, `0 skipped` (`89%` total line coverage) |
| 2 | Integration testing | **PASS** | `tests/test_app_lifecycle.py` & `tests/test_cli.py` verify full app/CLI integration |
| 3 | Functional testing | **PASS** | All 8 CLI commands (`start`, `health`, `config`, `modules`, `resources`, `personality`, `diagnose`, `shutdown`) verified with exit code `0` |
| 4 | Regression testing | **PASS** | Full suite re-run cleanly after lint fixes; `constitution.json` Rev `2.0` SHA-256 verified |
| 5 | Edge-case & fuzz testing | **PASS** | `hypothesis` fuzz tests on `validate_config` & `redact_text`, corrupt/empty/malformed JSON, path traversal |
| 6 | Failure & recovery testing | **PASS** | Corrupt config recovery, transient Windows `PermissionError` retry, tmp cleanup, log fallback, tamper `safe_mode`, module error isolation |
| 7 | Performance testing | **PASS** | Measured `startup_ms = 5.28 ms` (warm) / `9.79 ms` (first diagnostic run with `--gpu`) |
| 8 | Resource consumption testing | **PASS** | Measured `process_rss_mb = 23.83 MB` (no GPU) / `23.92 MB` (`--gpu`); zero background threads; `GPU_CHECKED: False` by default |
| 9 | Privacy testing | **PASS** | `network_mode = offline` enforced; redaction masks tokens, keys, passwords, Bearer, PEM, `conversation`, `memory_content` |
| 10 | Dependency vulnerability scanning | **PASS** | `pip-audit 2.10.1`: `No known vulnerabilities found` (exit `0`) |
| 11 | Secret scanning | **PASS** | `detect-secrets 1.5.0`: `0` findings across workspace (excluding `.venv/`, `.git/`, `logs/`, `data/`, `backups/`, `__pycache__/`) |
| 12 | Static code analysis | **PASS** | `ruff 0.17.8`: `0` errors (verified after final fix); `bandit 1.9.4`: `0` issues, `0` warnings (exit `0`) |
| 13 | Permission & access-control auditing | **PASS** | Path traversal blocked (`resolve_safe_path`), secret keys rejected in `config/`, untrusted modules rejected, no privileged execution |
| 14 | Plugin security testing | **N/A** | Third-party plugin execution is intentionally disabled in V1 (`V66–V75` scope) |
| 15 | Manual real-world testing | **PENDING** | Awaiting user manual run on ROG Strix G16 before tagging `v0.1.0` |

---

## 3. Actual Measured Benchmarks (ROG Strix G16)

| Metric | Measured Value |
|---|---|
| Python version | `3.12.10` |
| App startup time (`diagnose`) | `5.28 ms` *(warm)* / `9.79 ms` *(with `--gpu`)* |
| Process RSS memory | `23.83 MB` *(no GPU)* / `23.92 MB` *(with `--gpu`)* |
| System RAM available at run | `3172.3 MB` / `15748.5 MB` (`~79.5%` used by OS/apps) |
| GPU lazy check (`--gpu` only) | `NVIDIA GeForce RTX 5060 Laptop GPU`, `8151 MB` total, `7899 MB` free, driver `591.91` |
| Background polling threads | `0` |
| Network calls made by SAM | `0` |

---

## 4. Known Limitations

- `sam` runs via `PYTHONPATH=src .\.venv\Scripts\python.exe -m sam` until the package is optionally installed editable (`setuptools`).
- `resources --gpu` invokes `nvidia-smi` lazily only when `--gpu` is passed; no AMD/Intel GPU VRAM query yet.
- `tests/` cover `89%` of statements; `src/sam/__main__.py` (`4` lines) and several rare validation error branches are not yet directly covered.
- `shutdown` records a clean shutdown marker in `data/runtime_state.json` because V1 runs no resident background daemon.
- Manual user testing (Gate 15) and rollback drill execution are still pending prior to tagging `v0.1.0`.

---

## 5. Backup & Restore Instructions

- **Config backup:** Automatic timestamped backups are saved under `backups/config/local_config.<UTC>.json.bak` before every write/reset.
- **Reset config safely:** `.\.venv\Scripts\python.exe -m sam config --reset`
- **Restore previous Git state:** Back up `config/` first, then run `git switch main` (or `git switch -c rollback/pre-v1 49179a8`).
