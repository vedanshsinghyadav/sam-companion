# SAM V3 (`v0.3.0`) — Approved Memory Foundation Design

> **Status:** Released in `v0.3.0`; recovery and privacy fixes in `v0.3.1` ([report](releases/V003_1_RELEASE_REPORT.md)) and `v0.3.2` ([report](releases/V003_2_RELEASE_REPORT.md)).
> **Branch:** `version/v003-memory` (branched from V2 `main` @ `a13b2ec`)

---

## 1. Core Architecture

- **Authoritative store:** `data/memory/memory.sqlite` (WAL mode, foreign keys, `schema_migrations`, parameterized queries only).
- **Separate rebuildable vector index:** `data/memory/vector_index.sqlite` (WAL mode, encrypted float32 cosine scan, pure Python stdlib).
- **Embedding abstraction:** `EmbeddingProvider` protocol; default built-in **`hashed_ngram_v1`** (`is_neural=False`, `dim=256`, 0 MB download, Hindi/English/Hinglish lexical/subword similarity — *not* deep neural semantics).
- **Zero network calls, zero background threads, zero always-on models, lazy initialization.**

## 2. Encryption, Subkeys & Integrity (`OQ-09`)

- **Library:** `cryptography>=51.0,<52.0` (`AES-256-GCM`, `HKDF-SHA256`, `scrypt`).
- **Key hierarchy (one random 256-bit DEK per generation):**
  - `CEK = HKDF-SHA256(DEK, info=b"sam-content-aead-v1")` — encrypts SQLite payloads & sensitive metadata (`category`, `source`, `text`, `summary`, `tags`).
  - `VEK = HKDF-SHA256(DEK, info=b"sam-vector-aead-v1")` — encrypts vector blobs in `vector_index.sqlite`.
  - `IK  = HKDF-SHA256(DEK, info=b"sam-memory-integrity-v1")` — keyed `HMAC-SHA256` payload integrity tags (no plaintext SHA-256!).
  - `BIK = HKDF-SHA256(snapshot_DEK, info=b"sam-backup-manifest-hmac-v1")` — authenticates backup manifests.
- **Unique 96-bit `os.urandom(12)` nonce** per insert and update.
- **Domain-separated AADs:**
  - Memory payload: `mem|v{schema_version}|kv{key_version}|{memory_id}|{tier}|{privacy_level}`
  - Vector blob: `vec|v{schema_version}|kv{key_version}|{memory_id}|{model_id}|{dim}`
  - Backup envelope: `backup|v1|{backup_id}|kv{key_version}`
- **Windows DPAPI envelope (`data/memory/key.envelope`):** Uses `CryptProtectData`/`CryptUnprotectData` with `CRYPTPROTECT_UI_FORBIDDEN`. Fails closed (`MemoryKeyError`) if missing, corrupt, wrong Windows user, or non-Windows host — **never** generates a replacement key over an existing DB.
- **No plaintext FTS5 by default** (`allow_plaintext_fts = false`).
- **Audit table hygiene:** `memory_audit_events` stores `memory_id_hmac`, `action`, `outcome`, `error_code`, `created_at` — never raw content, tags, categories, or user input echoed in exceptions.

## 3. Crash-Safe Key Rotation & Reality-First Recovery

1. **`PREPARE_KEY`:** Persist `{N, N+1}` in `key.envelope` (DPAPI-wrapped, atomic write) + journal `KEY_STAGED`.
2. **`REENCRYPT_PRIMARY`:** Re-encrypt all rows in one SQLite transaction with `CEK_{N+1}`/`IK_{N+1}` + fresh nonces + `key_version=N+1`, checkpoint WAL, update journal `PRIMARY_ROTATED`.
3. **`REBUILD_VECTOR_STAGED`:** Build `vector_index.rotating.sqlite` with `VEK_{N+1}`, run `PRAGMA integrity_check` + HMAC/decrypt checks + WAL checkpoint + close connections + `fsync`, update journal `VECTOR_STAGED`.
4. **`SWAP_VECTOR` (multi-file Windows protocol):** Close live connections → checkpoint → rename live `vector_index.sqlite` → `vector_index.prev.sqlite` → remove orphaned `-wal`/`-shm` → rename `rotating` → `vector_index.sqlite` → verify read-only (`integrity_check` + `key_version == {N+1}`) → delete `prev.sqlite` only after verification passes.
5. **`VERIFY_AND_PROMOTE`:** Confirm `0` rows on `< N+1` in both DBs + AEAD/HMAC check → atomically set `active_key_version = N+1` (keeping retiring `DEK_N`), update journal `PROMOTED`.
6. **`FINALIZE`:** Drop retiring `DEK_N` from active `key.envelope`, delete `rotation_journal.json`.

**Recovery rule:** Inspect actual DB `DISTINCT key_version` + `key.envelope` **first** — never abort solely on a stale journal. If primary already committed `{N+1}` while journal still says `KEY_STAGED`, **resume forward**. Mixed `{N, N+1}` rows or missing required DEKs **fail closed** without destroying either key.

## 4. Generation-Locked Consistent Backups (`OQ-12`)

- Local-only under `backups/memory/` (gitignored), retain last **`5` snapshots** (auto-prune oldest with explicit notice).
- Both DBs carry monotonic **`generation_id`** (`memory_meta` / `vector_meta`), incremented on every committed mutation.
- Snapshot acquires in-process `threading.RLock` + cross-process Windows `msvcrt.locking` (`data/memory/.write.lock`), runs `reconcile()`, verifies `pending_delete_count == 0` and matching `generation_id == G`.
- Snapshots both DBs via SQLite `Connection.backup()` into `backups/memory/.staging-<backup_id>/`.
- Verifies `PRAGMA integrity_check`, `generation_id == G`, `key_version`, and exact `(memory_id, payload_hmac)` set equality across **both staged DBs**.
- Writes `backup_key.envelope` (`scrypt(N=2**17, r=8, p=1)` + `AES-256-GCM` wrapped snapshot DEK; `v0.3.0` used `N=2**15`, and each envelope stores its own parameters), canonical `manifest.json`, and `manifest.hmac` (`HMAC-SHA256` via `BIK`), then atomically renames `.staging-<backup_id>/` → `<backup_id>/`.
- On any failure: never publish partial backup; clean staging; always release locks in `finally`. On restore: unwrap DEK → verify `manifest.hmac` with `hmac.compare_digest()` **before trusting manifest fields** → verify file SHA-256 hashes → stage & integrity-check → swap.

## 5. Consent, Incognito & Honest Deletion Guarantees

- **No automatic permanent conversation storage.** `long_term` requires `user_approved = 1`; `short_term` uses `ttl` or `session` (`24 h` by default; expired rows are deleted before any read, and `session` rows when the process that wrote them closes memory); `incognito=True` blocks all persistence.
- **Two-phase delete:** Set `delete_state = 'pending_delete'` (immediately invisible) → delete vector + checkpoint + verify absent → hard-delete SQLite row + checkpoint + verify absent → return `deleted` only when both confirm absence (otherwise `partial`, finished by `reconcile()`).
- **Five deletion levels:**
  1. Logical deletion (`pending_delete` hiding)
  2. Database-level deletion (hard delete + WAL checkpoint)
  3. Live crypto-shredding (`sam memory wipe` — deletes live DPAPI `key.envelope`, live DBs & `-wal`/`-shm`; **does NOT invalidate independently passphrase-wrapped backups!**)
  4. Backup deletion (`sam memory wipe --include-backups` — also deletes SAM-managed folders & wrapped keys in `backups/memory/`, not external user copies)
  5. Physical SSD erasure — **never promised** (NVMe wear-leveling).

## 6. Sequential Milestones

- **M1 (`b324884`):** Branch `version/v003-memory`, docs alignment, `.gitignore` hardening, `cryptography` dep & audit.
- **M2 (`9bd406f`):** `MemoryError` hierarchy + `crypto.py` (DPAPI envelope, HKDF subkeys, AEAD, HMAC) + adversarial tests.
- **M3 (`4bd8179`):** `models.py` + `database.py` (migrations, WAL, FK, `generation_id`, encrypted payload, audit) + DB/migration tests.
- **M4 (`e6538b9`):** `embeddings.py` (`hashed_ngram_v1`) + `vector_index.py` (encrypted `VEK` + AAD) + adversarial vector tests.
- **M5 (`8256be2`):** `manager.py` (consent/incognito, hybrid search, 2-phase delete, `reconcile`, Windows `msvcrt.locking` advisory lock) + M3/M4 rollback tests.
- **M6 A–F (`629eadb` → `a46a432`):** Multi-version DEK envelope, transactional primary & vector `reencrypt_all()`, crash-safe coordinated rotation + advisory `rotation_journal.json`, `scrypt` independent encrypted backups/verify/staged restore, `fs_safety.py` (canonical path & Windows NTFS junction/reparse-point guard), startup detection for `restore_staging/` & `.prev.restore.*`, consent-gated `wipe.py` (`wipe_journal.json`), and post-wipe lifecycle synchronization.
- **M7a (`bb6fd4b`):** `VectorIndex.is_open`, `restrict_directory_permissions()`, truthful `inspect_status(*, verify=False)`, consent-gated `export_memories()`, optional `memory` config schema, and lazy `SamApp` integration.
- **M7b (`5039441`):** Full ancestor reparse-point walk for exports + `sam memory` CLI (`status`, `init`, `create`, `get`, `list`, `search`, `update`, `delete`, `reconcile`, `rotate`, `export`, `backup`, `verify`, `restore`, `wipe`).
- **M7c (`798388c`):** Documentation reconciliation, `detect-secrets` fixture cleanup, and targeted CLI/V2-config integration coverage.
- **M8 (`2ccfbfa` → `e7fb27a`):** Version bump to `0.3.0`, release verification, rollback drill, `V003_RELEASE_REPORT.md`, and release.
- **`v0.3.1`:** Restore journal, stale-key detection between processes, UTF-8 CLI, and backup passphrase rules (see [CHANGELOG](../CHANGELOG.md)).
