# SAM — Master Handover to Claude (`V1–V3` Complete → `V4+`)

> **Authoritative Entry Point:** This document hands over **SAM — Personal AI Companion** from Antigravity (`V1–V3`) to Claude (`V4` onward).  
> **Active Repository:** `C:\Users\vedan\Projects\SAM`  
> **Public GitHub:** `https://github.com/vedanshsinghyadav/sam-companion`  
> **Current Published Release:** **`v0.3.0`** (merge commit `e7fb27a40b5caf56d9a7f9821216819b90bbdfc6`, verified live on GitHub)  
> **PROTECTED LEGACY REPOSITORY (NEVER ACCESS OR MODIFY):** `C:\Users\vedan\SAM`

## Supporting Handover Documents

1. [PROJECT_STATUS.md](PROJECT_STATUS.md) — Exact live Git, tag, remote, and GitHub Release state + completed/pending milestones.
2. [ARCHITECTURE_REFERENCE.md](ARCHITECTURE_REFERENCE.md) — Verified directory tree, module relationships, public/internal APIs, config schema, and lock ordering.
3. [SECURITY_AND_PRIVACY_RULES.md](SECURITY_AND_PRIVACY_RULES.md) — Permanent security/privacy requirements, consent/incognito rules, wipe semantics, and honest limitations.
4. [DEVELOPMENT_PROTOCOL.md](DEVELOPMENT_PROTOCOL.md) — Mandatory workflow, quality/security gates, and Git release discipline.
5. [FUTURE_ROADMAP.md](FUTURE_ROADMAP.md) — Proposed V4+ direction (clearly marked planned, not implemented).
6. [CLAUDE_FIRST_SESSION.md](CLAUDE_FIRST_SESSION.md) — Exact read-only onboarding checklist for Claude's first session.

*(Also read existing canonical docs: [README.md](../../README.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [VERSION_ROADMAP.md](../VERSION_ROADMAP.md), and [V3_MEMORY_DESIGN.md](../V3_MEMORY_DESIGN.md).)*

---

## A. Project Vision

SAM is a **Windows-first, local-first, privacy-first personal AI companion** designed to evolve across a sequential `V1`–`V100` roadmap (`V{N} = v{N // 10}.{N % 10}.0`).

- **Problem solved:** Most AI assistants are cloud-dependent, forgetful or invasive with user memory, lack consistent identity, and run heavy background processes. SAM gives the user a trustworthy, modular desktop companion whose data and keys stay under the user's local control.
- **Core principles:**
  - **Windows-first & local-first:** Works offline by default (`network_mode: "offline"`).
  - **Free-by-default:** Core capabilities require no paid cloud subscriptions.
  - **Privacy-first & user-owned memory:** Encrypted at rest, explicit consent required for writes, incognito mode blocks all persistent disk writes, and plaintext export/wipe require explicit confirmation.
  - **Personality as a permanent feature:** Defined in `src/sam/personality/constitution.json` (SHA-256 tamper-checked), not an optional plugin.
  - **Low-resource footprint:** No continuous GPU polling, no idle background threads, lazy initialization of heavy subsystems.

---

## B. Product Personality Requirements *(Product Requirements — Voice/AI Layers Not Yet Implemented)*

- **Identity:** Feminine, emotionally present, natural, warm, caring, affectionate, playful, mature, confident, and intelligent. Always transparent that she is an AI (never claims to be human).
- **Languages:** Natural Hinglish, Hindi, and English mirroring the user's style.
- **Modes (constitution exists in V1; conversational AI planned V4+):** Companion/girlfriend-style, best friend, professional assistant, teacher, and researcher.
- **Honesty rule:** No blind agreement — honest, skeptical when warranted, capable of respectfully disagreeing.
- **Desired voice characteristics (planned V5, not implemented):** Natural Indian conversational tone, low-latency interruption/barge-in, offline Hinglish recognition.
- **Wake-word concepts (planned V5, not implemented):** `SAM`, `Samriddhi`, `Hey Samriddhi`, `Baby`, `baccha`, `sunna`, `sunooo`, `yrrrrrrr`.

---

## C. Hardware & Development Environment

- **OS:** Windows 11 (`10.0.26300`, AMD64)
- **Hardware (ROG Strix G16):**
  - CPU: Intel Core Ultra 9 275HX
  - GPU: NVIDIA GeForce RTX 5060 Laptop GPU (`8151 MB` VRAM, driver `591.91` reported in V1 benchmark)
  - RAM: 16 GB (`15748.5 MB` usable reported in V1 benchmark)
- **Python:** **`3.12.10`** — always use `.\.venv\Scripts\python.exe` (or `py -3.12`); bare `py` may select a different Python installation.
- **Test invocation:** `$env:PYTHONPATH = "src"` (configured in `pyproject.toml` for pytest).
- **Low-resource mandate:** No unnecessary background daemons/threads, no continuous GPU wakeups (V1 measured `--gpu` waking RTX 5060 added `~2.4s` vs `15 ms` without GPU).
- **Runtime dependencies (`pyproject.toml`):** `psutil>=6.0,<8.0`, `cryptography>=51.0,<52.0` (only 2 runtime packages).

---

## D. V1 Complete Technical History (`v0.1.0`)

- **Version:** `0.1.0` (`V1`), tag `v0.1.0` → `85e5f7f937eee680c77fc80819c60cb9a34c9041` (tag object `ea49d2e9447ed6417a93575ea533f2c5f55bcc37`).
- **Follow-up commit:** `0237a3f` (`test(v1): add untrusted plugin discovery test and module docs example`).
- **Release status:** Published on GitHub (`2026-12-21T19:22:39Z`, **verified remotely**).
- **Architecture & modules:** Startup/shutdown engine (`src/sam/core/app.py`), validated config with Windows atomic JSON writes & backup-before-write (`src/sam/core/config.py`), path traversal guard (`src/sam/core/paths.py`), basic local module registry (`src/sam/core/modules.py`), SHA-256-locked Personality Constitution Rev `2.0` loader (`src/sam/personality/loader.py`, `constitution.json`), lazy CPU/RAM/disk/battery monitor with optional `--gpu` (`src/sam/monitoring/resources.py`), privacy-redacted rotating logging (`src/sam/core/logging_setup.py`), CLI (`src/sam/cli/main.py`).
- **Dependencies:** `psutil==7.2.2` (1 runtime package).
- **Tests & security (`V001_RELEASE_REPORT.md`):** `51 passed`, `0 failed`, `89%` line coverage; `ruff` clean, `bandit` `0` issues, `pip-audit` clean, `detect-secrets` `0` real secrets (`4` verified pre-V3 false positives).
- **Benchmarks:** `startup_ms = 14.09 ms`, `diagnose_ms = 15.0 ms` (no GPU) / `2438.42 ms` (`--gpu`), `RSS = 23.85 MB` (no GPU) / `23.92 MB` (`--gpu`), `0` background threads, `0` outbound network calls.
- **Limitations:** `nvidia-smi`-only GPU check, unprimed `psutil.cpu_percent(interval=None)`, `PYTHONPATH=src` usage when not editable-installed, no resident daemon.

---

## E. V2 Complete Technical History (`v0.2.0`)

- **Version:** `0.2.0` (`V2`), tag `v0.2.0` → `a13b2ec69685269d62d97eb882b5d1152d4ad58f` (tag object `33b38eac26e5033070b47a213bb19c65e65b87eb`; feature commit `93dfff2`).
- **Release status:** Published on GitHub (`2026-12-21T19:31:57Z`, **verified remotely**).
- **Key upgrades (`src/sam/core/modules.py`):** `DependencySpec` with SemVer bounds (`parse_semver`), cycle/missing/incompatible dependency detection (`_find_cycles`, `validate_dependencies`), topological startup (`resolve_start_order`, `initialize_all`), reverse shutdown (`resolve_shutdown_order`, `shutdown_all`), fault isolation with recovery hints, `diagnose_graph()`, `sam modules --graph` CLI, 100% V1 backward compatibility.
- **Dependencies:** `psutil==7.2.2` (unchanged).
- **Tests & security (`V002_RELEASE_REPORT.md`):** `67 passed`, `0 failed`, `89%` coverage (`modules.py`: `92%`); `ruff`, `bandit`, `pip-audit` clean; `detect-secrets` `0` real secrets (`4` same false positives).
- **Benchmarks (primed 3-run avg, no GPU):** `startup_ms = 5.74 ms`, `diagnose_ms = 6.75 ms`, `rss_mb = 27.76 MB`, `proc_cpu = 1.0%`, `0` background threads.
- **Limitations:** Dynamic plugin loading from `plugins/` remains disabled; `set_enabled(..., cascade=True)` has no transactional rollback on mid-cascade shutdown failure.

---

## F. V3 Complete Technical History (`v0.3.0`)

- **Version:** `0.3.0` (`V3`), branch `version/v003-memory` (`a6e5ac76d516019a13a69da27352ca5766433bd2`), merged `--no-ff` into `main` at **`e7fb27a40b5caf56d9a7f9821216819b90bbdfc6`** (parents: `a13b2ec...` + `a6e5ac7...`).
- **Tag:** Annotated `v0.3.0` (tag object `e16b713b9e132f307758187a6c686e354ae7fd37` → `e7fb27a...`).
- **GitHub Release:** **Published** at `https://github.com/vedanshsinghyadav/sam-companion/releases/tag/v0.3.0` (`2026-12-24T12:43:01Z`, **verified remotely** via GitHub Releases API: `draft: False`, `prerelease: False`).
- **Total V3 diff vs `v0.2.0` (`a13b2ec`):** `41 files changed, 10770 insertions(+), 69 deletions(-)`.

| Milestone | Commit | Scope | Audit Status (per repo reports) |
|---|---|---|---|
| **M1** | `b324884` | Docs, branch, `.gitignore`, `cryptography` dep (`>=51.0,<52.0`) | Verified *(reported)* |
| **M2** | `9bd406f` | `errors.py`, `crypto.py` (AES-256-GCM, DEK, HKDF-SHA256, HMAC-SHA256, Windows DPAPI) | Verified *(reported)* |
| **M3** | `4bd8179` | `models.py`, `database.py` (SQLite primary memory store, WAL, FK, `FULL` sync, migrations, monotonic `generation_id`) | Audited PASS *(reported)* |
| **M4** | `e6538b9` | `embeddings.py`, `vector_index.py` (encrypted rebuildable vector index, `hashed_ngram_v1`, `dim=256`, **non-neural lexical/subword**) | Verified *(reported)* |
| **M5** | `8256be2` | `manager.py`, `AdvisoryFileLock` (CRUD, hybrid search, two-phase delete, reconciliation, consistency checks, M3/M4 rollback tests) | Audited PASS 16/16 *(reported)* |
| **M6a** | `629eadb` | Multi-version DEK envelope support (`stage_next_dek`, `promote_key_version`, `finalize_key_version`) | Verified *(reported)* |
| **M6b** | `997c16c` | `MemoryDatabase.reencrypt_all()` | Audited PASS *(reported)* |
| **M6c** | `be44cc0` | `VectorIndex.reencrypt_all()` + busy-reader test | Audited PASS *(reported)* |
| **M6d** | `c9e5faa` | `rotation.py` (6-stage crash-safe coordinated rotation, advisory `rotation_journal.json`, reality-first recovery) | Audited PASS 18/18 *(reported)* |
| **M6e** | `39841c6` + `e8cbecc` | `backup.py`, `fs_safety.py` (`scrypt N=32768, r=8, p=1`, independent `snapshot_dek`, `BIK` `manifest.hmac`, staged restore, NTFS junction/reparse guard, verified retention pruning) | Audited PASS *(reported)* |
| **M6f** | `99ba3fa` + `a46a432` | `wipe.py` (exact-phrase confirmation, `wipe_journal.json`, lifecycle sync fix after wipe failure) | Audited PASS *(reported)* |
| **M7a** | `bb6fd4b` | `VectorIndex.is_open`, `SamApp` lazy integration, optional `memory` config, `export_memories()`, `inspect_status(*, verify=False)` | Audited PASS *(reported)* |
| **M7b** | `5039441` | `src/sam/cli/memory_cli.py` (15 `sam memory` CLI commands, ancestor reparse-point walk) | Audited PASS *(reported)* |
| **M7c** | `798388c` | Docs reconciliation, `wipe_journal.json` in `.gitignore`, integration tests | Audited PASS *(reported)* |
| **M8a** | `2ccfbfa` | Version bump to `0.3.0`, [V003_RELEASE_REPORT.md](../releases/V003_RELEASE_REPORT.md), rollback drill, independent audit | Audited PASS *(verified in session)* |
| **M8a polish** | `a6e5ac7` | Two corrections in `V003_RELEASE_REPORT.md` (`8` M8a files; `backup.restore_backup()` vs `MemoryManager.restore_backup()`) | Verified *(verified in session)* |
| **M8b** | `e7fb27a` | Push branch, `--no-ff` merge into `main`, post-merge gates, annotated `v0.3.0` tag, push, GitHub Release | **Verified live locally & remotely** |

---

## G. V3 Architecture & Interfaces (Summary)

Full symbol-level map is in [ARCHITECTURE_REFERENCE.md](ARCHITECTURE_REFERENCE.md). Key layers:

- **Core (`src/sam/core/`):** `app.py` (`SamApp`), `config.py` (`ConfigManager`, `validate_config`, `atomic_write_json`), `modules.py` (`ModuleRegistry`, `DependencySpec`), `paths.py` (`ProjectPaths`, `resolve_safe_path`), `logging_setup.py` (`PrivacyRedactionFilter`, `redact_text`), `errors.py` (`SamError` hierarchy).
- **Personality (`src/sam/personality/`):** `loader.py` (`PersonalityLoader`, `PersonalityConstitution`), `constitution.json`.
- **Monitoring (`src/sam/monitoring/`):** `resources.py` (`ResourceMonitor`, `ResourceSnapshot`).
- **Memory (`src/sam/memory/`):** `errors.py`, `models.py`, `crypto.py`, `fs_safety.py`, `database.py`, `embeddings.py`, `vector_index.py`, `rotation.py`, `backup.py`, `wipe.py`, `manager.py`.
- **CLI (`src/sam/cli/`):** `main.py` (`build_parser`, `main`), `memory_cli.py` (15 subcommands: `status`, `init`, `create`, `get`, `list`, `search`, `update`, `delete`, `reconcile`, `rotate`, `export`, `backup`, `verify`, `restore`, `wipe`).

---

## H. Security & Privacy Rules (Summary)

See [SECURITY_AND_PRIVACY_RULES.md](SECURITY_AND_PRIVACY_RULES.md). Highlights: `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`, least privilege, explicit consent (never confuse `allow_short_term_persistence` with user consent), incognito blocks all disk writes, no secrets in Git, honest limitations (SSD wear-leveling, external backups, lost DPAPI profile, Python string zero-wiping, non-neural `hashed_ngram_v1`).

---

## I. Permanent Development Workflow

Every future milestone follows:  
**`INSPECT → UNDERSTAND → PLAN → IMPLEMENT → TEST → REGRESSION CHECK → SECURITY CHECK → REPORT → COMMIT`**  
Details in [DEVELOPMENT_PROTOCOL.md](DEVELOPMENT_PROTOCOL.md).

---

## J. Future Roadmap (`V4+` — Planned, NOT Implemented)

See [FUTURE_ROADMAP.md](FUTURE_ROADMAP.md). Major candidate areas:
- **V4 (proposed):** Local AI / Ollama model abstraction, resource-aware inference, offline-first, explicit cloud fallback.
- **V5 (proposed):** Offline Hinglish STT, wake words, voice identity boundaries, barge-in, natural Indian TTS, mic privacy.
- **V6 (proposed):** Consent-driven memory capture, summarization, contextual retrieval, decay, user memory controls.
- **Later:** Avatar & emotion states, permission-gated PC control, file/app management, browser/Office automation, plugins, Android/smart home, education/wellness/productivity.

*(Note: Check [VERSION_ROADMAP.md](../VERSION_ROADMAP.md) during V4 planning — `V4`/`V5` numbering has historical resource-policy/config-backup entries from V3 reordering that Claude must reconcile with the user before coding.)*

---

## K. Testing & Security Baseline (Post-Merge `e7fb27a`)

| Gate | Command | Verified Result |
|---|---|---|
| Tests + Coverage | `.\.venv\Scripts\python.exe -m pytest --cov=sam --cov-report=term-missing` | **`151 passed in 24.17s`**, **`88%` total** (`4547` stmts, `530` miss) |
| Lint | `.\.venv\Scripts\ruff.exe check src tests` | `All checks passed!` |
| SAST | `.\.venv\Scripts\bandit.exe -r src -q` | **`0` issues** (exit `0`) |
| Dep Audit | `.\.venv\Scripts\pip-audit.exe` | `No known vulnerabilities found` |
| Secrets (8 M8a files) | `.\.venv\Scripts\detect-secrets.exe scan <files>` | **`"results": {}`** (`0` findings) |

*(4 known pre-V3 `detect-secrets` false positives are documented in `V001_RELEASE_REPORT.md` / `V002_RELEASE_REPORT.md`: `src/sam/personality/loader.py:16`, `tests/test_config.py:59`, `tests/test_logging.py:17`, `tests/test_logging.py:20`.)*

---

## L. Git & Release Management

- **Active repo:** `C:\Users\vedan\Projects\SAM` → `https://github.com/vedanshsinghyadav/sam-companion.git`
- **Branches:** `main` (`e7fb27a`), `version/v001-foundation` (`85e5f7f`), `version/v002-modules` (`93dfff2`), `version/v003-memory` (`a6e5ac7`).
- **Tags:** `v0.1.0` → `85e5f7f...`, `v0.2.0` → `a13b2ec...`, `v0.3.0` → `e7fb27a...` (all annotated, all verified locally & remotely).
- **Hard rules:** Never force-push, never rewrite history, never move/delete tags, never publish without explicit user approval, **NEVER access `C:\Users\vedan\SAM`**.

---

## M. Claude's First-Session Instructions

Follow [CLAUDE_FIRST_SESSION.md](CLAUDE_FIRST_SESSION.md): read docs, inspect live Git & V3 source/tests, note any doc discrepancies (such as `VERSION_ROADMAP.md` V4/V5 alignment), produce a **read-only V4 architecture assessment and plan**, and **wait for explicit user approval before writing any code**.
