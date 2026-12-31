# Changelog

All notable changes to **SAM — Personal AI Companion** will be documented in this file.

Format inspired by [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Official version mapping (`OQ-16`): **`V1 = v0.1.0`, `V2 = v0.2.0`, …, `V10 = v1.0.0`, …, `V100 = v10.0.0`**.

---

## [1.1.0] — V11 (2026-12-31) — Performance, Control Center & Windows App

See the [V11 design](docs/V11_CONTROL_CENTER_DESIGN.md).

### Added
- **A window for everything:** Chat, personality, voice, avatar, AI models, features, memory, permissions, and system. Daily use needs no terminal.
- **SAM on the desktop and in the Start menu,** with her own icon. Opening her again shows the open window. Optional: an icon by the clock, with a yellow dot while the microphone is on, and opening when you sign in.
- **`Install SAM.cmd`** for a new computer. It asks before each download.
- **Updates on request,** checked and tried before use, with a way back. If a new version does not open, SAM goes back by herself.
- **One settings engine:** Every change is checked, saved safely, and backed up. More access needs a yes that names it. Settings can be exported, imported, reset, and restored.
- **Settings count at once,** without starting SAM anew.
- **A model manager** that shows what is loaded and what it needs, and frees SAM's own unused models when Windows runs out of memory.
- **A volume for her voice,** a careful start after crashes, and a report about problems without private contents.
- **`sam app`** with `install`, `status`, `check`, `update`, `rollback`, `report`, and `uninstall`.

### Changed
- Commands start about a third faster, because they load only what they need.
- Speech needs about 740 MB less reserved memory, and frees almost everything afterwards.
- `.\sam` works without installing the project into Python first, and uses the updated version after an update.
- Several SAM programs can change settings at the same time without undoing each other.
- `.\sam memory wipe` also removes the encrypted copies that SAM makes before updates.

### Fixed
- Two independent reviews before the release found 80 faults, mostly in the new window, the settings, and the installer. Two small ones are accepted, and the others are repaired. The [status report](docs/releases/V11_STATUS_REPORT.md#5-found-and-repaired-while-testing) names the most important ones.

No new package.

## [1.0.0] — V10 (2026-12-25) — Vision, Awareness & Connected Devices

Off by default. See the [V10 design](docs/V10_VISION_DESIGN.md).

### Added
- **`sam vision`:** SAM looks once, when you ask, at a window, the whole screen, a copied picture, or a file, and reads the text. You can copy or export it.
- **Reading pictures and PDF pages,** next to the Office and text files of V9. English works without any download, Hindi in pictures if you install Tesseract.
- **Errors explained:** What stands there, what Windows or SAM's own list says about it, and what is only a guess.
- **Buttons and fields of a window,** also to press or fill in after a typed yes.
- **One camera picture** after a typed yes, with a clear sign. The camera needs its own permission.
- **Plain requests in conversations,** such as "look at my screen" or "yeh error kya hai".
- **`sam phone`** for a paired Android phone over ADB, and **`sam home`** for lights, switches, sensors, and scenes of Home Assistant. Not yet tried with a real phone or server.
- **An eye next to the avatar** while SAM looks.
- **Five permissions:** `screen`, `input`, `camera`, `phone`, and `home`. Older config files work unchanged.

No new package.

## [0.9.0] — V9 (2026-12-25) — PC Intelligence & Automation

Off by default. See the [V9 design](docs/V9_PC_AUTOMATION_DESIGN.md).

### Added
- **`sam pc`:** 48 actions for the system, apps, files, documents, websites, projects, commands, and settings.
- **One permission gate:** Every change is shown first and needs a yes that is tied to exactly that plan, works once, and expires after two minutes. Results are checked before SAM says "done".
- **Permissions by area, folder, app, and website,** which count at once when you take them back.
- **Undo** for moves, copies, new files, and sorted folders. Nothing is overwritten or deleted permanently.
- **Workflows,** built in and your own, that stop at the first problem.
- **Plain requests in conversations,** such as "open Notepad" or "mera laptop slow kyun hai". The AI model cannot start an action.
- **A log of all actions** without contents, in `data/pc/audit.jsonl`.
- **`pc_control` module and `pc` config section.** Older config files work unchanged.

- **`sam pc open-apps any`** lets SAM open every installed app at once, without a yes or no, also several from one sentence. Off by default. Closing apps and all other changes still need a yes.
- **"Mic off" by voice** closes the microphone until you press `M`. **"Chup"** or "be quiet" ends the conversation, and SAM waits to be called.

### Changed
- `network_mode` can be `online_approved`, only while you allow the browser area.

### Fixed
- SAM answered "mic off" as if she had stopped listening, but the microphone stayed on.
- Requests such as "Theek hai. Open Notepad" were not understood because of the words in front.
- The AI model claimed to open apps, or that they were allowed. Such claims are now replaced before you hear them.
- The commands that SAM told you to type did not work, because Windows does not know `sam`. `.\sam` now works in the project folder, and SAM shows each command ready to copy.
- One clear request among other sentences, and some misheard ones such as "Open mode pad", are understood. SAM still asks first.
- "Calculator allow" made the AI model claim that permission was given. SAM now names the command to type, also when an app or website is not allowed yet.

No new package.

## [0.8.0] — V8 (2026-12-25) — Lightweight 2D Avatar

Not yet tried in a spoken conversation with a real person. See the [V8 design](docs/V8_AVATAR_DESIGN.md).

### Added
- **A 2D figure of SAM on the desktop:** She blinks, looks around, shows ten expressions, and moves her mouth with the sound of her voice. Off by default; turn it on with `sam avatar on`.
- **Signs for what SAM is doing:** Listening, thinking, muted, a problem, and an open microphone.
- **A face that fits the mood** V7 noticed. Weak signs keep it neutral, and answers do not change.
- **A see-through window** you can drag, resize, minimize, and close. It takes no keyboard focus and remembers its place.
- **`sam avatar`, key `V` in standby, and `/avatar` in `sam chat`.**
- **`avatar` module and config section:** Size, place, animation, lip-sync, intensity, and performance. Older config files work unchanged.
- **Your own characters** as one checked JSON file that cannot run code.

No new package. The figure needs 2 to 6% of one processor core and 5 MB of RAM.

## [0.7.0] — V7 (2026-12-25) — Emotional Intelligence & Adaptive Personality

Measured with typed messages and computer-made voices, not yet systematically with real people. See the [V7 design](docs/V7_EMOTIONAL_DESIGN.md).

### Added
- **Answers that fit the mood:** SAM notices clear signs of joy, sadness, frustration, worry, confusion, uncertainty, and tiredness in Hindi, English, and Hinglish. She treats them as guesses and stores nothing.
- **A fixed, model-free answer if somebody is in danger,** with the helplines 14416 (India) and 112. It finds clear wording, not every hint.
- **Modes that differ audibly, and modes of your own:** `sam companion`, "teacher mode" in a conversation, or `/mode` in `sam chat`. A mode cannot change SAM's identity or rules.
- **`sam companion` and the `companion` config section:** Turn reactions off, choose their intensity, and set how SAM addresses you in Hindi. Older config files work unchanged.
- **Preferences you asked SAM to remember are known in every conversation.** Saved moods are never brought up unasked.
- **"Forget that …" / "… bhool jao":** Deletes one note after a yes.
- **Slightly slower or livelier speech** that fits the mood, with the installed voices.
- **`/mood` in `sam chat`** shows what SAM noticed.

### Changed
- "Who are you?", "Are you human?", and "Which AI model are you?" have fixed, honest answers.
- SAM no longer says that she misses you or is sad without you, and disagrees more clearly.
- Typed Hinglish is answered in Hinglish more reliably.

## [0.6.0] — V6 (2026-12-25) — Conversation Engine

Measured with a real model in simulated conversations. One short conversation with a real voice worked; interruptions by a real voice have not been tested. See the [V6 design](docs/V6_CONVERSATION_DESIGN.md).

### Added
- **`sam chat`:** A typed conversation in Hindi, English, or Hinglish. `Ctrl+C` stops an answer, and `sam chat status` shows whether a model is ready.
- **Spoken conversations in `sam voice standby`:** Follow-up questions without a wake phrase, unfinished sentences, and answers that are spoken while they are still being written.
- **Interruptions:** Say a wake phrase while SAM speaks. The microphone is open during an answer unless `conversation.barge_in` is `off`, and the screen shows it.
- **Local AI models:** SAM runs `llama-server` as a private process, or uses your own server on this computer. No cloud service and no paid API.
- **Memory with consent:** "Remember that …" asks first and saves one note to encrypted memory after a yes. Logins and card numbers are refused.
- **`conversation` module and config section:** Older config files work unchanged.
- **`tools/get_chat_model.py` and `tools/chat_benchmark.py`:** An approved, verified download, and repeatable measurements.

### Changed
- "Nothing was heard after the wake phrase" is now shown instead of silently returning to standby.
- **Faster answers by voice:** Whisper looks at about 10 s of sound instead of always 30 s, and recognition starts during the pause at the end of a message. In a simulated conversation SAM began to speak after about 3 s instead of 9 s.
- Both speech models stay in memory during a conversation if enough RAM is free.

### Fixed
- Pressing `C` or `M` while the microphone is unavailable no longer makes SAM retry without a pause.
- A speaker that disappears during an answer no longer ends standby.
- With `speak_reply: false`, `Q`, `C`, and `M` work at once while an answer is being written.
- A mistake in the config file no longer turns modules back on that you had turned off.

## [0.5.0] — V5 (2026-12-25) — Wake Word & Voice Activation

Tested mostly with synthetic voices and simulated devices. See the [V5 design](docs/V5_WAKE_WORD_DESIGN.md).

### Added
- **`sam voice standby`:** Waits for "Hey Samriddhi" or "SAM" offline, listens to one command, answers aloud, and waits again. `M` mutes by closing the microphone, `C` cancels, and `Q` quits.
- **Optional `hinglish` speech model:** Recognizes Hindi and Hinglish better and writes them in English letters. The default stays `small`.
- **One standby at a time:** A second `sam voice standby` in the same SAM folder is refused with an explanation.
- **`sam voice wake`:** Turns the wake word on or off (off by default) and lists, adds, removes, enables, and disables phrases. Phrases that cannot work are refused with a reason.
- **Built-in phrases that are off by default:** Samriddhi, Baby, Baccha, Sunna, and Sunooo. They wake up by mistake more often or are heard less reliably.
- **`voice.wake` config section:** Older config files work unchanged.
- **`wake-word` model** in `tools/get_voice_models.py`, and `sherpa-onnx` in the optional `voice` packages.
- **`tools/wake_testset.py` and `tools/wake_benchmark.py`:** Repeatable accuracy measurements without recording anyone.

### Fixed
- **A-15:** A module that failed to start is now reported as unhealthy.
- Recognized text made only of spaces now counts as "nothing heard".
- Wake phrases are heard better with a quiet microphone.
- A command with short pauses is recognized as one sentence instead of separate pieces.
- A late cancel no longer drops the next command, and a short word right after "SAM" is no longer lost.
- A speaker fault is no longer treated as a microphone fault, and muting works at once even while the wake model is busy.
- Loud calls are no longer distorted by the amplification for quiet microphones.

## [0.4.0] — V4 (2026-12-25) — Voice Foundation

### Added
- **`sam voice listen`:** Records only between two presses of Enter, recognizes Hindi or English offline, then lets you accept, edit, or discard the text. Audio is never saved.
- **`sam voice say`:** Speaks Hindi, English, or mixed text offline. Enter stops it at once.
- **`sam voice status` and `sam voice devices`:** Show readiness and audio devices without opening a microphone.
- **Voice module and `voice` config section:** Replaceable speech engines (faster-whisper, Kokoro, Piper), one model in memory at a time, and a free-memory check before loading.
- **Optional setup:** `pip install -e ".[voice]"` and `tools/get_voice_models.py`, which asks before downloading and verifies checksums.
- **`tools/voice_benchmark.py`:** Repeatable speed, memory, and accuracy measurements.

### Compatibility
- V1–V3 config files work unchanged. Without the optional packages, SAM behaves as before and voice reports that it is not ready.

## [0.3.2] — V3 (2026-12-24) — Expiry & Damage Tolerance

### Fixed
- **Expiry (A-10):** Short-term memories now expire after 24 hours unless an expiry or `retention_policy="keep"` is set. Expired memories are deleted before any read, search, update, or export. `session` memories are deleted when the SAM process that wrote them closes memory.
- **Search index (A-11):** A damaged index, a missing index, or a changed `memory.vector_dim` no longer blocks memory. The index is rebuilt from the primary database, and is left alone if another SAM process is using it.
- **Damaged records (A-12):** One unreadable record no longer breaks list, search, export, or backup. Healthy memories are returned and the damaged IDs are reported. SAM never deletes a damaged record on its own.

### Changed
- Key rotation refuses to start while a record is unreadable, because it would delete the old key.
- A backup that had to leave out a damaged record does not prune older backups, which may still hold it.
- `sam memory reconcile` exits with code `1` while damaged records remain.
- `sam memory create`, `get`, and `list` show `expires_at`.

### Compatibility
- Database, envelope, and backup formats are unchanged.
- Short-term memories saved by v0.3.1 or earlier without an expiry are kept, not expired retroactively.
- A backup can only be restored with the `memory.vector_dim` it was made with.

## [0.3.1] — V3 (2026-12-24) — Recovery, Privacy & Hindi Fixes

### Fixed
- **A-01:** Rotating keys while another SAM process was open could lock every process out. Each operation now checks that its keys still match the envelope, a failed rotation closes the store so the next operation recovers it, and stores with mixed key versions recover when both keys still exist.
- **A-02:** `sam memory restore` works when the live key, primary database, or vector index is corrupt or missing, and after a wipe.
- **A-03:** A restore that fails (for example on a file lock) no longer blocks the next open. Rows still in the SQLite WAL survive a rollback.
- **A-04:** A crash during the final cleanup of a restore no longer puts the old key over the restored data. A restore journal records whether to finish or roll back.
- **A-05:** Config recovery keeps `memory.incognito`, and turns incognito on if the setting cannot be read. Files with a UTF-8 BOM now load.
- **A-06:** Piped CLI input and output are UTF-8. Text that is not valid UTF-8, or that arrives as only `?` characters, is refused instead of saved.
- **A-07:** `config/local_config*` and `export*.json` are git-ignored, and the README export example writes to the ignored `data` folder.
- **A-08:** Backup verification works on a temporary copy, so it never changes a published backup.
- **A-09:** A missing or empty `memory.sqlite` is reported by `status` and `health` and refused on open. It was silently replaced with an empty store.
- **A-13:** Log redaction covers quoted JSON and dict keys, prefixed keys such as `db_password`, whole `Authorization` headers, multi-word passphrases, and multi-line private text.
- **A-17:** New backups need a passphrase of at least 12 characters, 5 of them different, and interactive entry asks twice. The scrypt cost is now `N=2**17` (was `2**15`).
- **A-18:** Backups keep the original dates of memories and their relations.
- **A-19:** UTF-16 and other non-UTF-8 config files no longer crash startup.

### Added
- `sam memory restore-rollback --confirm "ROLLBACK SAM RESTORE"` to undo an interrupted restore.
- `sam memory` commands print configuration warnings to stderr.

### Changed
- Corrected documents that still described the published `v0.3.0` release as pending.
- [docs/releases/V003_1_RELEASE_REPORT.md](docs/releases/V003_1_RELEASE_REPORT.md) — verification results, known open issues, upgrade and rollback steps.

### Compatibility
- Database, envelope, and backup formats are unchanged. Existing backups still open, including those with a short passphrase, but backups made by v0.3.0 already hold the backup date instead of the original dates.
- Creating or opening a new backup briefly needs about 128 MiB of RAM.
- A backup made with a **piped, non-ASCII** passphrase on v0.3.0 used the Windows codepage and may not unlock with the same piped passphrase now. ASCII and interactively typed passphrases are unaffected.

---

## [0.3.0] — V3 (2026-12-24) — Encrypted Memory Foundation

### Added
- [docs/V3_MEMORY_DESIGN.md](docs/V3_MEMORY_DESIGN.md) — Canonical approved design covering SQLite primary store, encrypted rebuildable vector index, `HKDF-SHA256` subkeys (`CEK`, `VEK`, `IK`, `BIK`), DPAPI envelope, crash-safe key rotation, generation-locked authenticated backups, consent/incognito rules, and honest deletion guarantees.
- Runtime dependency `cryptography>=51.0,<52.0` (`51.0.1` installed in `.venv` for Python 3.12).
- `src/sam/memory/` — `errors.py`, `crypto.py` (DPAPI multi-version DEK envelope, AES-256-GCM, HKDF, validated `scrypt` backup wrap/unwrap, directory ACL helper), `models.py`, `database.py` (encrypted SQLite WAL store + `reencrypt_all`), `embeddings.py` (`hashed_ngram_v1` lexical/subword provider), `vector_index.py` (encrypted vector DB + `reencrypt_all` + `is_open`), `manager.py` (`MemoryManager`, `AdvisoryFileLock`, consent/incognito, hybrid search, two-phase delete, `reconcile`, `inspect_status`, `export_memories`), `rotation.py` (6-stage crash-safe coordinated DEK rotation + reality-first recovery), `backup.py` (independent encrypted snapshots, authenticated `manifest.hmac`, staged Windows restore + rollback, cryptographically verified retention pruning), `fs_safety.py` (canonical path & Windows NTFS junction/reparse-point guard), and `wipe.py` (exact-phrase consent-gated wipe + durable `wipe_journal.json`).
- `src/sam/cli/memory_cli.py` — 15 `sam memory` subcommands (`status`, `init`, `create`, `get`, `list`, `search`, `update`, `delete`, `reconcile`, `rotate`, `export`, `backup`, `verify`, `restore`, `wipe`) using stdin/TTY input only (no plaintext text or passphrases via CLI argv).
- Optional validated `memory` section in `config/default_config.json` and `src/sam/core/config.py` (full V1/V2 config backward compatibility).
- Lazy built-in `memory` module in `src/sam/core/app.py` (zero disk IO, zero DPAPI calls, zero background threads at startup).
- Comprehensive test suites: `test_memory_crypto.py`, `test_memory_database.py`, `test_memory_vector.py`, `test_memory_manager.py`, `test_memory_rotation.py`, `test_memory_backup.py`, `test_memory_wipe.py`, `test_memory_integration.py`, `test_memory_cli.py`.

### Changed
- Reordered **Encrypted Memory Foundation** into **`V3 (v0.3.0)`** across [docs/VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md) (shifted Resource/network policy engine to `V4` and config backup manager to `V5`).
- Resolved `OQ-09` and `OQ-12` in [docs/SAM_MASTER_BLUEPRINT.md](docs/SAM_MASTER_BLUEPRINT.md), [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md), and [docs/SECURITY_POLICY.md](docs/SECURITY_POLICY.md).
- Hardened `.gitignore` with `*.sqlite-wal`, `*.sqlite-shm`, `*.sqlite3-wal`, `*.sqlite3-shm`, `*.envelope`, `rotation_journal.json`, `wipe_journal.json`, `.write.lock`, `manifest.hmac`, `*.rotating.*`, `*.prev.*`, `.staging-*/`, `restore_staging/`, and `memory_export*`.

---

## [0.2.0] — V2 (2026-12-22) — Module Intelligence & Reliability

### Added
- `DependencySpec` & `parse_semver()` in `src/sam/core/modules.py` — strict validated dependency IDs (traversal-safe) and `MAJOR.MINOR.PATCH` version range checks.
- Dependency graph validation (`validate_dependencies()`), 3-color DFS circular dependency detection, deterministic topological startup order (Kahn's algorithm), and reverse dependency shutdown order.
- Fault-isolated `initialize_all()` and `shutdown_all()` lifecycle hooks with `blocked_dependency` propagation, `recovery_hint` diagnostics, and automatic health-check recovery.
- `get_dependents()` and dependency-aware `set_enabled(..., cascade=False)` protection (blocks disabling required deps unless `cascade=True`; blocks enabling when deps are missing/disabled/incompatible).
- Optional `module_path` safety validation via `resolve_safe_path()`.
- CLI `sam modules --graph` and `module_graph` section inside `sam diagnose`.
- `tests/test_modules_v2.py` — 14 new V2 tests covering chains, missing/circular/incompatible deps, fault isolation, health recovery, cascade toggles, Windows path safety, untrusted rejection, and V1 compatibility.
- [docs/releases/V002_RELEASE_REPORT.md](docs/releases/V002_RELEASE_REPORT.md).

### Changed
- Bumped version to `0.2.0` (`V2`) in `src/sam/__init__.py`, `pyproject.toml`, `config/default_config.json`, and `DEFAULT_CONFIG` (full backward compatibility with V1 `0.1.0` configs and modules).
- Updated [README.md](README.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md), and [docs/VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md).

---

## [0.1.0] — V1 (2026-12-22) — First Working Foundation

### Added
- Clean GitHub repository layout: moved detailed planning/policy docs into `docs/` (keeping `README.md`, `CHANGELOG.md`, `pyproject.toml` at root) and polished `README.md` with badges, quick start, and clear tables.
- `pyproject.toml` — Python 3.12 packaging metadata, minimal runtime dep (`psutil`), dev/security tooling config (`pytest`, `ruff`, `bandit`).
- `config/default_config.json` & `plugins/README.md` — Safe non-secret default configuration and plugin placeholder (third-party execution disabled in V1).
- `src/sam/core/` — `app.py` (`SamApp` lifecycle, health, diagnostics, safe mode), `config.py` (schema validation, secret-key rejection, Windows atomic writes, backup-before-write, recovery), `modules.py` (`ModuleRegistry`, `SamModule` protocol, API-version checks, untrusted-module denial), `logging_setup.py` (rotating privacy-redacted logger), `paths.py` (safe traversal-proof paths), `errors.py`.
- `src/sam/personality/` — `constitution.json` (Rev `2.0` immutable core manifest) and `loader.py` (read-only loader with fail-closed SHA-256 verification).
- `src/sam/monitoring/resources.py` — Lazy, zero-background-thread CPU, RAM, disk, battery (`psutil`) and optional on-demand NVIDIA GPU reader.
- `src/sam/cli/main.py` & `__main__.py` — Beginner-friendly CLI (`version`, `--version`, `start`, `health`, `config`, `modules`, `resources`, `personality`, `diagnose`, `shutdown`).
- `tests/` — 51 automated unit, integration, concurrency, fuzz (`hypothesis`), security, and CLI tests (`89%` coverage).
- `docs/releases/V001_RELEASE_REPORT.md` — Real V1 test, security (`ruff`, `bandit`, `pip-audit`, `detect-secrets`), and ROG Strix G16 performance report (`diagnose_ms = 15.0 ms` no-GPU vs `2438.42 ms` lazy `--gpu`).

### Changed
- Added `discover_builtin_modules()` helper, `diagnose_ms` timing, `get_mode_description()` invalid-mode check, and `version` / `--version` CLI support.
- Updated [README.md](README.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md), and [docs/VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md) to reflect released V1 (`v0.1.0`).

---

## Pre-V1 — Workspace Migration & Public Repo Separation

### Completed
- Created & verified empty **PUBLIC** GitHub repository `https://github.com/vedanshsinghyadav/sam-companion.git` (no README, no `.gitignore`, no license).
- Copied fresh project (including `.git/` checkpoint `b25fec8`) from `<USER_HOME>\Downloads\SAM` to `<USER_HOME>\Projects\SAM` (`51/51` files, `0` SHA-256 mismatches; Downloads copy kept intact as backup).
- Replaced personal local Windows paths (`<USER_HOME>` placeholder) across all working-tree documentation files for public-repository privacy hygiene.
- Separated `origin` inside `<USER_HOME>\Projects\SAM` from `SAM.git` to `https://github.com/vedanshsinghyadav/sam-companion.git`.

---

## Pre-V1 — Documentation Finalization & Public Repo Prep

### Added
- `.gitattributes` — Consistent LF line endings for docs/code/configs, CRLF for Windows scripts (`.ps1`, `.bat`, `.cmd`), binary markers for media.

### Changed
- Reconciled all stale Git status contradictions across [README.md](README.md), [SAM_MASTER_BLUEPRINT.md](docs/SAM_MASTER_BLUEPRINT.md), [ARCHITECTURE.md](docs/ARCHITECTURE.md), [TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md), and [CHANGELOG.md](CHANGELOG.md).
- Locked official `V1`–`V100` ↔ SemVer mapping (`V{N} = v{N // 10}.{N % 10}.0`) and synced all `OQ-01`–`OQ-16` milestones with [VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md).
- Added missing `support` personality mode to V1 blueprint scope and separated `personality_mode`, `resource_mode`, and `network_mode`.
- Narrowed `.gitignore` patterns (removed overly broad `*secret*` / `*credential*` wildcards; added `*.log`, `.envrc`, SSH keys, `.secrets.baseline`).
- Strengthened [PERSONALITY_CONSTITUTION.md](docs/PERSONALITY_CONSTITUTION.md) with manifest path, SHA-256 integrity check + fail-closed behavior, schema separation, and prompt-injection resistance.
- Strengthened [SECURITY_POLICY.md](docs/SECURITY_POLICY.md) with TOCTOU/hash-bound single-use approval tokens, `127.0.0.1` loopback binding, "no secrets in `config/`", and public-repo secret-exposure incident response.
- Updated [PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md) with Memory timeline sync (`V11–V15`) and SSD wear-leveling / crypto-shredding limitation.
- Updated [ARCHITECTURE.md](docs/ARCHITECTURE.md) with `ResearchProvider` / `BrowserProvider` interfaces, Windows atomic config writes, and lazy GPU polling.
- Updated [TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md) to clarify `detect-secrets` (pip) vs. `gitleaks` (external Go binary) and require tested rollback drills.
- Updated [GITHUB_WORKFLOW.md](docs/GITHUB_WORKFLOW.md) for the new **PUBLIC** `sam-companion` repository (no license initially), separate from `<USER_HOME>\SAM` / `sam.git`.
- Added beginner-friendly Python 3.12 `venv` + `pip` setup instructions to [README.md](README.md) and marked early foundation milestones complete in [VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md).

### Changed (Master Identity & Personality Rev `2.0`)
- Upgraded [PERSONALITY_CONSTITUTION.md](docs/PERSONALITY_CONSTITUTION.md) to Revision `2.0`: added 8 roles, 10 permanent personality pillars, independent-thinking contract, 7 configurable presentation modes (`companion`, `best_friend`, `assistant`, `teacher`, `researcher`, `agent`, `support`), 11 emotional expressions, natural Indian feminine voice direction + informed-permission voice-cloning rule, memory context requirements, boundaries, voice/avatar independence, and exact Final Identity Rule.
- Synced all 7 `personality_mode` values across [ARCHITECTURE.md](docs/ARCHITECTURE.md), [SAM_MASTER_BLUEPRINT.md](docs/SAM_MASTER_BLUEPRINT.md), [README.md](README.md), and [VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md), and noted voice-cloning consent in [PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md).

### Security Note
- `gitleaks`, `detect-secrets`, `trufflehog`, and `gh` CLI are not installed yet. Target public repo `https://github.com/vedanshsinghyadav/sam-companion.git` does not exist yet on GitHub.

---

## Pre-V1 — Read-Only Audit
- Completed read-only audit of all 10 documents, `.gitignore`, workspace state, `<USER_HOME>\Projects\SAM` (does not exist), and Python 3.12 stdlib compatibility.

---

## Pre-V1 — Foundation Blueprint

### Inspected
- Verified active workspace path `<USER_HOME>\Downloads\SAM` (empty prior to documentation).
- Detected and avoided conflict at original intended location `<USER_HOME>\SAM` (contains 15 items linked to existing repo `https://github.com/vedanshsinghyadav/sam.git`; left completely untouched).
- Inspected hardware and toolchain: Windows 11 Home (`10.0.26300`), Intel Core Ultra 9 275HX, NVIDIA RTX 5060 Laptop GPU (`8151 MiB` VRAM, driver `591.91`), `15.38 GB` visible RAM (`2.62 GB` free at inspection), `367.33 GB` free on `C:`, Python `3.12.10` (approved baseline) and `3.14.8`, Git `2.56.1.windows.2`.

### Added
- `.gitignore` — Strict privacy-first rules blocking `data/`, `logs/`, `backups/`, `updates/`, `.venv/`, secrets, keys, databases, media, and model weights.
- [README.md](README.md) — Project overview, verified environment snapshot, and documentation map.
- [SAM_MASTER_BLUEPRINT.md](docs/SAM_MASTER_BLUEPRINT.md) — Vision, absolute rules, customization goals, hardware reality, V1 proposal, and 16 open questions (`OQ-01`–`OQ-16`).
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — Modular architecture for all 17 required areas, extension interfaces, resource modes, and planned directory structure.
- [PERSONALITY_CONSTITUTION.md](docs/PERSONALITY_CONSTITUTION.md) — Non-negotiable core identity, traits, situational modes, boundaries, AI honesty disclosure, and version anti-regression rules.
- [SECURITY_POLICY.md](docs/SECURITY_POLICY.md) — Least-privilege policy, mandatory `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` PC Control pipeline, encryption, plugin safety, and release-blocking severities.
- [PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md) — Local-first data contract, memory user rights, camera/mic rules, cloud transparency, and log/GitHub hygiene.
- [TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md) — All 15 mandatory testing & security gates, fuzzing/risk-based policy, failure handling, and per-version evidence template.
- [GITHUB_WORKFLOW.md](docs/GITHUB_WORKFLOW.md) — GitHub workflow, 11 required release artifacts per version, branching/commit rules, and rollback guide (updated for public `sam-companion`).
- [VERSION_ROADMAP.md](docs/VERSION_ROADMAP.md) — Living `V1`–`V100` roadmap across 11 eras plus Era 1 breakdown.
- [CHANGELOG.md](CHANGELOG.md) — Initial release history file.

### Changed
- Connected local fresh workspace (`<USER_HOME>\Downloads\SAM`) to user-specified empty GitHub remote `https://github.com/vedanshsinghyadav/SAM.git` (`main` branch). Older local folder `<USER_HOME>\SAM` remains untouched.

### Not Yet Started (By Design)
- Application source code (`V1`).
- Virtual environment (`.venv`) and dependency installation.
- Automated test runs and dedicated security-scanner runs (e.g., `gitleaks`, `pip-audit`, `ruff`, `bandit`).
