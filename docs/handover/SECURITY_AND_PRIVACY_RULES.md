# SAM — Permanent Security & Privacy Rules

These rules apply across all versions (`V1`–`V100`) and must not be weakened by future changes.

---

## 1. Core Security Principles

- **Execution gate:** `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`.
- **Least privilege:** No admin/elevated execution required for normal operation; restrict DPAPI envelopes and memory directories to the current Windows user only.
- **No secrets in Git:** Never commit API keys, passwords, tokens, DPAPI blobs, `key.envelope`, `.sqlite` databases, journals (`rotation_journal.json`, `wipe_journal.json`), logs, backups, or `local_config.json`.
- **Offline-first & transparent cloud use:** `network_mode: "offline"` is the default. Any future cloud processing (V4+) requires explicit transparency and user permission.
- **No covert recording or capture:** Zero hidden microphone recording; zero automatic permanent conversation capture.
- **External storage approval:** Do not read/write user folders or external backup destinations without explicit user direction and canonical path validation.

## 2. Consent & Incognito Model

- `memory.allow_short_term_persistence` is a **capability/config flag**, **NOT** user consent.
- Every persistent write must satisfy explicit user/session consent; long-term memory requires separate explicit approval (`user_approved=True`).
- **Incognito mode** overrides all other settings and guarantees zero persistent writes and zero filesystem initialization.
- Destructive operations require **exact confirmation phrases** (never generic booleans or env-var bypasses):
  - Restore: `"RESTORE SAM MEMORY"`
  - Live-only wipe: `"WIPE SAM MEMORY"`
  - Backup-inclusive wipe: `"WIPE SAM MEMORY AND BACKUPS"`
  - Plaintext export: explicit `confirm_plaintext=True` (CLI prompts `"EXPORT PLAINTEXT"` on TTY or requires explicit flag).

## 3. Encryption, Keys & Data Hygiene

- **At rest:** `AES-256-GCM` with unique 12-byte nonces, domain-separated AAD, and keyed `HMAC-SHA256` (`HKDF-SHA256` subkeys: `CEK`, `VEK`, `IK`, `BIK`).
- **DPAPI:** Windows DPAPI (`CRYPTPROTECT_UI_FORBIDDEN`) protects the active multi-version DEK envelope; never silently generate a replacement key when an existing DB cannot be unlocked.
- **Portable backups:** Fresh random `snapshot_dek` wrapped with pre-validated `scrypt(N=32768, r=8, p=1)` — never reuse the live DPAPI DEK.
- **Logging:** Privacy redaction (`PrivacyRedactionFilter`, `redact_text`) strips secrets, tokens, PEM blocks, passwords, and memory content. Never log plaintext memories, keys, or passphrases.
- **Export safety:** Active records only (exclude pending-delete/deleted), no cryptographic metadata, canonical path validation with ancestor symlink/junction/reparse-point refusal (`fs_safety.py`), atomic write with fsync and restricted ACLs.
- **Backup retention:** Prune only after verifying replacements; never delete the last valid backup.

## 4. Honest Security & Privacy Limitations

Future docs and UI must continue to state these honestly:
1. **SSD/NVMe deletion:** Normal deletion cannot guarantee physical erasure due to flash wear-leveling.
2. **External backup copies:** `WIPE SAM MEMORY` removes live DPAPI keys/DBs only; `WIPE SAM MEMORY AND BACKUPS` removes SAM-managed backups only, not user-copied external backups.
3. **Lost DPAPI profile:** Losing the Windows user profile without an independent passphrase-protected backup makes live encrypted memory unrecoverable.
4. **Python memory:** Decrypted Python strings cannot be guaranteed to be securely zero-wiped from process memory.
5. **Non-neural retrieval:** Default `hashed_ngram_v1` is lexical/subword similarity, **not** deep neural semantic understanding.
6. **Crash tests vs. hardware power loss:** Automated tests simulate exceptions/interrupted states, not physical power cuts.
7. **User-space TOCTOU:** `os.lstat` checks minimize symlink/junction races but cannot eliminate kernel-level nanosecond races on multi-user hosts.
