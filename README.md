# SAM — Personal AI Companion

> **Status:** Prompt 01 — Foundation & Master Blueprint (Documentation Only)
> **Application Code:** Not started yet (V1 implementation awaits user approval)
> **GitHub Status:** Connected to `https://github.com/vedanshsinghyadav/SAM.git` (verified empty prior to initial docs upload; no application code yet)

---

## What is SAM?

**SAM** is a fresh, ground-up Windows desktop AI companion designed to be:

- **Personal and emotionally expressive:** Warm, affectionate, playful, curious, mature, and honest — communicating naturally in English, Hindi, and Hinglish while remaining transparent that she is an AI, not a human.
- **Private and local-first:** Runs locally on your PC wherever possible, works free by default with no mandatory paid APIs, encrypts sensitive local data, and never spies on your camera, microphone, or files.
- **Modular and easy to manage:** Separated into clear modules (personality, voice, avatar, memory, AI models, PC control, plugins, and more) so you can configure, enable, disable, back up, and update compatible parts without editing core source code.
- **Resource-aware:** Built specifically to respect laptop RAM, VRAM, CPU, battery, and thermals on an ASUS ROG Strix G16 (never assuming all 16 GB RAM or 8 GB VRAM is free).
- **Safe and user-controlled:** Every PC control action follows the mandatory safety chain: **SCAN → REPORT → APPROVE → EXECUTE → VERIFY**. SAM can never grant herself extra permissions.
- **Built to last across 100 versions (V1–V100):** Every release must pass strict testing, security, privacy, and performance gates before it can be marked complete.

> **Important Honesty Note:** Installing and configuring an *already-developed compatible module* will not require editing the core app. However, creating a *brand-new capability* that does not exist yet still requires writing compatible code for that module or plugin.

---

## Project Location Note (Important)

- **Original intended location:** `C:\Users\vedan\SAM`
- **Status of `C:\Users\vedan\SAM`:** Already exists with 15 items (older Dec 9 local folder whose `origin` points to `sam.git`, commit `f979d05`, not present on the empty remote). Per project rules, it was **not touched, modified, deleted, or reused**.
- **Current approved workspace:** `C:\Users\vedan\Downloads\SAM` (confirmed by the user; connected to `https://github.com/vedanshsinghyadav/SAM.git`).
- **Permanent location decision:** Open for confirmation before initializing the fresh Git repository (see `OPEN QUESTIONS` in [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md)).

---

## Target Machine & Verified Environment Snapshot

Inspected on this machine before writing any documentation:

| Component | Verified Value | What It Means for SAM |
|---|---|---|
| **Operating System** | Microsoft Windows 11 Home Single Language (`10.0.26300`, 64-bit) | Primary target OS is Windows 11 desktop |
| **CPU** | Intel Core Ultra 9 275HX (24 cores / 24 logical processors) | Strong CPU headroom, but avoid burning battery at idle |
| **GPU** | NVIDIA GeForce RTX 5060 Laptop GPU — `8151 MiB` total VRAM (`7899 MiB` free during inspection), Driver `591.91` | Supports modest local AI/voice workloads if shared carefully |
| **RAM** | `15.38 GB` total visible — **`2.62 GB` free during inspection** | Critical constraint: SAM must stay lightweight at idle |
| **Storage (`C:`)** | `367.33 GB` free / `556.75 GB` used (~1 TB SSD class) | Plenty of room for code, backups, and optional local models |
| **Baseline Python** | **Python 3.12.10** (`C:\Users\vedan\AppData\Local\Programs\Python\Python312\python.exe`), `pip 25.0.1` | Chosen by user for best Windows AI/audio package compatibility |
| **Other Python** | Python 3.14.8 (currently default for `py` launcher) | Do **not** accidentally create `.venv` with `py` alone; use `py -3.12` |
| **`python3` command** | Windows Store stub (not a real interpreter) | Always invoke `py -3.12` or `.\.venv\Scripts\python.exe` |
| **Git** | `2.56.1.windows.2` (`user.name` and `user.email` globally configured) | Ready for local version control once approved |
| **GitHub CLI (`gh`)** | Not installed | Optional; install if you want CLI-based PR/release automation |
| **Other Tools** | VS Code (`code`) and `node` installed; `ollama`, `uv`, `poetry`, `ruff`, `pytest` not installed globally | Dev tools (`pytest`, `ruff`, etc.) will be installed inside `.venv` in V1 |

*Note: Windows WMI reports GPU `AdapterRAM` as 4 GB due to a 32-bit reporting cap; `nvidia-smi` confirmed the real total VRAM is `8151 MiB` (~8 GB).*

---

## Documentation Map

Read these files in order if you are new to the project:

1. **[README.md](README.md)** — Quick overview, verified environment, and navigation (this file).
2. **[SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md)** — Complete vision, goals, absolute rules, hardware limits, V1 proposal, and all open questions.
3. **[ARCHITECTURE.md](ARCHITECTURE.md)** — Simple, modular architecture covering all 17 project areas, extension interfaces, and resource modes.
4. **[PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md)** — SAM's non-negotiable core identity, voice, modes, boundaries, and personality preservation rules.
5. **[SECURITY_POLICY.md](SECURITY_POLICY.md)** — Zero-trust local rules, `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`, encryption, permissions, and plugin safety.
6. **[PRIVACY_POLICY.md](PRIVACY_POLICY.md)** — Local-first data rules, consent, camera/mic rules, cloud transparency, and memory rights.
7. **[TESTING_STRATEGY.md](TESTING_STRATEGY.md)** — All 15 mandatory test and security gates required before any version release.
8. **[GITHUB_WORKFLOW.md](GITHUB_WORKFLOW.md)** — Fresh repository proposal, branching, commit/tag/release checklist, and rollback guide.
9. **[VERSION_ROADMAP.md](VERSION_ROADMAP.md)** — High-level plan for all 100 sequential versions (`V1` through `V100`).
10. **[CHANGELOG.md](CHANGELOG.md)** — Official release history (currently at Pre-V1 foundation).

---

## Current Status

- [x] Environment inspected (workspace, target folder, Python, Git, hardware, disk, RAM)
- [x] Directory conflict detected and safely avoided (`C:\Users\vedan\SAM` untouched)
- [x] Baseline Python confirmed (`3.12.10`)
- [x] Master Blueprint documentation created (10 files)
- [ ] User review and approval of open questions, final folder, fresh GitHub repo, and V1 scope
- [x] Fresh Git repository connected to `https://github.com/vedanshsinghyadav/SAM.git` (foundation docs commit staged/pending verification)
- [ ] V1 implementation (not started)
- [ ] Automated tests & security scans (not applicable yet — no code exists)

---

## Next Step

Review the open questions in [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md) and the proposed GitHub repository details in [GITHUB_WORKFLOW.md](GITHUB_WORKFLOW.md), then confirm approval to initialize the fresh Git repository and begin **V1**.
