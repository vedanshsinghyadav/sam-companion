# SAM V3 (`v0.3.1`) — Release Report

> **Type:** Fix release on top of `v0.3.0` (`e7fb27a`). No new features beyond recovery commands.
> **Publication status:** See the repository's tags and GitHub Releases; it is not repeated here.

## 1. Why This Release Exists

An audit of V1–V3 reproduced defects that the `v0.3.0` report had missed, mostly in recovery, multi-process use, and Hindi handling. This release fixes all 8 High findings and 5 Medium findings.

| ID | Severity | Problem in `v0.3.0` | Now |
|---|---|---|---|
| A-01 | High | Rotating keys while another SAM process was open could lock every process out | Stale keys are detected before each operation; an interrupted rotation is completed |
| A-02 | High | Restore refused when the live store was corrupt, wiped, or missing its key | Restore does not need the live store |
| A-03 | High | A failed restore blocked every later open | Cleaned up automatically; `restore-rollback` command added |
| A-04 | High | A crash during restore cleanup could make restored data unreadable | A restore journal decides whether to finish or undo |
| A-05 | High | A config typo or BOM silently turned incognito off | The setting is kept, or incognito is forced on |
| A-06 | High | Piped Hindi failed or was saved as garbage | UTF-8 input and output; damaged text is refused |
| A-07 | High | Local config and plaintext exports could be committed | Both are git-ignored |
| A-08 | High | Verifying a backup could modify it after a schema change | Verification uses a temporary copy |
| A-09 | Medium | A missing database was replaced by an empty one | Reported and refused |
| A-13 | Medium | Some passwords and private text reached the logs | Whole values are hidden |
| A-17 | Medium | One-character backup passphrases were accepted | 12-character minimum, typed twice, stronger scrypt cost |
| A-18 | Medium | Backups lost original dates | Dates are kept |
| A-19 | Medium | A UTF-16 config crashed startup | Accepted |

## 2. Verification

Windows 11, Python `3.12.10`, synthetic data only.

| Gate | Result |
|---|---|
| `pytest` | 231 passed, 2 skipped, 0 failed (`v0.3.0`: 151) |
| Coverage | 85% including branches. The 88% in the `v0.3.0` report counted lines only |
| `ruff`, `bandit`, `pip-audit` | Clean |
| `detect-secrets` | 2 known false positives (the constitution hash and a test placeholder) |
| Regression proof | The new tests for every finding except A-07 fail on the code before its fix; A-07 was checked with `git check-ignore` |
| Live upgrade | A store created by `v0.3.0` opened, accepted writes, rotated keys, and verified under `v0.3.1` |
| Live rollback | `v0.3.0` then opened and verified that same store |
| Backups | A `v0.3.0` backup restored under the new code, and a new backup restored under `v0.3.0` |

The 2 skipped cases combine a `v0.3.0` leftover state with a cleanup step that had not started, which cannot be told apart from an unverified restore.

One existing test changed meaning: stores with mixed key versions now recover when both keys exist, and are still refused when a key is missing.

**Not tested:** real power loss, a second Windows account or PC, and multi-hour runs.

## 3. Known Open Issues

| ID | Severity | Issue |
|---|---|---|
| A-10 | Medium | Short-term memories get no default expiry, `session` memories survive a restart, and expired ones stay searchable until `reconcile` |
| A-11 | Medium | A corrupt vector index, or a changed `memory.vector_dim`, blocks opening the whole store |
| A-12 | Medium | One corrupt record breaks list, search, export, backup, and rotation |
| A-14 | Medium | Hindi words are split into fragments in search; the fix needs an index rebuild |
| A-15 | Medium | A module that fails to initialize can be reported as healthy |
| A-16 | Medium | `modules.memory.enabled`, `memory.backup_retention`, `memory.required`, and `resources.lazy_gpu_checks` have no effect |
| A-20 | Medium | Search time grows linearly (about 333 ms at 1,500 memories) |
| A-21 | Medium | The data folder depends on the folder SAM is run from |

Low-severity findings also remain, including deleted ciphertext staying in the database file until it is overwritten. The limitations in section 6 of the [`v0.3.0` report](V003_RELEASE_REPORT.md) still apply.

Windows PowerShell 5.1 can turn Hindi into `?` before SAM receives it. SAM refuses text that is entirely `?`, but cannot detect a partly damaged Hinglish sentence. See the README for the one-line setting that prevents this.

## 4. Upgrade from `v0.3.0`

No data migration is needed. Close every SAM process, back up memory, then check out the new version:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m sam version
.\.venv\Scripts\python.exe -m sam memory status --verify
```

- Make a new backup after upgrading. Older backups still restore, but hold the backup date instead of the original dates.
- A backup made with a piped, non-ASCII passphrase on `v0.3.0` may not unlock with the same piped passphrase.

## 5. Rollback to `v0.3.0`

1. If a restore was interrupted, finish it first with `sam memory restore-rollback`.
2. Close every SAM process and copy `config/`, `data/`, and `backups/` somewhere safe.
3. Check out tag `v0.3.0` without rewriting Git history. The store and backups stay readable.
