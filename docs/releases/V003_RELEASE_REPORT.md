# SAM V3 (`v0.3.0`) — Release Report

> **Status:** Published as tag `v0.3.0` (merge commit `e7fb27a`).
> **Superseded by `v0.3.1`:** a later audit found defects in restore, rotation, and privacy handling that this report missed. See [V003_1_RELEASE_REPORT.md](V003_1_RELEASE_REPORT.md).
> **Baseline:** Branched from V2 `v0.2.0` (`a13b2ec69685269d62d97eb882b5d1152d4ad58f`); V1 `v0.1.0` (`85e5f7f937eee680c77fc80819c60cb9a34c9041`) intact.

---

## 1. Summary of SAM V3 (`v0.3.0`)

SAM V3 introduces a **local-first, privacy-first, encrypted Memory Foundation** integrated lazily into `SamApp` and exposed via 15 `sam memory` CLI subcommands, with zero cloud APIs, zero model downloads, zero GPU polling, and zero background threads.

### Key Capabilities
- **Encrypted Primary Store (`src/sam/memory/database.py`):** Authoritative SQLite DB (`memory.sqlite`, WAL, FK, `FULL` sync, `schema_migrations`, monotonic `generation_id`). All memory text, summaries, categories, tags, and sources encrypted at rest with `AES-256-GCM` + domain-separated AAD + keyed `HMAC-SHA256`.
- **Encrypted Rebuildable Vector Index (`src/sam/memory/vector_index.py`, `embeddings.py`):** Separate `vector_index.sqlite` with `VEK`-encrypted float32 vectors, `payload_hmac` cross-DB link checks, and default offline lexical/subword embedder `hashed_ngram_v1` (`dim=256`, `is_neural=False`).
- **Cryptographic Foundation & Key Management (`crypto.py`, `errors.py`):** `cryptography>=51.0,<52.0` (`51.0.1`), `HKDF-SHA256` domain separation (`CEK`, `VEK`, `IK`, `BIK`), multi-version Windows DPAPI envelope (`CRYPTPROTECT_UI_FORBIDDEN`), restricted user-only file/directory ACLs, and pre-validated `scrypt(N=32768, r=8, p=1)` backup wrapping.
- **MemoryManager & Locking (`manager.py`):** Strict lock order (`RLock` → Windows `msvcrt.locking` `.write.lock` → `_db` → `_vectors`), fail-closed consent & incognito enforcement, two-phase deletion, `reconcile()`, explicit `degraded` indexing status, truthful `inspect_status(*, verify=False)`, and consent-gated plaintext `export_memories()`.
- **Crash-Safe Coordinated Key Rotation (`rotation.py`):** 6-stage state machine (`KEY_STAGED` → `PRIMARY_ROTATED` → `VECTOR_STAGED` → `VECTOR_SWAPPED` → `PROMOTED` → `FINALIZE`), advisory `rotation_journal.json`, reality-first recovery, same-volume Windows swap preserving `.prev.sqlite`.
- **Authenticated Encrypted Backups & Restore (`backup.py`, `fs_safety.py`):** Fresh random `snapshot_dek` independent of live DPAPI DEK, `BIK`-authenticated `manifest.hmac`, SHA-256 + SQLite + decrypt verification, cryptographically verified retention pruning (last `5` valid snapshots; never deletes last valid backup), exact-phrase `"RESTORE SAM MEMORY"`, startup detection for `restore_staging/` & `.prev.restore.*`, and shared Windows NTFS junction/reparse-point refusal.
- **Consent-Gated Memory Wipe (`wipe.py`):** Exact confirmation phrases (`"WIPE SAM MEMORY"` / `"WIPE SAM MEMORY AND BACKUPS"`), distinct ownership domains, durable `wipe_journal.json`, fail-closed startup, post-wipe lifecycle sync, and honest SSD/external-copy disclaimers.
- **Lazy `SamApp` Integration & CLI (`app.py`, `config.py`, `memory_cli.py`):** Optional validated `memory` config section (V1/V2 backward compatible), zero disk IO/DPAPI unlock at startup, fault-isolated module health, and 15 `sam memory` commands accepting text/passphrases via stdin or interactive TTY only.

---

## 2. Milestone History (`version/v003-memory`)

| Milestone | Commit | Scope | Independent Audit |
|---|---|---|---|
| M1 | `b324884` | Docs, branch, `.gitignore`, `cryptography` dep | Verified |
| M2 | `9bd406f` | `errors.py`, `crypto.py` (DPAPI, HKDF, AEAD, HMAC) | Verified |
| M3 | `4bd8179` | `models.py`, `database.py` (encrypted SQLite store) | Audited PASS |
| M4 | `e6538b9` | `embeddings.py`, `vector_index.py` | Verified |
| M5 | `8256be2` | `manager.py`, `AdvisoryFileLock`, M3/M4 rollback tests | Audited PASS (16/16) |
| M6a | `629eadb` | Multi-version DEK envelope support | Verified |
| M6b | `997c16c` | `MemoryDatabase.reencrypt_all()` | Audited PASS |
| M6c | `be44cc0` | `VectorIndex.reencrypt_all()` + busy-reader test | Audited PASS |
| M6d | `c9e5faa` | Crash-safe coordinated rotation (`rotation.py`) | Audited PASS (18/18) |
| M6e | `39841c6` + `e8cbecc` | `scrypt` backup/restore + `fs_safety.py` + hardening | Audited PASS |
| M6f | `99ba3fa` + `a46a432` | Consent-gated `wipe.py` + lifecycle sync fix | Audited PASS |
| M7a | `bb6fd4b` | `VectorIndex.is_open`, `SamApp`, config, `export_memories()`, `inspect_status()` | Audited PASS |
| M7b | `5039441` | Ancestor reparse walk + 15 `sam memory` CLI commands | Audited PASS |
| M7c | `798388c` | Docs reconciliation, `.gitignore` `wipe_journal.json`, integration tests | Audited PASS |
| M8a | `2ccfbfa` | Version bump to `0.3.0`, release report, verification & rollback drill | Local prep |

---

## 3. M8a Fresh Verification Results

Run on Windows 11, Python `3.12.10` (`.venv`), `PYTHONPATH=src`, synthetic data only:

| Gate | Result |
|---|---|
| `pytest --cov=sam --cov-report=term-missing` | **`151 passed, 0 failed`** (`24.11s`), **`88%` total coverage** (`memory_cli.py`: `93%`, `manager.py`: `93%`, `app.py`: `91%`, `main.py`: `89%`, `backup.py`: `89%`, `vector_index.py`: `89%`, `crypto.py`: `88%`, `database.py`: `86%`, `wipe.py`: `86%`, `rotation.py`: `81%`, `errors.py`: `100%`) |
| `ruff check src tests` | `All checks passed!` |
| `bandit -r src -q` | **`0` issues** |
| `pip-audit` | `No known vulnerabilities found` |
| `detect-secrets` (8 M8a changed files) | **`0` findings** (`"results": {}`) |

---

## 4. Performance Measurements & Methodology

Measured in isolated temporary directories on Windows 11 (`psutil.Process().memory_info().rss`, `time.perf_counter()`, real Windows DPAPI, `dim=256`, `scrypt N=32768, r=8, p=1`):

- `SamApp.start()` (5-run median, lazy unopened `memory`): **`2.67 ms`** (`0` files created under `data/memory/`)
- `SamApp.diagnose(include_gpu=False)` (5-run median): **`0.33 ms`**
- `create_backup()` (2 records + 256-dim vectors + `scrypt`): **`208.67 ms`**
- `verify_backup()` (full ordered verification): **`72.08 ms`**
- `restore_backup()` (into empty directory, fresh DPAPI wrap): **`100.64 ms`**
- Process RSS (full drill): `29.18 MB` → `36.00 MB` (**`+6.83 MB`** delta)
- Threads: **`['MainThread']` → `['MainThread']`** (**`0` background threads**)

---

## 5. Synthetic Rollback & Recovery Drill Results

Executed in disposable temp directories (zero mutation to active project or real user data):
- **V1/V2 baseline intact:** `v0.1.0` → `85e5f7f937eee680c77fc80819c60cb9a34c9041`; `v0.2.0` / `main` → `a13b2ec69685269d62d97eb882b5d1152d4ad58f`.
- **Legacy V2 config compatibility:** `V2_LEGACY_CONFIG_VALID=True` (no `memory` section required).
- **Independent backup restore into empty directory:** `EMPTY_DIR_RESTORE_OK=True` — executed via module-level `sam.memory.backup.restore_backup()`, which restored both DBs + fresh DPAPI `key.envelope` using only the backup passphrase and passed SQLite integrity, exact ID/HMAC correspondence, and payload decryption checks. By contrast, `MemoryManager.restore_backup()` requires an already-open/initialized store; an empty destination must either be initialized first or restored using the module-level helper.

---

## 6. Known Limitations (Honest Disclosure)

1. **Lexical similarity only:** Default `hashed_ngram_v1` computes offline lexical/subword vectors — **not** deep neural semantic understanding.
2. **No automatic conversation capture:** Persistent storage requires explicit consent; `allow_short_term_persistence` is a capability flag, not consent.
3. **SSD/NVMe deletion:** Normal file deletion does **not** guarantee physical erasure due to flash wear-leveling.
4. **Live wipe vs. backups:** `WIPE SAM MEMORY` deletes live DPAPI keys/DBs only — independently passphrase-wrapped backups remain recoverable. `WIPE SAM MEMORY AND BACKUPS` deletes SAM-managed backups only, not external user-copied files.
5. **DPAPI host/user binding:** Active `key.envelope` is bound to the Windows user profile; portable recovery requires an encrypted passphrase-wrapped backup.
6. **Crash simulation vs. hardware power loss:** Automated tests simulate interrupted states and exceptions rather than physical power cuts.
7. **User-space TOCTOU:** `os.lstat` checks reduce symlink/junction risks as far as user-space Python allows, though kernel-level nanosecond races remain theoretically possible on multi-user hosts.

---

## 7. Upgrade & Rollback Instructions

### Upgrade from V2 (`v0.2.0`) to V3 (`v0.3.0`)
```powershell
.\.venv\Scripts\python.exe -m pip install "cryptography>=51.0,<52.0"
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m sam version
.\.venv\Scripts\python.exe -m sam memory status   # Read-only; does not create files
```
Existing V1/V2 `config/local_config.json` files continue to load cleanly without modification.

### Rollback to V2 (`v0.2.0`)
1. Back up `config/`, `data/`, and `backups/` to a safe location.
2. Create an independent encrypted memory backup first if memory is initialized (`sam memory backup`).
3. Check out tag `v0.2.0` (`a13b2ec`) without rewriting Git history.
4. To restore V3 memory later, return to `v0.3.0` and run `sam memory restore <BACKUP_DIR> --confirm "RESTORE SAM MEMORY"`.
