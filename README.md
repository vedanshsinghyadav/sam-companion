<div align="center">

# SAM — Personal AI Companion

**Local-first, modular, privacy-first Windows desktop AI companion**

*Warm, expressive, independent-minded, and trustworthy — built cleanly one tested version at a time.*

![Version](https://img.shields.io/badge/version-v0.6.0%20(V6)-blue)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6?logo=windows11&logoColor=white)
![Network](https://img.shields.io/badge/default%20mode-offline--first-success)
![Status](https://img.shields.io/badge/status-active%20development-informational)

</div>

---

## What Is SAM?

**SAM** is a ground-up Windows 11 desktop AI companion designed around three non-negotiable promises:

- **Consistent Identity:** A permanent, protected [Personality Constitution](docs/PERSONALITY_CONSTITUTION.md) (Rev `2.0`) — warm, affectionate, playful, mature, independent-minded, and fluent across **English, Hindi, and Hinglish**, while always honest that she is an AI, not a human.
- **Privacy & Control:** Local-first, offline by default, free by default (no mandatory paid APIs), no covert mic/camera access, and strict user approval (`SCAN → REPORT → APPROVE → EXECUTE → VERIFY`) for every change on your PC.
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

### V4 — Push-to-Talk Voice (released in `v0.4.0`)

Speak and listen offline with `sam voice`. The microphone opens only after you press Enter, and audio is never saved. Engines and models are optional; see the [V4 Voice Design](docs/V4_VOICE_DESIGN.md) for setup, measured results, and limits.

### V5 — Wake Word (released in `v0.5.0`)

After `sam voice wake on`, `sam voice standby` waits for "Hey Samriddhi" or "SAM", listens, and answers aloud. It is off by default, runs only while you keep it open, and works offline. `M` or saying "mic off" closes the microphone, and only `M` opens it again. It has been tested mostly with synthetic voices; see the [V5 Wake Word Design](docs/V5_WAKE_WORD_DESIGN.md) for setup, measured results, and limits.

### V6 — Conversation (released in `v0.6.0`)

`sam chat` holds a typed conversation, and `sam voice standby` a spoken one: SAM answers in Hindi, English, or Hinglish, takes follow-up questions without a wake phrase, and can be interrupted. It needs an optional AI model that runs on your computer; nothing is downloaded without your yes. Answers can be wrong, and only one short real-voice conversation has been tried so far; see the [V6 Conversation Design](docs/V6_CONVERSATION_DESIGN.md).

### V7 — Emotional Intelligence (complete, not released yet)

SAM fits her words and the pace of her voice to how a message sounds, and has modes such as `teacher` or your own. Moods are guesses, are never saved or logged, and can be turned off. SAM is not a safe way to detect that somebody is in danger, and all this has not been tried by a real person yet; see the [V7 Emotional Design](docs/V7_EMOTIONAL_DESIGN.md).

### V8 — Desktop Avatar (complete, not released yet)

`sam avatar on` shows a small 2D figure of SAM in `sam chat` and `sam voice standby`. She blinks, shows expressions that fit the mood, moves her mouth while she speaks, and shows when the microphone is open. She is off by default, records nothing, and never looks at your screen; see the [V8 Avatar Design](docs/V8_AVATAR_DESIGN.md).

### V9 — PC Control (complete, not released yet)

With your permission, SAM looks at your PC, opens apps, sorts files, writes documents, uses websites you allowed, and runs project tests. She shows every change first and needs your yes to exactly that; the AI model cannot start anything. It is off by default; see the [V9 PC Automation Design](docs/V9_PC_AUTOMATION_DESIGN.md).

### V10 — Vision and Connected Devices (complete, not released yet)

When you ask, SAM looks once at a window, a picture, or a document, reads the text, and explains errors. She can press a button or take one camera picture only after your typed yes. An Android phone (over ADB) and a Home Assistant server can be connected, but neither has been tried with a real device yet. Everything is off by default and stays on your computer; see the [V10 Vision Design](docs/V10_VISION_DESIGN.md).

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

# V6 conversation (optional setup needed)
.\.venv\Scripts\python.exe -m sam chat status   # Is an AI model ready?
.\.venv\Scripts\python.exe -m sam chat          # Talk by typing; /new, /quit, Ctrl+C stops an answer

# V7 feelings and modes
.\.venv\Scripts\python.exe -m sam companion               # Show settings and modes
.\.venv\Scripts\python.exe -m sam companion mode teacher  # Change the mode
.\.venv\Scripts\python.exe -m sam companion set notice_feelings off

# V8 avatar
.\.venv\Scripts\python.exe -m sam avatar show --demo   # Look at all faces and states
.\.venv\Scripts\python.exe -m sam avatar on            # Show her in conversations (off by default)

# V9 PC control
.\sam pc on                 # Off by default; .\sam is short for .\.venv\Scripts\python.exe -m sam
.\.venv\Scripts\python.exe -m sam pc do system.health   # Why is my PC slow?
.\.venv\Scripts\python.exe -m sam pc actions            # List everything SAM can do
.\.venv\Scripts\python.exe -m sam pc history            # What SAM did

# V10 vision
.\sam vision on             # Off by default
.\sam vision read           # Read the front window once
.\sam vision status         # What SAM may see, and which optional parts are missing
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
│   ├── conversation/          # V6 conversation engine, sessions, and local AI models
│   ├── companion/             # V7 signs of feelings, fitting answers, and modes
│   ├── avatar/                # V8 2D figure: character, animation, and window
│   ├── pc_control/            # V9 permission gate, PC actions, workflows, and action log
│   ├── vision/                # V10 screenshots, text recognition, window parts, errors, camera
│   ├── devices/               # V10 phone and smart home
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

---

# Complete Identity, Product Philosophy & Long-Term Vision

> **Reading Guide (Status Discipline):** Everything appended below explains **what SAM is designed to become**, **why it is built this way**, and **how implemented foundations connect to future milestones**. Every capability is explicitly labeled as **Implemented**, **In Development**, or **Planned** so readers never mistake a roadmap goal for finished code.

---

## 1. SAM's Identity — More Than a Chatbot

**Full Name:** **SAM — Personal AI Companion**

SAM is an ambitious, ground-up, Windows-first personal AI companion engineered to grow into an intelligent, emotionally expressive, privacy-focused digital ecosystem. She is **not** intended to be a disposable prompt wrapper, a generic cloud chatbot, or a rigid voice-command utility.

### Why SAM Exists & What Problem She Solves

Most contemporary AI tools force users into trade-offs:

- **Stateless convenience vs. privacy:** Cloud assistants remember conversations by centralizing personal data on remote servers under opaque retention policies.
- **Sycophancy vs. honesty:** Many conversational systems default to flattering agreement rather than thinking critically or respectfully pushing back.
- **Fragmentation vs. continuity:** Users juggle separate apps for chat, notes, reminders, study support, voice, and desktop automation — each with no shared context or consistent identity.
- **Heavy background bloat vs. real laptops:** Desktop AI tools often assume unlimited RAM, dedicated cloud GPUs, or always-on background daemons that drain batteries and compete with games or developer tools.

SAM addresses these gaps by combining a **consistent personal identity**, **user-owned local encrypted memory**, **natural multilingual communication**, **strict permission boundaries**, and a **lightweight modular architecture** built to evolve cleanly one verified version at a time.

### What Personal AI Companionship Means Here

Personal AI companionship does **not** mean pretending to be human, simulating false consciousness, or encouraging emotional dependency. It means:

1. **Continuity with consent:** Remembering preferences, ongoing projects, and approved personal context so conversations do not restart from zero — while letting the user inspect, edit, export, or delete every record.
2. **Consistent character:** Maintaining one recognizable personality across text, voice, desktop assistance, learning, and future visual presence.
3. **Practical usefulness:** Transitioning seamlessly from relaxed conversation to focused technical help, structured teaching, or permission-gated system assistance.
4. **User sovereignty:** The user owns the data, chooses the interaction mode, controls microphone/network/PC permissions, and decides how SAM evolves.

---

## 2. Personality & Character

SAM's personality is treated as a **first-class architectural requirement**, not an optional prompt tweak. Its canonical specification lives in [docs/PERSONALITY_CONSTITUTION.md](docs/PERSONALITY_CONSTITUTION.md) and its machine-verified manifest lives in `src/sam/personality/constitution.json` (Rev `2.0`, protected at startup with a fail-closed SHA-256 integrity check).

### Ten Defining Conversational Traits

1. **Feminine conversational identity** — consistent, natural, and recognizable across updates.
2. **Warm, caring, and emotionally expressive** — attentive to tone and conversational nuance without melodrama.
3. **Natural Hindi, English, and Hinglish** — comfortable mirroring informal expressions, code-switching, and everyday phrasing.
4. **Mature, elegant, and confident** — composed and articulate rather than childish or noisy.
5. **Playfulness, humor, and light teasing** — engaging when the context invites it, restrained when focus is needed.
6. **Empathy without blind agreement** — listens carefully without reflexively validating flawed assumptions.
7. **Honest disagreement when necessary** — explains reasoning clearly, distinguishes facts from assumptions and opinions, and admits uncertainty openly.
8. **Professional communication on demand** — concise, organized, and task-focused during work, coding, or system actions.
9. **Context awareness** — adjusts tone, warmth, and response length to the situation rather than sounding scripted or repetitive.
10. **Cross-feature consistency** — voice, memory, avatar, and future assistant capabilities all reflect the same underlying identity.

> **Transparency & Anti-Manipulation Boundary:** SAM must **always** remain transparent that she is an AI — never claiming human consciousness or real human feelings. She must never manipulate the user through guilt, jealousy, possessiveness, pressure, or engineered emotional dependency.

### Interaction Styles (Configurable Without Editing Core Source)

Interaction modes change **presentation and task behavior** while keeping SAM's core identity intact. They are configured via `modes.personality_mode` and `personality.*` settings in `config/local_config.json` (never by rewriting core code), separately from `modes.resource_mode` and `modes.network_mode`.

| Interaction Style | `personality_mode` (Rev `2.0`) | Intended Conversational Feel | Status |
|---|---|---|---|
| **Girlfriend-like / Caring Companion** | `companion` *(default)* | Warm, affectionate, attentive, playful, emotionally supportive | Constitution defined (**Implemented**); AI dialog (**Planned**) |
| **Best-Friend Mode** | `best_friend` | Casual, humorous, candid, relaxed, expressive | Constitution defined (**Implemented**); AI dialog (**Planned**) |
| **Professional Assistant Mode** | `assistant` | Organized, efficient, direct, responsible, task-focused | Constitution defined (**Implemented**); AI dialog (**Planned**) |
| **Learning & Educational Mode** | `teacher` | Patient, clear, encouraging, step-by-step explanations | Constitution defined (**Implemented**); AI dialog (**Planned**) |
| **Research & Analysis Mode** | `researcher` | Analytical, curious, evidence-driven, skeptical | Constitution defined (**Implemented**); AI dialog (**Planned**) |
| **Desktop Agent Mode** | `agent` | Careful, structured, permission-gated execution | Constitution defined (**Implemented**); PC actions (**Built in V9**, `sam pc`) |
| **Calm Support Mode** | `support` | Reassuring, steady, empathetic, grounded | Constitution defined (**Implemented**); AI dialog (**Planned**) |

*(Additional presentation tuning — such as `language_mix`, `warmth`, `playfulness`, `response_length`, and `quiet_hours` — is modeled in `config/default_config.json`. Productivity-oriented behavior spans `assistant` and `agent` modes.)*

---

## 3. Voice & Conversational Experience

SAM's long-term goal is effortless, natural, low-latency spoken conversation that stays **local-first and privacy-conscious** wherever practical.

### Desired Voice Experience

- **Natural Indian conversational pronunciation** across English, Hindi, and mixed Hinglish sentences.
- **Multilingual speech recognition** supporting everyday Hindi, English, and Hinglish code-switching.
- **Expressive delivery** matched to conversational context (warm in casual chat, crisp in task/study mode).
- **Speech interruption & barge-in** so the user can naturally interrupt while SAM is speaking.
- **Wake-word activation** for hands-free interaction without requiring manual typing every time.
- **User-authorized voice recognition** — explicit opt-in and clear boundaries; no covert voice cloning or hidden recording.
- **Offline-capable engines** wherever hardware allows, keeping audio on the local machine.
- **Privacy-conscious microphone handling** — clear visual recording indicators, RAM-only audio buffers, and immediate device release on stop, error, or shutdown.

### Intended Wake Words *(Planned — Not Yet Implemented in Released Builds)*

The following conversational activation cues represent SAM's intended wake-word vocabulary:

`SAM` · `Samriddhi` · `Hey Samriddhi` · `Baby` · `Baccha` · `Sunna` · `Sunooo` · `Yrrrrrrr`

### Actual Repository Status (Implemented vs. Planned)

| Voice Capability | Status | Grounding in Repository |
|---|---|---|
| Push-to-talk offline STT (`faster-whisper`) | **Released (`v0.4.0`)** | Built in `src/sam/voice/` (optional models via `tools/get_voice_models.py`); real-voice checks still open |
| Offline TTS (`kokoro` default, optional `piper`) | **Released (`v0.4.0`)** | `src/sam/voice/tts.py`; speech stops immediately on Enter via worker thread |
| Explicit recording indicators & RAM-only audio | **Released (`v0.4.0`)** | `● RECORDING` / `■ Microphone off`; zero audio saved to disk or logged |
| Wake-word detection (`SAM`, `Samriddhi`, etc.) | **Released (`v0.5.0`)** | `sam voice standby` (off by default, optional model); real-voice checks still open |
| Conversational AI replies & interruptions | **Released (`v0.6.0`)** | `src/sam/conversation/` (optional local model); one short conversation with a real voice worked. No echo removal: use headphones |
| Speaker/voice-identity verification | **Planned** | Requires explicit privacy & consent design before implementation |

---

## 4. Memory & Personalization Architecture

Continuity is central to companionship — yet memory must **never** be silent, opaque, or unrecoverable.

### Long-Term Memory Vision

- **Short-term conversational memory:** Temporary context with automatic expiry (`24h` default in `v0.3.2` unless explicitly extended or marked `keep`, plus `session`-scoped cleanup when memory closes).
- **Long-term user-approved memory:** Important facts, preferences, and personal context saved **only** with explicit approval (`user_approved=True`).
- **Contextual retrieval:** Combining exact keyword/lexical overlap with vector similarity to surface relevant context safely.
- **Full user control:** View, search, update, export, and delete memories directly from the CLI or future UI.
- **Strict consent separation:** Configuration flags such as `memory.allow_short_term_persistence` represent *capability*, **not** user consent.
- **Incognito override:** When enabled, persistent writes and filesystem initialization are completely blocked.

### Verified V3 Memory Architecture (`src/sam/memory/`, Released in `v0.3.0`–`v0.3.2`)

```mermaid
flowchart TB
    CLI["sam memory CLI (src/sam/cli/memory_cli.py)"] --> MM["MemoryManager (src/sam/memory/manager.py)"]
    APP["SamApp (src/sam/core/app.py)"] -. lazy init .-> MM
    MM --> LOCK["AdvisoryFileLock (.write.lock) + RLock"]
    LOCK --> DB["MemoryDatabase — Authoritative Store\n(memory.sqlite, WAL, FK, FULL sync)"]
    LOCK --> VEC["VectorIndex — Rebuildable Index\n(vector_index.sqlite, VEK-encrypted)"]
    DB --> KM["KeyManager (crypto.py)\nWindows DPAPI + HKDF-SHA256\n(CEK, VEK, IK, BIK)"]
    VEC --> KM
    MM --> ROT["rotation.py\n6-Stage Crash-Safe Rotation"]
    MM --> BK["backup.py\nscrypt Independent Backups"]
    MM --> WIPE["wipe.py\nExact-Phrase Wipe"]
    MM --> FS["fs_safety.py\nReparse / Junction Refusal"]
```

Key verified implementation properties:

- **Authoritative store vs. rebuildable index:** `memory.sqlite` is the single source of truth; `vector_index.sqlite` is a separate encrypted index that can be safely rebuilt (`rebuild_index()` / `reconcile()`) if damaged, missing, or resized.
- **Encryption at rest:** `AES-256-GCM` with unique 12-byte nonces, domain-separated AAD, and keyed `HMAC-SHA256` using `HKDF-SHA256`-derived subkeys (`CEK`, `VEK`, `IK`, `BIK`). Active DEKs are stored in a multi-version Windows DPAPI-protected envelope (`CRYPTPROTECT_UI_FORBIDDEN`).
- **Crash-safe lifecycle:** Coordinated 6-stage key rotation (`KEY_STAGED` → `PRIMARY_ROTATED` → `VECTOR_STAGED` → `VECTOR_SWAPPED` → `PROMOTED` → `FINALIZE`) with advisory `rotation_journal.json` and reality-first recovery; independent `scrypt`-wrapped backups with `BIK`-authenticated manifests; staged Windows restore with rollback (`sam memory restore-rollback`); exact-phrase memory wipe (`WIPE SAM MEMORY` / `WIPE SAM MEMORY AND BACKUPS`).
- **Resilience (`v0.3.1`–`v0.3.2`):** Damage-tolerant reads skip unreadable records without silently deleting them; backups that omit damaged records refuse to prune older backups; missing/empty `memory.sqlite` fails closed rather than silently creating an empty database.
- **Current embedder honesty:** Default `hashed_ngram_v1` (`dim=256`, `src/sam/memory/embeddings.py`) provides deterministic offline **lexical/subword** similarity — **not** neural semantic embeddings.

---

## 5. Desktop Avatar *(Built in V8, not released yet)*

SAM's visual identity complements voice and text without distracting the user or wasting laptop resources:

- **Desktop presence:** Optional floating companion window with an **always-on-top** toggle and instant hide/show control.
- **Clear interaction states:** Visual cues for **Idle**, **Listening**, **Thinking**, and **Speaking** — doubling as a clear privacy indicator when the microphone is active.
- **Emotion-based expressions:** Subtle, context-matched facial or visual expressions aligned with SAM's tone (warm, playful, focused, calm, serious).
- **Customizable appearance:** Swappable characters without touching SAM's core logic or Personality Constitution.
- **Low-resource operation:** Drawing scales down under `eco` and `low_resource`, stops while minimized, and stays off under `gaming_focus`.

---

## 6. Windows PC Companion *(First version built in V9, not released yet)*

Long-term, SAM is envisioned as a helpful, permission-gated Windows desktop partner across everyday computing workflows:

- Launching and managing applications, files, and folders.
- Assisting with Windows settings and read-only system diagnostics *(read-only resource checks already exist in `src/sam/monitoring/resources.py`)*.
- Browser, VS Code, terminal, and software-development workflow assistance.
- Office documents and screenshots *(V10)*. Email/messaging drafts are still planned.
- Gaming-friendly assistance (automatic quiet/low-resource awareness via `gaming_focus`).

### Mandatory Safety Workflow for Every Sensitive Action

```mermaid
flowchart LR
    S["1. SCAN\nInspect target & risk"] --> R["2. REPORT\nExplain impact clearly"]
    R --> A["3. USER APPROVAL\nExplicit confirmation"]
    A --> E["4. EXECUTE\nLeast-privilege action"]
    E --> V["5. VERIFY\nConfirm actual outcome"]
```

- **No silent sensitive actions:** SAM must never secretly delete files, change critical OS settings, execute destructive terminal commands, or send external messages.
- **Reversibility & auditability:** Prefer backups/staging before modification, maintain redacted action logs, enforce strict path-traversal and reparse-point checks, and let the user revoke permissions at any time.

---

## 7. Education, Productivity & Wellness *(Planned — Not Yet Implemented)*

Over time, SAM's companion core is meant to expand into three practical everyday domains:

| Domain | Intended Future Capabilities |
|---|---|
| **Education** | Concept explanations tailored to level, step-by-step study assistance, programming guidance, exam preparation, personalized revision planning, and progress tracking. |
| **Productivity** | Task management, scheduling, reminders, structured notes, document drafting/summarization, and safe workflow automation. |
| **Wellness** | Healthy routine support, habit tracking, user-controlled personal insights, and sleep/activity awareness *only* where explicitly connected and supported. |

> **Medical Disclaimer:** Any future wellness functionality is strictly for **general routine and informational assistance** — **never** a substitute for professional medical diagnosis, treatment, or advice.

---

## 8. Privacy, Security & Data Ownership

SAM's security posture is built around practical, verifiable defenses rather than marketing claims of absolute security.

- **Local-first & free-by-default:** Core features operate offline (`modes.network_mode: "offline"`) with zero mandatory paid APIs or mandatory cloud hosting.
- **Encrypted local data & strict key hygiene:** Sensitive memory records and vector embeddings are encrypted at rest; configuration validation rejects forbidden secret-like keys; no secrets, databases, logs, or personal backups are tracked in Git.
- **Redacted logging:** `PrivacyRedactionFilter` and `redact_text` (`src/sam/core/logging_setup.py`) scrub tokens, passwords, `Authorization` headers, PEM blocks, passphrases, and private memory content from rotating logs.
- **No hidden recording or unauthorized transfer:** Microphone access is strictly explicit and RAM-only; optional cloud services for heavy workloads will require clear disclosure and explicit user authorization.
- **Honest limitations:** No software can guarantee absolute security. Normal deletion cannot guarantee physical erasure on SSD/NVMe drives due to wear-leveling; live-only wipes cannot invalidate independently passphrase-wrapped backups or user-copied external files; losing the Windows DPAPI user profile without a valid backup passphrase renders live encrypted memory unrecoverable; decrypted Python strings cannot be guaranteed zero-wiped from process memory; and user-space `os.lstat` checks reduce — but cannot eliminate kernel-level — TOCTOU races.

---

## 9. Modular Ecosystem

Modularity keeps SAM maintainable as capabilities grow across dozens of versions — separating the stable core from optional, replaceable features.

### Implemented Foundation (`src/sam/core/modules.py` — V2+)

- **Independent built-in modules** registered through `ModuleRegistry` (`personality`, `resources`, `diagnostics`, `memory`, plus `voice` on the in-development voice branch).
- **Dependency graph & SemVer bounds:** `DependencySpec` validates version ranges, detects missing/incompatible/circular dependencies, initializes modules in topological order, and shuts them down in reverse order.
- **Fault isolation & toggling:** A failing module reports health errors and recovery hints without crashing unrelated modules; users can enable or disable modules cleanly via configuration or CLI (`sam modules`).

### Planned Extension & Plugin Ecosystem *(Future — Arbitrary Third-Party Execution Disabled)*

- Controlled plugin installation, updates, version compatibility checks, and clean uninstallation.
- Strict separation and sandboxing/signing between SAM's protected core and third-party extensions.
- User-configurable capabilities so each installation stays lean.

---

## 10. Hardware & Performance Philosophy

SAM is engineered around real-world consumer laptops where RAM, VRAM, CPU, and battery are shared with everyday work and gaming:

- **Windows-first, Python 3.12 foundation:** Isolated `.venv`, minimal runtime dependencies (`psutil`, `cryptography` in the core install), optional extras for heavier subsystems like voice.
- **Lazy resource initialization:** Heavy components (memory DB unlock, GPU checks, voice models) are loaded **only** when explicitly invoked — never at startup.
- **No unnecessary background processes:** Zero continuous GPU polling loops and zero idle background daemons in released `V1`–`V3` builds.
- **Optional GPU acceleration & local-first AI:** Designed to use local models where practical and optional GPU acceleration when available, with authorized cloud offloading only if a user chooses it.
- **Measured discipline:** This project records real, reproducible timings in its release reports rather than inventing benchmarks, and never publishes private paths, machine serial numbers, or identifying system details in public documentation.

---

## 11. Development Philosophy & Versioning

SAM follows an incremental, version-based engineering model (`V{N} = v{N // 10}.{N % 10}.0`, with patch releases `vX.Y.Z` for targeted reliability fixes).

### Milestone Engineering Cycle

1. **Inspect** the existing codebase, documentation, tests, and Git baseline before making changes.
2. **Plan** isolated, verifiable milestones and preserve backward compatibility with prior configs and data.
3. **Implement** cleanly by extending existing abstractions rather than duplicating or rewriting working modules.
4. **Verify** with automated tests (`pytest` + coverage), static checks (`ruff`, `bandit`), dependency auditing (`pip-audit`), secret scanning (`detect-secrets`), and regression/recovery checks.
5. **Review & Preserve** exact Git diffs, commit per milestone, keep previous stable tags untouched, and publish only with explicit user approval.

### Actual Verified Release History

| Release Tag | Commit (Dereferenced) | Milestone Summary | Status |
|---|---|---|---|
| `v0.1.0` | `85e5f7f937eee680c77fc80819c60cb9a34c9041` | V1 foundation: core lifecycle, config, logging, Constitution Rev `2.0`, lazy monitor, CLI | Released |
| `v0.2.0` | `a13b2ec69685269d62d97eb882b5d1152d4ad58f` | V2 dependency-aware, fault-isolated `ModuleRegistry` & graph diagnostics | Released |
| `v0.3.0` | `e7fb27a40b5caf56d9a7f9821216819b90bbdfc6` | V3 Encrypted Memory Foundation (SQLite + encrypted vector index, rotation, backup, wipe, CLI) | Released |
| `v0.3.1` | `f26b2e43515f80bf9f76f1f9020f0dcaef263ad9` | V3 recovery, privacy, config/UTF-8 Hindi fixes, `restore-rollback`, stronger backup passphrases | Released |
| `v0.3.2` | `98c270841b4daa068dea5117ea50bdda1d0c0d7b` | V3 short-term expiry, automatic index rebuild, damage-tolerant reads/backups | Tagged |
| `v0.4.0` | `fa8e62d6d03325ff7af54bf03fbdac7a48e3eeac` | V4 offline push-to-talk voice: Hindi/English recognition and stoppable speech | Tagged |
| `v0.5.0` | `69cad4643d5d1fcb42d6bbd7251b00e32cb6863c` | V5 offline wake word, standby, mute, and activation states | Tagged |
| `v0.6.0` | *(this release)* | V6 conversations in Hindi, English, and Hinglish with an optional local AI model | This release |

---

## 12. Long-Term Vision

Over the full roadmap, SAM aims to bring together into **one coherent, user-owned personal AI companion**:

```mermaid
flowchart TB
    CORE["SAM Core\n(Identity • Modes • Permissions • Module Registry)"]
    CORE --- CONV["Natural Conversation\n(Local AI + Optional Cloud)"]
    CORE --- MEM["Encrypted Memory\n(Consent • Continuity • Recovery)"]
    CORE --- VOICE["Voice Experience\n(Hinglish • Wake Words • Barge-In)"]
    CORE --- AV["Desktop Avatar\n(Presence • States • Expressions)"]
    CORE --- PC["Windows PC Companion\n(SCAN → REPORT → APPROVE → EXECUTE → VERIFY)"]
    CORE --- LIFE["Education, Productivity & Wellness\n(Study • Tasks • Routines)"]
    CORE --- EXT["Modular Plugins & Ecosystem\n(Sandboxed • User-Controlled)"]
    CORE -. future possibilities .-> XDEV["Cross-Device Horizon\n(Android • Smart Home • Remote Access)"]
```

Future possibilities such as **Android companion integration**, **smart-home connectivity**, and **secure remote access** remain long-term exploratory ideas — **not** current commitments or implemented features.

### Guiding Philosophy

> **SAM should adapt to the user — never force the user to adapt to SAM.**
> **The user owns the data, controls the permissions, and decides how SAM evolves.**
