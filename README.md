<div align="center">

# SAM — Personal AI Companion

**Local-first, modular, privacy-first Windows desktop AI companion**

*Warm, expressive, independent-minded, and trustworthy — built cleanly one tested version at a time.*

![Version](https://img.shields.io/badge/version-v0.3.2%20(V3)-blue)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6?logo=windows11&logoColor=white)
![Network](https://img.shields.io/badge/default%20mode-offline--first-success)
![Status](https://img.shields.io/badge/status-active%20development-informational)

</div>

---

## What Is SAM?

**SAM** is a ground-up Windows 11 desktop AI companion designed around three non-negotiable promises:

- **Consistent Identity:** A permanent, protected [Personality Constitution](docs/PERSONALITY_CONSTITUTION.md) (Rev `2.0`) — warm, affectionate, playful, mature, independent-minded, and fluent across **English, Hindi, and Hinglish**, while always honest that she is an AI, not a human.
- **Privacy & Control:** Local-first, offline by default, free by default (no mandatory paid APIs), no covert mic/camera access, and strict user approval (`SCAN → REPORT → APPROVE → EXECUTE → VERIFY`) for future PC control.
- **Modular & Lightweight:** Cleanly separated modules built to respect shared laptop RAM/VRAM (never assuming full 16 GB RAM or 8 GB VRAM is free).

---

## V3 (`v0.3.2`) — What Works Today

Extends the released **V2 (`v0.2.0`)** module reliability foundation with the encrypted local **Memory Foundation**:

| Component | Module | Status |
|---|---|---|
| **Application Core & Lifecycle** | `sam.core.app` | Dependency-aware startup & reverse shutdown, health, diagnostics, safe-mode fallback |
| **Configuration Manager** | `sam.core.config` | Schema validation, secret-key rejection, Windows atomic writes, backup-before-write, V1 config compatible |
| **Module Registry (V2)** | `sam.core.modules` | Dependency graph (`DependencySpec`), SemVer range checks, cycle/missing detection, fault isolation, recovery hints |
| **Personality Foundation** | `sam.personality.loader` | Read-only Rev `2.0` manifest, 7 modes, fail-closed SHA-256 integrity check |
| **Resource Monitor** | `sam.monitoring.resources` | On-demand CPU, RAM, disk, battery (`psutil`) + optional lazy GPU check (zero background polling) |
| **Privacy-Safe Logging** | `sam.core.logging_setup` | Rotating local logs with automatic secret, token, password & private-field redaction |
| **Diagnostic CLI** | `sam.cli.main` | `version`, `start`, `health`, `config`, `modules` (`--graph`), `resources`, `personality`, `diagnose`, `shutdown` |

> **Out of Scope in V2/V3 (by design):** No AI/LLM model downloads, voice cloning, avatar, automatic conversation capture, cloud APIs, browser automation, PC control execution, or arbitrary third-party plugin execution.

### V3 — Encrypted Memory Highlights (`src/sam/memory/` + `sam memory` CLI)

Adds an optional, lazy, local-first **Encrypted Memory Foundation** (`src/sam/memory/` + `sam memory` CLI):

- **Encrypted storage:** SQLite primary store + separate rebuildable encrypted vector index (`AES-256-GCM`, HKDF subkeys `CEK`/`VEK`/`IK`/`BIK`, Windows DPAPI key envelope).
- **Crash-safe lifecycle:** Coordinated 6-stage DEK rotation, `scrypt`-wrapped independent backups with authenticated manifests, staged Windows restore with rollback, and consent-gated `wipe`.
- **Honest limitations:**
  - Default `hashed_ngram_v1` embedder provides deterministic offline **lexical/subword** similarity — **not** deep neural semantic understanding.
  - Zero automatic conversation capture (`allow_short_term_persistence` defaults to `false`, and capability flags are **not** user consent).
  - Live-only wipe (`WIPE SAM MEMORY`) does **not** invalidate independently passphrase-wrapped backups.
  - Normal file deletion does **not** guarantee physical SSD/NVMe erasure or remove externally copied backups.

---

## Quick Start (Windows 11 + Python 3.12)

Always use **`py -3.12`** explicitly (avoid bare `py` if Python 3.14 is installed, and avoid the Windows Store `python3` alias).

```powershell
# 1. Create an isolated Python 3.12 virtual environment
py -3.12 -m venv .venv

# 2. Install minimal runtime dependencies (psutil, cryptography) and dev/security tools
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install psutil "cryptography>=51.0,<52.0" pytest pytest-cov hypothesis ruff bandit pip-audit detect-secrets

# 3. Run SAM from the project root (using PYTHONPATH=src)
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m sam diagnose
```

### V4 — Push-to-Talk Voice (in development, not released)

Speak and listen offline with `sam voice`. The microphone opens only after you press Enter, audio is never saved, and SAM cannot reply yet because her AI brain comes later. Engines and models are optional; see the [V4 Voice Design](docs/V4_VOICE_DESIGN.md) for setup, measured results, and limits.

### V5 — Wake Word (in development, not released)

After `sam voice wake on`, `sam voice standby` waits for "Hey Samriddhi" or "SAM", listens to one command, and answers aloud. It is off by default, runs only while you keep it open, and works offline. `M` closes the microphone. Accuracy was measured with synthetic voices, and one person checked it with a real microphone; see the [V5 Wake Word Design](docs/V5_WAKE_WORD_DESIGN.md) for setup, measured results, and limits.

### Everyday CLI Commands

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m sam version        # Display SAM version (also --version)
.\.venv\Scripts\python.exe -m sam start          # Start SAM and report health
.\.venv\Scripts\python.exe -m sam health         # Check app health & active modes
.\.venv\Scripts\python.exe -m sam personality    # Verify read-only Constitution Rev 2.0
.\.venv\Scripts\python.exe -m sam modules        # List registered local modules
.\.venv\Scripts\python.exe -m sam modules --graph # Inspect dependency graph & start/shutdown order
.\.venv\Scripts\python.exe -m sam resources      # Read-only CPU/RAM/disk/battery check
.\.venv\Scripts\python.exe -m sam resources --gpu  # Single lazy NVIDIA VRAM check
.\.venv\Scripts\python.exe -m sam config --check # Validate local config strictly
.\.venv\Scripts\python.exe -m sam diagnose --json  # Full machine-readable diagnostics
.\.venv\Scripts\python.exe -m sam shutdown       # Clean shutdown marker

# V3 Encrypted Memory CLI (text/passphrases accepted via stdin or interactive TTY only)
.\.venv\Scripts\python.exe -m sam memory status            # Read-only FS inspection (unverified)
.\.venv\Scripts\python.exe -m sam memory status --verify   # Read-only crypto & integrity check
.\.venv\Scripts\python.exe -m sam memory init              # Initialize DPAPI envelope + empty DBs
.\.venv\Scripts\python.exe -m sam memory create --tier long_term --approve --text-stdin
.\.venv\Scripts\python.exe -m sam memory list              # Metadata-only by default
.\.venv\Scripts\python.exe -m sam memory search "query"    # Lexical/subword + vector search
.\.venv\Scripts\python.exe -m sam memory export --out data\memory_export.json --confirm-plaintext  # Unencrypted: never commit or share
.\.venv\Scripts\python.exe -m sam memory backup --passphrase-stdin
.\.venv\Scripts\python.exe -m sam memory verify <BACKUP_DIR> --passphrase-stdin
.\.venv\Scripts\python.exe -m sam memory restore <BACKUP_DIR> --confirm "RESTORE SAM MEMORY" --passphrase-stdin
.\.venv\Scripts\python.exe -m sam memory restore-rollback --confirm "ROLLBACK SAM RESTORE"  # Undo an interrupted restore
.\.venv\Scripts\python.exe -m sam memory wipe --confirm "WIPE SAM MEMORY"

# V4 voice (optional setup needed)
.\.venv\Scripts\python.exe -m sam voice status   # Are voice packages and models ready?
.\.venv\Scripts\python.exe -m sam voice listen   # Enter to start and stop, then review the text
.\.venv\Scripts\python.exe -m sam voice say      # Speak typed text; Enter stops

# V5 wake word (optional setup needed)
.\.venv\Scripts\python.exe -m sam voice wake on    # Allow standby (off by default)
.\.venv\Scripts\python.exe -m sam voice wake list  # Show wake phrases
.\.venv\Scripts\python.exe -m sam voice standby    # Wait for a wake phrase; M mutes, Q quits
```

Piped text must be UTF-8. Windows PowerShell 5.1 replaces Hindi with `?` before SAM receives it, so set this once per session before piping:

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
```

---

## Project Layout

```text
sam-companion/
├── README.md                  # You are here
├── CHANGELOG.md               # Release & foundation history
├── pyproject.toml             # Metadata, deps, pytest/ruff/bandit config
├── config/
│   └── default_config.json    # Safe non-secret defaults template
├── plugins/
│   └── README.md              # Placeholder (third-party execution disabled in V1)
├── src/sam/
│   ├── core/                  # app, config, errors, logging_setup, modules, paths
│   ├── personality/           # constitution.json (Rev 2.0) + SHA-256 loader
│   ├── monitoring/            # Lazy CPU/RAM/disk/battery/GPU monitor
│   ├── memory/                # V3 encrypted SQLite + vector store, rotation, backup, wipe, fs_safety
│   ├── voice/                 # V4 microphone, speaker, speech engines; V5 wake word and standby
│   └── cli/                   # main.py, memory_cli.py, voice_cli.py
├── tools/                     # Opt-in voice model setup + voice and wake-word benchmarks
├── tests/                     # Unit, integration, fuzz & CLI tests
└── docs/                      # Architecture, Constitution, policies, roadmap & release reports
```

Runtime folders (`data/`, `logs/`, `backups/`, `updates/`, `.venv/`) are strictly ignored by `.gitignore` and never committed to GitHub.

---

## Running Tests & Security Checks

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest --cov=sam --cov-report=term-missing
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\bandit.exe -r src -q
.\.venv\Scripts\detect-secrets.exe scan --exclude-files '\.venv/|\.git/|logs/|data/|backups/|__pycache__/'
.\.venv\Scripts\pip-audit.exe --progress-spinner off
```

See release reports in [docs/releases/V003_2_RELEASE_REPORT.md](docs/releases/V003_2_RELEASE_REPORT.md), [docs/releases/V003_1_RELEASE_REPORT.md](docs/releases/V003_1_RELEASE_REPORT.md), [docs/releases/V003_RELEASE_REPORT.md](docs/releases/V003_RELEASE_REPORT.md), [docs/releases/V002_RELEASE_REPORT.md](docs/releases/V002_RELEASE_REPORT.md), and [docs/releases/V001_RELEASE_REPORT.md](docs/releases/V001_RELEASE_REPORT.md).

---

## Documentation

| Document | Purpose |
|---|---|
| [Master Blueprint](docs/SAM_MASTER_BLUEPRINT.md) | Vision, rules, hardware reality, open questions (`OQ-01`–`OQ-16`) |
| [Architecture](docs/ARCHITECTURE.md) | 17 modular areas, extension interfaces, 3 mode axes, atomic writes |
| [Personality Constitution](docs/PERSONALITY_CONSTITUTION.md) | Rev `2.0` core identity, 10 pillars, 7 modes, boundaries, integrity lock |
| [Security Policy](docs/SECURITY_POLICY.md) | `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`, TOCTOU, incident response |
| [Privacy Policy](docs/PRIVACY_POLICY.md) | Local-first contract, memory rights, voice-cloning consent, SSD note |
| [Testing Strategy](docs/TESTING_STRATEGY.md) | 15 mandatory release gates & rollback drill rules |
| [GitHub Workflow](docs/GITHUB_WORKFLOW.md) | `V1`–`V100` ↔ SemVer mapping, branching, release artifacts & rollback |
| [Version Roadmap](docs/VERSION_ROADMAP.md) | 11-era roadmap (`V1` / `v0.1.0` through `V100` / `v10.0.0`) |
| [V4 Voice Design](docs/V4_VOICE_DESIGN.md) | Voice setup, commands, config, benchmarks, limits, troubleshooting |
| [V5 Wake Word Design](docs/V5_WAKE_WORD_DESIGN.md) | Wake phrases, standby, privacy, measured accuracy, limits, troubleshooting |
| [Changelog](CHANGELOG.md) | Full chronological history |

---

## Troubleshooting & Restore

- **Corrupt `config/local_config.json`:** SAM recovers automatically to safe defaults on `start`. If your incognito choice cannot be read, incognito stays on until the file is fixed. To reset cleanly with a timestamped backup in `backups/config/`, run: `.\.venv\Scripts\python.exe -m sam config --reset`.
- **"Interrupted restore" error:** Run `sam memory restore-rollback --confirm "ROLLBACK SAM RESTORE"`.
- **"Memory database file is missing or empty":** Restore a backup, or put the original `data/memory/memory.sqlite` back. SAM never replaces it with an empty store.
- **"Damaged memory record(s) were left out":** The other memories are fine. An older backup may still hold the damaged one; `sam memory delete <ID>` removes it.
- **Personality integrity error (`safe_mode`):** Do not edit `src/sam/personality/constitution.json`. Restore the verified file via `git checkout -- src/sam/personality/constitution.json` or roll back to the previous tag.
- **Rolling back a version:** Back up `config/` and `data/` first, list tags with `git tag --sort=-v:refname`, then inspect/branch from a prior tag (see [docs/GITHUB_WORKFLOW.md](docs/GITHUB_WORKFLOW.md)).
