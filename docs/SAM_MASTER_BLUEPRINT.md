# SAM — Master Blueprint

> **Document Purpose:** The single source of truth for SAM's vision, non-negotiable rules, user requirements, hardware reality, V1 starter plan, and unresolved decisions (`OPEN QUESTIONS`).
> **Current Phase:** V1 (`v0.1.0`) foundation implemented on `main` (see [CHANGELOG.md](../CHANGELOG.md)).

---

## 1. Plain-Language Vision

SAM is your personal desktop AI companion for Windows 11. Unlike a generic chatbot that resets its tone every time you update it, SAM is designed to feel like a consistent, thoughtful, emotionally aware companion who can also switch into a sharp teacher, researcher, or productivity partner when you need to get work done.

She is built on three promises:

1. **Identity First:** Her warmth, personality, humor, honesty, and Hindi/English/Hinglish voice are core product features protected by [PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md).
2. **You Own Everything:** Your data stays on your machine by default. No paid API is required. Sensitive actions always ask first. You can inspect, edit, export, or delete any memory.
3. **Built to Grow Safely:** Instead of one giant tangled file, SAM is split into small, clear modules across 100 planned versions (`V1`–`V100`). Every version must earn its release through real tests and security checks.

---

## 2. Absolute Project Rules

Every contributor, tool, and future update must obey these rules without exception:

1. Build SAM as a completely **fresh project**.
2. **Never** modify, delete, overwrite, rename, reset, commit, push, or reuse files from the user's old repository (`https://github.com/vedanshsinghyadav/sam.git`, checked out at `<USER_HOME>\SAM`), and **never** use it (or its case-insensitive alias `SAM.git`) as the new project's remote.
3. Keep track of workspace location decisions and **never silently change them**. Current workspace is `<USER_HOME>\Downloads\SAM`; proposed permanent destination is `<USER_HOME>\Projects\SAM` (does not exist yet — awaiting explicit approval before copying/moving).
4. **Never** overwrite existing files without explicit permission.
5. Keep code, folders, and documentation **easy for a beginner to understand, manage, maintain, and expand**.
6. **Document before coding.** Never rush into implementation before architecture, security, privacy, and requirements are written down.
7. **Honest reporting only.** Never claim a feature, test, security check, or GitHub upload succeeded unless it was actually executed and verified.
8. **Explain technical decisions in simple language.**

---

## 3. Development Philosophy

| Principle | What It Means in Practice |
|---|---|
| **Simplicity** | Choose clean, readable solutions over clever, fragile abstractions. |
| **Modularity** | Keep unrelated parts separate so changing voice does not break memory. |
| **Security** | Refuse unsafe shortcuts, even if they seem more convenient. |
| **Privacy** | Keep data local unless the user explicitly enables a transparent cloud option. |
| **Transparency** | Show what SAM is doing, which model answered, and what leaves the PC. |
| **Reliability** | Fix failures and verify fixes instead of rushing a version tag. |
| **Honesty** | Report real test gaps, limits, and unfinished items openly. |
| **User Control** | SAM assists and suggests; the user always holds final authority. |
| **Personality Consistency** | Updates improve SAM's abilities without erasing who she is. |

---

## 4. Target User Customization Goals

Over time (via the dashboard and configuration files, **without editing core source code** once each module exists), the user will be able to:

- Change SAM's voice from the dashboard.
- Import compatible voice profiles.
- Adjust voice speed, pitch, and expression.
- Change avatar appearance.
- Adjust personality *presentation* (such as energy level, teasing balance, or formality) without destroying SAM's core identity.
- Install and uninstall compatible plugins.
- Enable and disable individual modules.
- Update compatible modules independently.
- Switch between compatible AI models (local or explicitly approved cloud).
- View, edit, export, and delete memories.
- Grant, review, and revoke module permissions.
- Restore previous configurations and app versions.

> **Important Technical Reality Check:** We never promise that a *brand-new capability* can appear without writing code. What modularity guarantees is that **installing, swapping, and configuring an already-developed compatible module** does not require editing SAM's core application code.

---

## 5. Hardware Reality & Resource Budget

Target machine: **ASUS ROG Strix G16 (Windows 11)**

| Resource | Advertised Spec | Verified During Inspection | Design Rule |
|---|---|---|---|
| **CPU** | Intel Core Ultra 9 275HX | 24 cores / 24 threads | Keep idle background CPU near zero; throttle work on battery |
| **GPU** | NVIDIA RTX 5060 Laptop (8 GB VRAM) | `8151 MiB` total / `7899 MiB` free | Treat VRAM as shared; unload heavy models in Gaming Mode |
| **RAM** | 16 GB DDR5 | `15.38 GB` visible / **`2.62 GB` free** | Critical: Windows + apps already use most RAM! Idle target must be tiny |
| **Storage** | 1 TB SSD | `367.33 GB` free on `C:` | Track model/backup disk usage; warn before big downloads |
| **Power / Thermals** | Gaming laptop | Not measured yet | Detect battery vs. AC power and thermal pressure where supported |

### Why That `2.62 GB` Free RAM Finding Matters
At the time we inspected this PC, only **2.62 GB out of 15.38 GB** of RAM was free. That single measurement proves why SAM must **never** assume 16 GB RAM or 8 GB VRAM is reserved solely for her. Heavy features (local LLMs, local speech, 3D avatar) must load lazily (only when enabled/needed), unload cleanly when idle or when the user plays games, and fall back gracefully to lighter modes.

*Note: Exact numeric RAM/CPU/VRAM budget caps are listed in Open Questions below so we validate them with real benchmarks in V1–V5 rather than guessing.*

---

## 6. Environment Inspection Summary & Blockers

| Check | Result | Severity | Notes |
|---|---|---|---|
| Active workspace | `<USER_HOME>\Projects\SAM` (docs + `.gitignore` + `.gitattributes` + `.git`) | OK | Migrated from `<USER_HOME>\Downloads\SAM` (`51/51` files SHA-256 verified); Downloads kept as backup |
| Old repository `<USER_HOME>\SAM` | **Exists (15 items), remote = `vedanshsinghyadav/sam.git`, HEAD `f979d05`** | **PROTECTED** | Strictly off-limits; verified untouched |
| Current local `origin` | `https://github.com/vedanshsinghyadav/sam-companion.git` | **OK** | Verified empty **PUBLIC** repo; separated from old `SAM.git` |
| Baseline Python | `3.12.10` (`pip 25.0.1`) | OK | Official baseline (`py -3.12 -m venv .venv` + `pip`; no `uv`/`poetry` required) |
| `py` default version | `3.14.8` | RISK | Always run `py -3.12` explicitly when creating `.venv` |
| `python3` alias | Windows Store stub | RISK | Do not rely on `python3` in scripts or docs |
| Git | `2.56.1.windows.2` (global user name & email configured) | OK | Ready to connect new `sam-companion.git` remote |
| GitHub CLI (`gh`) | Not installed | LOW | Create `sam-companion` manually via GitHub web UI |
| Secret scanners | `gitleaks`, `detect-secrets`, `trufflehog` not installed | MEDIUM | Install `detect-secrets` in `.venv` during V1 (or optional external `gitleaks` binary) |
| Dev tooling (`pytest`, `ruff`, `bandit`, `pip-audit`) | Not installed globally | INFO | Will install inside project `.venv` during V1 (plain `venv` + `pip`) |
| Local AI runtime (`ollama`) | Not installed | INFO | Not needed for V1; optional choice for later local-LLM era (`V16–V25`) |

---

## 7. Security, Privacy & PC Control Summary

- **Local-first & free-by-default:** Core app requires no paid API or subscription.
- **Offline-capable core:** Chat interface, config, local memory management, and personality system work offline wherever feasible.
- **Encrypted sensitive local data:** Memories, personal notes, and sensitive settings encrypted at rest.
- **No covert capture:** No hidden camera, microphone, screen recording, or keystroke logging.
- **Explicit consent:** Sensitive actions, network calls, and data sharing require clear user permission.
- **No hardcoded secrets:** Credentials/keys (if a user ever adds optional cloud keys) live in OS credential storage or untracked local secret stores, never in Git.
- **Mandatory PC Control Gate:** Every PC operation must execute strictly as:
  **`SCAN → REPORT → APPROVE → EXECUTE → VERIFY`**
- **No self-escalation:** SAM can never grant herself additional permissions.

See full rules in [SECURITY_POLICY.md](SECURITY_POLICY.md) and [PRIVACY_POLICY.md](PRIVACY_POLICY.md).

---

## 8. Proposed V1 Plan (Minimum Trustworthy Foundation)

**Goal of V1 (`0.1.0`):** Build the smallest clean, runnable, well-tested skeleton of SAM with zero bloat, proving modularity, configuration safety, personality constitution loading, logging, basic resource sensing, and all applicable release gates.

### Proposed V1 Scope (`v0.1.0` — Keep It Small & Solid)
1. **Separated fresh Git repo & clean folder layout** (matching [ARCHITECTURE.md](ARCHITECTURE.md)) with narrowed `.gitignore` + `.gitattributes` pointing strictly to `sam-companion.git`.
2. **Python 3.12 virtual environment (`.venv`)** created via `py -3.12 -m venv .venv` using plain `pip` with minimal runtime deps (stdlib + `psutil`) and dev tools (`pytest`, `ruff`, `bandit`, `pip-audit`, `detect-secrets`, `hypothesis`).
3. **Configuration Manager (minimal):** Load/validate non-secret user config from local JSON (no external TOML-writer dep needed) with safe defaults, schema validation, **Windows atomic writes** (temp file + flush + `os.replace()` + transient lock retry), and **minimal backup-before-write**. *(Expanded to full multi-snapshot diff/restore manager in `V4`.)*
4. **Core Engine & Minimal Module Registry:** Clean startup, health check, graceful shutdown, and basic enable/disable module registry driven by config. *(Expanded with dependency graph & fault isolation in `V2`.)*
5. **Personality Loader (Read-Only Constitution Rev `2.0`):** Load SAM's immutable core identity manifest with **SHA-256 integrity verification (fail closed on mismatch)**, configurable presentation schema validation, and **all 7 `personality_mode` values** (`companion`, `best_friend`, `assistant`, `teacher`, `researcher`, `agent`, `support`) — kept strictly separate from `resource_mode` and `network_mode`.
6. **Hardware/Resource Monitor (Read-Only, Lazy GPU Polling):** Read CPU %, RAM used/free, battery status (via `psutil`), and **lazy on-demand** optional GPU VRAM (`nvidia-smi` never polled continuously in a loop) to report `resource_mode` readiness (`normal`, `eco`, `low_resource`, `gaming_focus`) and `network_mode` (`offline` by default in V1).
7. **Structured, Privacy-Safe Logging:** Rotating local logs that never write secrets, API keys, or private message bodies by default.
8. **Simple CLI / Diagnostic Shell:** A clean local entry point to verify SAM starts, displays identity/modes/resources, checks module status, records actual idle RSS MB & startup ms (to calibrate `OQ-10`), and runs self-diagnostics.
9. **First Automated Tests & Security Checks:** Unit, integration, edge-case, failure/recovery, rollback drill, static analysis, secret scan, and dependency vulnerability scan — with real generated reports.

### Explicitly OUT of Scope for V1
- No AI model weights downloaded yet (keeps V1 tiny and fast to verify).
- No voice recording, TTS, or STT yet.
- No avatar rendering yet.
- No browser automation or PC control execution yet.
- No plugin marketplace or third-party code execution yet.
- No cloud APIs or network telemetry.

---

## 9. OPEN QUESTIONS (Require User Decision Before/During Early Versions)

No unapproved decisions have been invented. Every item below stays **open** until you confirm it:

| ID | Decision Needed | Why It Matters | Simple Options to Consider | Needed By |
|---|---|---|---|---|
| **OQ-01** | **Permanent fresh project folder path (DECIDED)** | Migrated to `<USER_HOME>\Projects\SAM` (`51/51` SHA-256 verified); `<USER_HOME>\Downloads\SAM` kept as backup | Done | Decided |
| **OQ-02** | **GitHub repository setup (DECIDED & CREATED)** | New empty **PUBLIC** repo `https://github.com/vedanshsinghyadav/sam-companion.git`; `origin` separated from old `SAM.git` | Awaiting final push approval | Immediate |
| **OQ-03** | **Local AI model runtime (free-by-default)** | Decides how SAM thinks offline within 2.6–8 GB RAM/VRAM headroom | `ollama`, `llama.cpp` (llama-cpp-python), `ONNX Runtime`, or pluggable adapter supporting multiple | `V16–V25` |
| **OQ-04** | **Optional cloud AI fallback policy** | Defines if/when user-supplied API keys may ever be enabled | (a) Strictly offline-only, (b) Optional opt-in per-chat cloud adapter with explicit badge | `V16–V25` |
| **OQ-05** | **Desktop UI framework (DECIDED in V11: tkinter)** | Determines RAM use, Windows look/feel, animation/avatar support | `PySide6` (Qt), `Tauri` (Web UI + Rust/Python), `CustomTkinter`, or loopback-only (`127.0.0.1`) local Web UI | `V6–V10` |
| **OQ-06** | **Speech-to-Text (STT) engine** | Offline accuracy for Hindi/English/Hinglish vs. RAM/VRAM use | `faster-whisper`, `whisper.cpp`, Vosk, or pluggable interface | `V26–V35` |
| **OQ-07** | **Text-to-Speech (TTS) & voice profile format** | Natural feminine Hindi/English/Hinglish voice + speed/pitch/expression + importable profiles | `Piper`, `Kokoro`, `XTTS`/Coqui fork, `Edge TTS` (cloud caveat!), or pluggable adapter | `V26–V35` |
| **OQ-08** | **Avatar technology (DECIDED for V8: 2D vector figure, see [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md))** | 2D lightweight vs. Live2D vs. 3D VRM impacts GPU VRAM & thermals heavily | Static/animated 2D sprite, Live2D-style, 3D VRM, or user-selectable tiers | `V36–V45` |
| **OQ-09** | **Local database & encryption key management (DECIDED for V3)** | SQLite primary + separate encrypted vector index, `AES-256-GCM` + `HKDF-SHA256` subkeys (`CEK`/`VEK`/`IK`/`BIK`), Windows DPAPI envelope, `scrypt` portable backup wrap (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)) | Done | Decided (`V3`) |
| **OQ-10** | **Exact numeric resource caps** | Concrete pass/fail gates for RAM, idle CPU, VRAM, and startup time | Measure baseline in `V1`, lock thresholds by `V5` | `V1`–`V5` |
| **OQ-11** | **Plugin isolation / sandboxing model** | Untrusted plugins can steal data or crash SAM | In-process trusted + manifest checks vs. separate subprocess with restricted IPC | `V66–V75` |
| **OQ-12** | **Backup destination & retention schedule (DECIDED for V3)** | Local-only `backups/memory/` (gitignored), retain last `5` generation-locked authenticated snapshots; user-initiated off-device encrypted copy (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)) | Done | Decided (`V3`) |
| **OQ-13** | **Software license (DECIDED for now)** | **No license initially** on public `sam-companion` repo (do not add one without explicit approval) | Revisit only when user explicitly decides | Revisit later |
| **OQ-14** | **GitHub CLI (`gh`) installation** | Enables automated release creation & PR checks from terminal | Install `gh` later, or manage releases manually in GitHub web UI | Optional |
| **OQ-15** | **Hinglish & Hindi script preferences** | Determines whether SAM replies in Roman Hinglish, Devanagari Hindi, or mirrors user | Default: mirror user's script automatically (confirm preference) | `V16–V25` |
| **OQ-16** | **Release numbering style (DECIDED)** | Consistent `V1`–`V100` ↔ SemVer pairing | **`V1 = v0.1.0`, `V2 = v0.2.0`, …, `V10 = v1.0.0`, …, `V100 = v10.0.0`** (`major = V // 10`, `minor = V % 10`, `patch = 0`) | Decided |

---

## 10. Foundation Checkpoints

- [x] **Foundation Blueprint:** Environment inspected and all 10 foundation documents created.
- [x] **Read-Only Audit:** Contradictions, security gaps, and `.gitignore` issues classified.
- [x] **Documentation Finalization:** Audit corrections applied, `.gitattributes` added, `.gitignore` narrowed, `V1`–`V100` SemVer mapping locked, and public `sam-companion` target documented.
- [x] **Workspace Migration & Repo Separation:** Empty **PUBLIC** `sam-companion` repo created & verified, project copied to `<USER_HOME>\Projects\SAM` (`51/51` SHA-256 match), local paths replaced with `<USER_HOME>`, and `origin` separated to `sam-companion.git`.
- [x] **V1 (`v0.1.0`) Foundation:** Released (`85e5f7f`, `51/51` tests pass, `89%` coverage).
- [x] **V2 (`v0.2.0`) Module Intelligence & Reliability:** Released (`a13b2ec`, `67/67` tests pass, `89%` coverage).
- [x] **V3 (`v0.3.0`) Milestone 1:** Branch `version/v003-memory`, approved design ([V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)), `.gitignore` hardening, and `cryptography` dependency verified.
- [x] **V3 (`v0.3.0`) Encrypted Memory Foundation:** Released (`e7fb27a`); recovery and privacy fixes in `v0.3.1` ([report](releases/V003_1_RELEASE_REPORT.md)).
