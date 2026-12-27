# SAM — System Architecture

> **Document Purpose:** Explain how SAM is structured into simple, independent, easy-to-manage pieces — so you can add, replace, disable, or update compatible modules without tangling up the core app.
> **Implementation Status:** **V11 (`v1.1.0`)**: V2 core (`core/`, dependency-aware `modules.py`, `personality/`, `monitoring/`, `cli/`) plus the V3 Memory Foundation (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md) — `src/sam/memory/`, `SamApp` lazy integration, `sam memory` CLI). V4 added voice (`src/sam/voice/`, see [V4_VOICE_DESIGN.md](V4_VOICE_DESIGN.md)). V7 adds `src/sam/companion/`, see [V7_EMOTIONAL_DESIGN.md](V7_EMOTIONAL_DESIGN.md). V8 adds `src/sam/avatar/`, see [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md). V9 adds `src/sam/pc_control/` with PC and browser actions, see [V9_PC_AUTOMATION_DESIGN.md](V9_PC_AUTOMATION_DESIGN.md). V10 adds `src/sam/vision/` and `src/sam/devices/`, see [V10_VISION_DESIGN.md](V10_VISION_DESIGN.md). V11 adds `src/sam/settings/`, `src/sam/desktop/` (window, starter, updates), and the model manager, see [V11_CONTROL_CENTER_DESIGN.md](V11_CONTROL_CENTER_DESIGN.md). Research and plugins remain planned for later eras.

---

## 1. Architecture Goals (In Plain Language)

Think of SAM like a **modern desk setup with plug-in accessories**:

- The **desk** (Core Engine) provides power, organization, and safety rules.
- The **accessories** (Voice, Avatar, Memory, AI Models, PC Control, Research, Browser, Plugins) plug into standard sockets (documented **Extension Interfaces**).
- If you unplug the webcam/avatar or switch speakers/voice, the desk keeps working smoothly.
- No accessory is allowed to secretly take over your computer or erase SAM's personality.

---

## 2. High-Level System Diagram

```mermaid
flowchart TD
    User["User (Dashboard / Chat / Voice)"] --> UI["Presentation Layer (UI / Avatar / CLI)"]
    UI --> Core["Core Engine & Lifecycle Manager"]

    Core --> EventBus["Internal Event Bus & Permission Gate"]
    Core --> Resource["Resource & Power Monitor"]
    Core --> Config["Configuration & Backup Manager"]
    Core --> Logger["Privacy-Safe Logger"]

    EventBus --> Personality["Personality Core & Mode Manager"]
    EventBus --> Models["AI Model Adapter Interface"]
    EventBus --> Memory["Encrypted Local Memory Store"]
    EventBus --> Voice["Voice Engine & Voice Profiles"]
    EventBus --> PCControl["PC Control (SCAN-REPORT-APPROVE-EXECUTE-VERIFY)"]
    EventBus --> Research["Research Module"]
    EventBus --> Browser["Browser Integration Module"]
    EventBus --> Plugins["Plugin Host & Extensions"]
```

---

## 3. All 17 Required Modular Areas

Every single required area gets its own clear home. Core source code (`src/sam/`) is strictly separated from your personal runtime data (`data/`, `logs/`, `backups/`) so updating code never wipes your memories or settings.

| # | Area | Planned Folder | Responsibility | Editable Without Core Code? |
|---|---|---|---|---|
| 1 | **Core engine** | `src/sam/core/` | App startup/shutdown, event bus, module registry, health checks, graceful degradation | No (core), controlled by config |
| 2 | **Personality** | `src/sam/personality/` + `config/personality/` | Immutable Constitution validator + mode rules + user presentation preferences | Presentation yes; core identity protected |
| 3 | **Voice engine & voice profiles** | `src/sam/voice/` + `data/voice_profiles/` | Pluggable STT/TTS adapters, speed/pitch/expression settings, importable compatible voice profiles | Yes (swap profiles & tune via dashboard) |
| 4 | **Avatar** | `src/sam/avatar/` + `data/avatars/` | Avatar renderer adapter, appearance packs, animation triggers, idle/off fallback | Yes (swap compatible packs & settings) |
| 5 | **Memory** | `src/sam/memory/` + `data/memory/` | Encrypted short-term/long-term memory, search, view, edit, export, delete | Yes (manage via dashboard/user controls) |
| 6 | **AI models** | `src/sam/models/` + `config/models/` | Common adapter for local (and optional opt-in cloud) models, streaming, context limits | Yes (switch compatible models & settings) |
| 7 | **PC control** | `src/sam/pc_control/` | Windows actions strictly behind `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` | Permissions/enablement yes |
| 8 | **Research** | `src/sam/research/` | Structured web/doc research workflows with source citations and explicit network consent | Enable/disable & settings yes |
| 9 | **Browser integration** | `src/sam/pc_control/browser.py` | Consent-gated browser assistance (only when explicitly authorized) | Enable/disable & permissions yes |
| 10 | **Plugins & extensions** | `src/sam/plugins/` + `plugins/` | Manifest validator, permission gate, install/uninstall/enable/disable compatible plugins | Yes (install/remove compatible plugins) |
| 11 | **Configuration** | `config/` | User settings, module toggles, resource profiles, schema-validated TOML/JSON | Yes (dashboard or config file) |
| 12 | **User data** | `data/` *(gitignored)* | Encrypted memories, imported voice profiles, avatars, user files — never committed to Git | Yes (user-owned local data) |
| 13 | **Logs** | `logs/` *(gitignored)* | Rotating, privacy-redacted diagnostic and audit logs | Retention/verbosity yes |
| 14 | **Backups** | `backups/` *(gitignored)* | Versioned snapshots of config, encrypted memory, and module manifests for rollback | Yes (restore from dashboard/CLI) |
| 15 | **Tests** | `tests/` | Unit, integration, regression, edge-case, security, privacy, and performance tests | N/A (dev & release verification) |
| 16 | **Documentation** | `docs/` + root `.md` files | Architecture, policies, guides, release reports, security/perf audits | N/A (kept updated per version) |
| 17 | **Updates** | `src/sam/updates/` + `updates/` | Version checking, backup-before-update, compatibility checks, module updates, rollback | Yes (update compatible modules safely) |

> **Golden Rule of Separation:** Nothing inside `data/`, `logs/`, `backups/`, or `.env` (if ever created) may ever be tracked by Git.

---

## 4. Planned Top-Level Directory Layout

```text
sam-companion/
├── README.md
├── CHANGELOG.md
├── pyproject.toml              # Project metadata, deps (psutil, cryptography), ruff/pytest/bandit config
├── .gitignore                  # Narrowed privacy-first rules for PUBLIC repo
├── .gitattributes              # Consistent LF/CRLF line-ending rules
├── config/
│   └── default_config.json     # Safe non-secret defaults template
├── plugins/
│   └── README.md               # Placeholder (third-party execution disabled)
├── docs/                       # Architecture, Constitution, policies, V3 design, roadmap & release reports
├── src/
│   └── sam/
│       ├── core/               # app, config, errors, logging_setup, modules, paths
│       ├── personality/        # constitution.json (Rev 2.0) + SHA-256 loader
│       ├── monitoring/         # Lazy CPU/RAM/disk/battery/GPU monitor
│       ├── memory/             # V3: crypto, models, database, embeddings, vector_index, manager, rotation, backup, fs_safety, wipe
│       └── cli/                # main.py + memory_cli.py (15 `sam memory` subcommands)
└── tests/                      # Unit, integration, adversarial, fuzz & CLI tests
```
├── config/                     # Non-secret defaults & schemas ONLY (no secrets/API keys)
├── plugins/                    # User-installed compatible plugins (gitignored except README)
├── data/                       # Private user data & encrypted memory (GITIGNORED)
├── logs/                       # Local rotating logs (GITIGNORED)
├── backups/                    # Config & memory snapshots (GITIGNORED)
├── updates/                    # Staged update packages & rollback metadata (GITIGNORED)
├── tests/                      # Automated test suites mirroring src/sam/
└── docs/
    ├── releases/               # Per-version test, security, performance reports
    └── guides/                 # Beginner setup, backup, restore, plugin guides
```

---

## 5. How Extension Interfaces Work (Beginner Explanation)

An **Extension Interface** is simply a clear "plug shape" (a Python protocol/abstract base class + a versioned manifest file). Any module that fits that shape can be loaded by SAM without editing the Core Engine.

Planned core interfaces:

1. **`ChatModel`** *(built in V6)* — Takes conversation context + personality instructions, streams text, and reports whether it is local and why it cannot answer. See [V6_CONVERSATION_DESIGN.md](V6_CONVERSATION_DESIGN.md).
2. **`SpeechToText`** *(built in V4)* — Converts recorded audio (only when user activates listening!) into text + language.
3. **`TextToSpeech`** *(built in V4)* — Converts text into audio with a chosen voice and speed. Emotion, pitch, and style are planned.
4. **`WakeDetector`** *(built in V5)* — Reports that a wake phrase was heard, without turning other speech into text. See [V5_WAKE_WORD_DESIGN.md](V5_WAKE_WORD_DESIGN.md).
5. **`Avatar`** *(built in V8)* — Receives the mood, the state, and the sound of SAM's voice, and shows a 2D figure (or does nothing when closed). The voice reaches it through `SpeechListener`. See [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md).
6. **`MemoryStore`** — Stores, searches, edits, exports, and deletes encrypted memory records with user consent tags.
7. **`Action`** *(PC control, built in V9)* — Implements `scan()`, `execute()`, and `verify()`. `ActionEngine` shows the plan, checks permissions and the single-use, hash-bound approval, and writes the log, so an action cannot skip a step. See [V9_PC_AUTOMATION_DESIGN.md](V9_PC_AUTOMATION_DESIGN.md).
8. **`ResearchProvider`** — Performs consent-gated local document or web research queries, declares destination domains, returns structured summaries with source citations, and respects `network_mode = offline`.
9. **Browser** *(built in V9 as actions of PC control)* — Strictly opt-in and permission-gated (never silent background scraping or credential access). Respects `network_mode = offline`.
10. **`PluginManifest`** — Declares plugin ID, version, compatible SAM API version, required permissions, entry point, author, and checksum/signature metadata (exact signing policy is `OPEN QUESTION` under `OQ-11`).

> **Honest Scope Caveat:** If you want a totally new kind of feature (for example, controlling a brand-new smart-home device SAM has never supported), someone still has to write a compatible plugin for it. What this architecture guarantees is that once that plugin exists, you can install, enable, configure, update, or remove it without modifying SAM's core code.

### Quick Copy-Paste Module Example (Matches V1 `SamModule` Interface)

Below is a minimal trusted local module matching `src/sam/core/modules.py`:

```python
from sam.core.modules import SAM_MODULE_API_VERSION, BuiltinModule, ModuleRegistry

# 1. Define a minimal module descriptor (required metadata + health_check)
hello_module = BuiltinModule(
    module_id="hello_world",           # lowercase letters, digits, underscores (2-32 chars)
    name="Hello World Module",
    version="0.1.0",
    api_version=SAM_MODULE_API_VERSION,  # must match supported API version (1)
    description="Minimal example module for SAM V1.",
    health_fn=lambda: {"ok": True, "message": "ready"},
)

# 2. Register into ModuleRegistry (untrusted modules are blocked in V1)
registry = ModuleRegistry()
registry.register(hello_module, trusted_builtin=True, enabled=True)

# 3. Enable / disable safely without rewriting core code
registry.set_enabled("hello_world", False)
print(registry.list_modules())

# 4. Run isolated health checks (exceptions never crash SAM)
registry.set_enabled("hello_world", True)
print(registry.check_health())
```

**Compatibility & Test Commands:**
- `api_version` must equal `SAM_MODULE_API_VERSION` (`1`); mismatched modules are marked `incompatible` and cannot be enabled.
- Untrusted/third-party modules (`trusted_builtin=False`) raise `ModuleRegistryError` in V1.
### V2 Module Dependency Lifecycle (`src/sam/core/modules.py`)

V2 upgrades `ModuleRegistry` while keeping V1 modules 100% compatible:

1. **Declare dependencies (optional):** Pass `dependencies=(DependencySpec("storage", min_version="1.0.0"),)` or plain module ID strings.
2. **Validate graph:** Detects missing dependencies, incompatible SemVer / API versions, unsafe `module_path` traversals, self/duplicate dependencies, and circular dependency cycles (DFS 3-color traversal).
3. **Initialize safely (`initialize_all()`):** Uses deterministic topological sort (Kahn's algorithm) so dependencies start **before** dependents. If one module fails, only its dependents are blocked (`blocked_dependency`) — unrelated healthy modules keep running.
4. **Health & recovery (`check_health()`):** Exceptions are isolated per module with clear `recovery_hint` text; if a later check returns `ok: True`, the module automatically recovers out of `error`.
5. **Toggle safely (`set_enabled()`):** Blocks disabling a module required by active dependents unless `cascade=True`, and blocks enabling a module whose dependency is missing, incompatible, or disabled.
6. **Shutdown safely (`shutdown_all()`):** Shuts down initialized modules in exact **reverse** dependency order, isolating cleanup exceptions so every remaining module still cleans up.

```python
from sam.core.modules import (
    SAM_MODULE_API_VERSION,
    BuiltinModule,
    DependencySpec,
    ModuleRegistry,
)

storage = BuiltinModule(
    module_id="storage",
    name="Storage",
    version="1.0.0",
    api_version=SAM_MODULE_API_VERSION,
    description="Example base module.",
)
memory = BuiltinModule(
    module_id="memory",
    name="Memory",
    version="0.2.0",
    api_version=SAM_MODULE_API_VERSION,
    description="Depends on storage >= 1.0.0.",
    dependencies=(DependencySpec("storage", min_version="1.0.0"),),
)

reg = ModuleRegistry()
reg.register(memory)   # Registered out of order on purpose
reg.register(storage)
print(reg.initialize_all())   # Starts: ["storage", "memory"]
print(reg.diagnose_graph())   # Inspect order, cycles, hints
print(reg.shutdown_all())     # Stops:  ["memory", "storage"]
```

Run V1 & V2 module tests:
```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest tests/test_modules.py tests/test_modules_v2.py -v
```

---

## 6. Three Separated Mode Axes (Resource, Network & Personality)

SAM keeps **three independent mode axes** so changing power/privacy settings never accidentally scrambles who SAM is:

| Axis | Allowed Values | Purpose |
|---|---|---|
| **`personality_mode`** | `companion`, `best_friend`, `assistant`, `teacher`, `researcher`, `agent`, `support` | How SAM communicates (defined in [PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md) Rev `2.0`) |
| **`resource_mode`** | `normal`, `eco`, `low_resource`, `gaming_focus` | How much RAM/VRAM/CPU SAM may consume |
| **`network_mode`** | `offline` *(default)*, `online_approved` *(only with the V9 browser permission)* | Whether network-capable modules are permitted to make outbound calls |

### Resource-Aware Operating Modes (`resource_mode`)

Because the target laptop had only **`2.62 GB` free RAM** during inspection (out of `15.38 GB` visible) and shares an `8 GB` RTX 5060 GPU with Windows/games, SAM uses adaptive operating modes:

| Mode | Trigger | Behavior |
|---|---|---|
| **`normal`** | AC power, healthy free RAM/VRAM, low CPU load | Active UI, optional voice/avatar, standard local model if enabled |
| **`eco`** | Running on battery or elevated thermals | Lower polling rate, pause non-essential animations, prefer lightweight models |
| **`low_resource`** | Free RAM or VRAM drops below configured threshold | Unload heavy optional modules (avatar/local LLM/TTS), keep text core alive |
| **`gaming_focus`** | User toggle or detected fullscreen game/app (opt-in) | Minimal idle tray footprint, zero GPU/VRAM usage, mute proactive pings, short responses |

**Lazy GPU Polling Rule:** Never invoke `nvidia-smi` or GPU telemetry in a tight background loop (wakes dGPU, burns battery, adds thermal noise). Poll VRAM lazily/on-demand only when a GPU feature requests it or the user opens diagnostics — never continuously in `eco` or `gaming_focus` mode.

**Windows Atomic Configuration Writes:** Every write to `config/` must (1) save a backup copy of the prior file, (2) write to a temporary file in the same directory, (3) flush & `fsync`, (4) swap atomically via `os.replace()` with bounded retries for transient Windows/antivirus file locks.

**Localhost Binding Rule:** If any local web dashboard or IPC HTTP server is ever added (`OQ-05`), it must bind strictly to **`127.0.0.1`** (never `0.0.0.0` or LAN interfaces) and require a per-session secret token.

If a requested feature cannot run because RAM/VRAM is too low, SAM **degrades gracefully**: she tells the user honestly in plain language (e.g., *"I don't have enough free memory for local voice right now, so I switched to text mode"*) instead of crashing Windows or lagging the laptop.

---

## 7. Data Flow Rules

1. **Every user request** enters through the Core Engine → checks active mode & permissions → attaches Personality Core context → routes to allowed modules.
2. **No module bypasses the Permission Gate.** For example, a plugin cannot silently call PC Control, read Memory, or access the microphone.
3. **Every PC action** pauses for explicit user approval between `REPORT` and `EXECUTE`.
4. **Every external/cloud call** (if ever enabled by the user) must carry a visible badge showing *what* is sent and *which* provider receives it.
5. **Independent failures stay isolated.** If a voice pack or plugin fails to load, SAM disables that module, logs a privacy-safe error, notifies the user, and keeps running.

---

## 8. Architecture Open Questions

See full list in [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md#9-open-questions-require-user-decision-beforeduring-early-versions). Key architecture decisions still open:
- `OQ-03` Local AI model runtime: V6 runs `llama.cpp` itself or uses any OpenAI-compatible server on this computer. The default model is still to be confirmed by measurements.
- `OQ-05` Desktop UI framework (`PySide6`, `Tauri`, `CustomTkinter`, local web UI)
- `OQ-06` / `OQ-07` Voice profile packaging format (V4 uses faster-whisper and Kokoro behind replaceable interfaces)
- `OQ-08` Avatar rendering technology: decided in V8, a Windows layered window with GDI+ (see [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md#technology-decision-oq-08))
- `OQ-09` Database & encryption key architecture
- `OQ-11` Plugin sandboxing / subprocess isolation model
- `OQ-10` Concrete RAM/CPU/VRAM threshold numbers (to be benchmarked starting in V1)
