# SAM — Master Blueprint

> **Document Purpose:** The single source of truth for SAM's vision, non-negotiable rules, user requirements, hardware reality, V1 starter plan, and unresolved decisions (`OPEN QUESTIONS`).
> **Current Phase:** Prompt 01 — Foundation Documentation Only (no application code written yet).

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
2. **Never** modify, delete, overwrite, or reuse files from the user's existing SAM GitHub repository (`https://github.com/vedanshsinghyadav/sam.git`, currently checked out at `C:\Users\vedan\SAM`).
3. Keep track of the intended project location (`C:\Users\vedan\SAM`) and **never silently change it**. Any change requires explicit user approval (confirmed for Prompt 01: use `C:\Users\vedan\Downloads\SAM` for these foundation docs while leaving `C:\Users\vedan\SAM` untouched).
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
| Active workspace | `C:\Users\vedan\Downloads\SAM` (empty before Prompt 01) | OK | Approved for Prompt 01 documentation |
| Intended location `C:\Users\vedan\SAM` | **Exists (15 items), Git remote = existing `vedanshsinghyadav/sam.git`** | **BLOCKER** | Left completely untouched per Rules 2, 5, 6 |
| Baseline Python | `3.12.10` (`pip 25.0.1`) | OK | User-approved baseline |
| `py` default version | `3.14.8` | RISK | Always run `py -3.12` explicitly when creating `.venv` |
| `python3` alias | Windows Store stub | RISK | Do not rely on `python3` in scripts or docs |
| Git | `2.56.1.windows.2` (global user name & email configured) | OK | Ready when fresh repo is approved |
| GitHub CLI (`gh`) | Not installed | LOW | Optional; releases can be done via GitHub web UI or after installing `gh` |
| Dev tooling (`pytest`, `ruff`, `uv`, `poetry`) | Not installed globally | INFO | Will install inside project `.venv` during V1 |
| Local AI runtime (`ollama`) | Not installed | INFO | Not needed for V1; optional choice for later local-LLM versions |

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

### Proposed V1 Scope (Keep It Small & Solid)
1. **Fresh Git repo & clean folder layout** (matching [ARCHITECTURE.md](ARCHITECTURE.md)) with `.gitignore` blocking all user data, logs, secrets, `.venv`, and backups.
2. **Python 3.12 virtual environment (`.venv`)** with pinned core dependencies and dev tools (`pytest`, `ruff`, security/secret scanners).
3. **Configuration Manager:** Load/validate user config from local JSON/TOML with safe defaults, schema validation, and backup-before-write.
4. **Core Engine & Lifecycle:** Clean startup, health check, graceful shutdown, and module registry (enable/disable modules via config without editing core code).
5. **Personality Loader (Read-Only Constitution):** Load SAM's immutable core identity profile + configurable presentation layer + mode switcher (`companion`, `assistant`, `teacher`, `researcher`, `focus`) — validating that core identity invariants cannot be silently erased.
6. **Hardware/Resource Monitor (Read-Only):** Read real CPU %, RAM used/free, battery status, and optional GPU VRAM (if NVIDIA tooling available) to report current mode readiness (`Normal`, `Low-Resource`, `Gaming/Focus`).
7. **Structured, Privacy-Safe Logging:** Rotating local logs that never write secrets or private message bodies by default.
8. **Simple CLI / Diagnostic Shell (Optional GUI placeholder):** A clean local entry point to verify SAM starts, shows identity/mode/resources, checks module status, and runs self-diagnostics. *(Exact UI framework is an Open Question before building a GUI in V2+.)*
9. **First Automated Tests & Security Checks:** Unit, integration, edge-case, failure/recovery, static analysis, secret scan, and dependency vulnerability scan — with real generated reports.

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
| **OQ-01** | **Permanent fresh project folder path** | `C:\Users\vedan\SAM` holds your old repo; `C:\Users\vedan\Downloads\SAM` currently holds these docs | (a) Keep `C:\Users\vedan\Downloads\SAM`, (b) Move to `C:\Users\vedan\SAM-Companion` or `C:\Users\vedan\Projects\SAM`, (c) Manually archive/move old `C:\Users\vedan\SAM` yourself later | Before Git init / V1 |
| **OQ-02** | **GitHub repository visibility & name confirmation** | Remote connected to `https://github.com/vedanshsinghyadav/SAM.git` (verified empty before initial upload); confirm visibility in GitHub UI | Verify **Private** recommended (cannot be changed via `git push`) | Immediate |
| **OQ-03** | **Local AI model runtime (free-by-default)** | Decides how SAM thinks offline within 2.6–8 GB RAM/VRAM headroom | `ollama`, `llama.cpp` (llama-cpp-python), `ONNX Runtime`, or pluggable adapter supporting multiple | V3–V5 |
| **OQ-04** | **Optional cloud AI fallback policy** | Defines if/when user-supplied API keys (e.g., Gemini, OpenRouter, etc.) may ever be enabled | (a) Strictly offline-only for now, (b) Optional opt-in per-chat cloud adapter with explicit badge | V6–V10 |
| **OQ-05** | **Desktop UI framework** | Determines RAM use, Windows look/feel, animation/avatar support | `PySide6` (Qt), `Tauri` (Web UI + Rust/Python), `CustomTkinter`, or Web UI in local window | V2–V4 |
| **OQ-06** | **Speech-to-Text (STT) engine** | Offline accuracy for Hindi/English/Hinglish vs. RAM/VRAM use | `faster-whisper`, `whisper.cpp`, Vosk, or pluggable interface | V11–V15 |
| **OQ-07** | **Text-to-Speech (TTS) & voice profile format** | Natural feminine Hindi/English/Hinglish voice + speed/pitch/expression + importable profiles | `Piper`, `Kokoro`, `XTTS`/Coqui fork, `Edge TTS` (cloud caveat!), or pluggable adapter | V12–V18 |
| **OQ-08** | **Avatar technology** | 2D lightweight vs. Live2D vs. 3D VRM impacts GPU VRAM & thermals heavily | Static/animated 2D sprite, Live2D-style, 3D VRM, or user-selectable tiers | V21–V30 |
| **OQ-09** | **Local database & encryption key management** | Protects user memories and determines recovery if password/key is forgotten | SQLite + SQLCipher, SQLite + Fernet/AES-GCM field encryption, Windows DPAPI + passphrase | V4–V8 |
| **OQ-10** | **Exact numeric resource caps** | Concrete pass/fail gates for RAM, idle CPU, VRAM, and startup time | Measure baseline in V1 first, then lock exact budgets (e.g., idle RAM `< 150 MB` core) | V1 |
| **OQ-11** | **Plugin isolation / sandboxing model** | Untrusted plugins can steal data or crash SAM | In-process trusted + manifest checks vs. separate subprocess with restricted IPC | V31–V40 |
| **OQ-12** | **Backup destination & retention schedule** | Protects memories/configs from corruption or bad updates | Local folder only, external drive, or user-managed encrypted archive; keep last `N` snapshots | V5–V10 |
| **OQ-13** | **Software license** | Matters if repo is ever made public | Private/All Rights Reserved, MIT, Apache-2.0, GPL-3.0 | Before GitHub release |
| **OQ-14** | **GitHub CLI (`gh`) installation** | Enables automated release creation & PR checks from terminal | Install `gh` later, or manage releases manually in browser | Before V1 release |
| **OQ-15** | **Hinglish & Hindi script preferences** | Determines whether SAM replies in Roman Hinglish, Devanagari Hindi, or mirrors user | Default: mirror user's script automatically (confirm preference) | V1–V3 |
| **OQ-16** | **Release numbering style** | Prompt specifies `V1`–`V100`; SemVer (`0.1.0`) also helps Python tools | Pair both: e.g., `V1 (0.1.0)` → `V100 (10.0.0)` or `V1 (1.0.0)` | Before V1 tag |

---

## 10. Success Criteria for Prompt 01 (This Deliverable)

- [x] Environment and directory conflict inspected and honestly reported.
- [x] All 10 required foundation documents created without overwriting any existing file.
- [x] No application code written yet.
- [x] Git remote configured to user-specified empty repo (`https://github.com/vedanshsinghyadav/SAM.git`).
- [x] Every unresolved decision marked as an `OPEN QUESTION`.
- [x] Clear V1 proposal, blockers, and next step presented for user confirmation.
