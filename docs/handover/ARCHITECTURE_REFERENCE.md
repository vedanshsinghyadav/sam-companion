# SAM — Architecture & API Reference (`v0.3.0`)

All paths, classes, and functions below were verified directly against `src/sam/` on commit `e7fb27a40b5caf56d9a7f9821216819b90bbdfc6`.

---

## 1. Repository Layout

```text
src/sam/
├── __init__.py          # __version__ = "0.3.0", ROADMAP_VERSION = "V3", APP_NAME = "SAM"
├── __main__.py          # python -m sam entrypoint
├── cli/
│   ├── main.py          # build_parser(), _emit(), main()
│   └── memory_cli.py    # add_memory_subparser(), handle_memory_command() (15 subcommands)
├── core/
│   ├── app.py           # SamApp (lazy memory integration, module lifecycle, diagnose/health)
│   ├── config.py        # DEFAULT_CONFIG, validate_config(), atomic_write_json(), ConfigManager
│   ├── errors.py        # SamError hierarchy
│   ├── logging_setup.py # redact_text(), PrivacyRedactionFilter, configure_logging(), close_logging()
│   ├── modules.py       # parse_semver(), DependencySpec, BuiltinModule, ModuleRegistry
│   └── paths.py         # resolve_safe_path(), ProjectPaths
├── memory/
│   ├── errors.py        # MemoryError hierarchy (14 exception classes)
│   ├── models.py        # MemoryPayload, MemoryMetadata, MemoryRecord, build_memory_aad()
│   ├── crypto.py        # KeyManager, WindowsDPAPIProtector, HKDF/AES-GCM/HMAC/scrypt helpers
│   ├── fs_safety.py     # NTFS junction/reparse/symlink refusal, safe_rmtree_validated()
│   ├── embeddings.py    # EmbeddingProvider protocol, HashedNgramEmbedder (dim=256, lexical)
│   ├── database.py      # MemoryDatabase (SQLite primary store, WAL, FK, migrations, generation_id)
│   ├── vector_index.py  # VectorIndex (separate encrypted SQLite vector DB)
│   ├── rotation.py      # rotate_keys(), recover_rotation() (6-stage crash-safe state machine)
│   ├── backup.py        # create_backup(), verify_backup(), restore_backup(), prune_backups(), rollback_interrupted_restore()
│   ├── wipe.py          # wipe_memory(), detect_interrupted_wipe(), assert_no_interrupted_wipe()
│   └── manager.py       # MemoryManager, AdvisoryFileLock, result dataclasses
├── monitoring/
│   └── resources.py     # ResourceMonitor, ResourceSnapshot, _query_nvidia_gpu_lazy()
└── personality/
    ├── constitution.json
    └── loader.py        # PersonalityLoader, PersonalityConstitution, compute_sha256()
```

---

## 2. Core & Application Layer

- **`src/sam/core/app.py` (`SamApp`):**
  - `start()`, `discover_builtin_modules()`, `health()`, `diagnose(include_gpu=False)`, `set_module_enabled(module_id, enabled)`, `shutdown()`.
  - Memory is **lazily constructed** — `SamApp.start()` creates zero files under `data/memory/` and never unlocks DPAPI.
  - Fault isolation: `_memory_health_check()` reports memory status without disabling unrelated modules; `_shutdown_memory()` closes handles safely.
- **`src/sam/core/config.py`:**
  - `deep_merge()`, `_scan_forbidden_keys()`, `validate_config()`, `atomic_write_json()`, `ConfigLoadResult`, `ConfigManager` (`load`, `backup_existing`, `save`, `reset_to_defaults`).
- **`src/sam/core/modules.py`:**
  - `parse_semver()`, `DependencySpec` (`is_satisfied_by`, `to_dict`), `SamModule`, `ModuleRecord`, `BuiltinModule`, `ModuleRegistry` (`register`, `get`, `get_dependents`, `validate_dependencies`, `resolve_start_order`, `resolve_shutdown_order`, `initialize_all`, `shutdown_all`, `set_enabled`, `apply_config`, `list_modules`, `diagnose_graph`, `check_health`).
- **`src/sam/core/errors.py`:** `SamError`, `ConfigError`, `PathSafetyError`, `PersonalityIntegrityError`, `ModuleRegistryError`, `ResourceMonitorError`.
- **`src/sam/core/paths.py`:** `resolve_safe_path()`, `ProjectPaths.from_root()`.
- **`src/sam/core/logging_setup.py`:** `redact_text()`, `PrivacyRedactionFilter`, `SafeFormatter`, `configure_logging()`, `close_logging()`.
- **`src/sam/personality/loader.py`:** `compute_sha256()`, `PersonalityConstitution`, `PersonalityLoader.load()` (verifies SHA-256 of `constitution.json`).
- **`src/sam/monitoring/resources.py`:** `ResourceSnapshot`, `ResourceMonitor.snapshot()`, `_query_nvidia_gpu_lazy()`.

---

## 3. Configuration Schema (`config/default_config.json`)

```json
{
  "schema_version": 1,
  "app": { "name": "SAM", "version": "0.3.0", "roadmap_version": "V3" },
  "modes": { "personality_mode": "companion", "resource_mode": "normal", "network_mode": "offline" },
  "personality": {
    "language_mix": "mirror", "warmth": "balanced", "playfulness": "moderate",
    "response_length": "adaptive", "quiet_hours": { "enabled": false, "start": "23:00", "end": "07:00" }
  },
  "logging": { "level": "INFO", "max_bytes": 1048576, "backup_count": 3, "redact_sensitive": true },
  "resources": { "low_ram_free_mb": 2048, "eco_on_battery": true, "lazy_gpu_checks": true },
  "modules": {
    "personality": { "enabled": true }, "resources": { "enabled": true },
    "diagnostics": { "enabled": true }, "memory": { "enabled": true }
  },
  "memory": {
    "required": false, "incognito": false, "allow_short_term_persistence": false,
    "vector_dim": 256, "backup_retention": 5
  }
}
```
V1/V2 `local_config.json` files without the `memory` section remain valid.

---

## 4. Memory Subsystem (`src/sam/memory/`)

### Error Hierarchy (`src/sam/memory/errors.py`)
`MemoryError(SamError)` → `MemoryKeyError`, `MemoryDPAPIError(MemoryKeyError)`, `MemoryEncryptionError`, `MemoryDecryptionError`, `MemoryIntegrityError`, `MemoryValidationError`, `MemoryConsentError`, `MemoryNotFoundError`, `MemoryDatabaseError`, `MemoryBusyError`, `MemoryRotationError`, `MemoryBackupError`, `MemoryWipeError`.

### Cryptography & Key Management (`src/sam/memory/crypto.py`)
- Primitives: `generate_dek()`, `generate_nonce()`, `derive_subkey()`, `derive_memory_keys()`, `derive_backup_manifest_key()`, `encrypt_aead()`, `decrypt_aead()`, `compute_hmac()`, `verify_hmac()`, `require_hmac()`.
- Backup wrapping: `validate_scrypt_params()`, `build_backup_envelope_aad()`, `create_backup_key_envelope()`, `unwrap_backup_dek()`.
- Protection: `DPAPIProtector`, `WindowsDPAPIProtector`, `restrict_envelope_permissions()`, `restrict_directory_permissions()`.
- `KeyManager`: `is_unlocked`, `active_key_version`, `available_key_versions`, `initialize_new()`, `unlock()`, `stage_next_dek()`, `promote_key_version()`, `finalize_key_version()`, `lock()`, plus `encrypt_content`/`decrypt_content`/`encrypt_vector`/`decrypt_vector`/`compute_integrity_mac`/`verify_integrity_mac`/`require_integrity_mac` and their `*_with_version` counterparts.

### Primary Store (`src/sam/memory/database.py`) & Models (`src/sam/memory/models.py`)
- Models: `MemoryPayload`, `MemoryMetadata`, `MemoryRecord`, `build_memory_aad()`, `validate_memory_id()`, `validate_iso_utc()`, `validate_record_options()`, `contains_secret_like_material()`.
- `MemoryDatabase`: `open()`, `close()`, `is_open`, `generation_id`, `schema_version`, `create()`, `get()`, `list_active()`, `list_metadata()`, `list_id_hmac_pairs()`, `pending_delete_ids()`, `distinct_key_versions()`, `reencrypt_all(new_key_version)`, `update()`, `mark_pending_delete()`, `hard_delete()`, `add_relation()`, `get_relations()`, `purge_expired()`, `checkpoint()`, `integrity_check()`, `audit_events()`.

### Embeddings (`src/sam/memory/embeddings.py`) & Vector Index (`src/sam/memory/vector_index.py`)
- `EmbeddingProvider` protocol, `HashedNgramEmbedder(dim=256)` (`hashed_ngram_v1`, offline lexical/subword — **not neural**), `validate_vector()`, `normalize_vector()`, `cosine_similarity()`.
- `VectorIndex`: `is_open`, `open()`, `close()`, `generation_id`, `insert()`, `update()`, `upsert()`, `get()`, `delete()`, `search()`, `list_id_hmac_pairs()`, `distinct_key_versions()`, `reencrypt_all()`, `checkpoint()`, `integrity_check()`, `pack_float32()`, `unpack_float32()`, `build_vector_aad()`.

### Orchestrator & Lock Order (`src/sam/memory/manager.py`)
- **Strict lock order:** `RLock` → Windows `msvcrt.locking` (`AdvisoryFileLock` on `.write.lock`) → `_db` → `_vectors`.
- Dataclasses: `CreateResult`, `UpdateResult`, `DeleteResult`, `SearchResult`, `ReconcileReport`.
- `MemoryManager` public API:
  - Lifecycle: `open()`, `close()`, `is_open`, `inspect_status(*, verify=False)` (read-only; never initializes or creates files).
  - CRUD & retrieval: `create()`, `get()`, `list_active()`, `update()`, `delete()`, `search()`, `reconcile()`, `rebuild_index()`, `verify_consistency()`.
  - Crypto & data lifecycle: `rotate_keys()`, `recover_rotation()`, `create_backup()`, `verify_backup()`, `restore_backup()`, `wipe()`, `export_memories()`.
- **Important distinction on empty-dir restore:** `MemoryManager.restore_backup()` calls `_ensure_open()` and requires an already-open/initialized store. Restoring into a completely empty directory uses module-level `sam.memory.backup.restore_backup()` (or initializing the destination first).

### Rotation, Backup, Wipe & Filesystem Safety
- **`rotation.py`:** `rotate_keys()`, `recover_rotation()`, `RotationResult`, `RecoveryResult`. 6-stage state machine (`KEY_STAGED` → `PRIMARY_ROTATED` → `VECTOR_STAGED` → `VECTOR_SWAPPED` → `PROMOTED` → `FINALIZE`), advisory `rotation_journal.json`, reality-first recovery.
- **`backup.py`:** `create_backup()`, `verify_backup()`, `restore_backup()`, `list_valid_backups()`, `prune_backups()`, `detect_interrupted_restore()`, `assert_no_interrupted_restore()`, `rollback_interrupted_restore()`.
- **`wipe.py`:** `wipe_memory()`, `read_wipe_journal()`, `detect_interrupted_wipe()`, `assert_no_interrupted_wipe()`, `WipeResult`.
- **`fs_safety.py`:** `is_reparse_point_or_symlink()`, `assert_no_reparse_point()`, `ensure_safe_child_path()`, `safe_rmtree_validated()`.

---

## 5. Memory CLI (`src/sam/cli/memory_cli.py`)

Registered under `sam memory <subcommand>` (`15` subcommands):  
`status`, `init`, `create`, `get`, `list`, `search`, `update`, `delete`, `reconcile`, `rotate`, `export`, `backup`, `verify`, `restore`, `wipe`.  
Memory text and passphrases are never accepted as ordinary argv flags (stdin or interactive TTY only).
