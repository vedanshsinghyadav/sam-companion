# SAM — Personal AI Companion

> **Status:** Prompt 04 — Migrated & Ready for Initial Public Push (No application code written yet)
> **Application Code:** Not started (V1 `v0.1.0` awaits user approval)
> **Public GitHub Repo:** `https://github.com/vedanshsinghyadav/sam-companion.git` *(created PUBLIC & empty; `origin` separated; push awaits approval)*

---

## What is SAM?

**SAM** is a fresh, ground-up Windows desktop AI companion designed to be:

- **Personal and emotionally expressive:** Warm, affectionate, playful, curious, mature, and honest — communicating naturally in English, Hindi, and Hinglish while remaining transparent that she is an AI, not a human.
- **Private and local-first:** Runs locally on your PC wherever possible, works free by default with no mandatory paid APIs, encrypts sensitive local data, and never spies on your camera, microphone, or files.
- **Modular and easy to manage:** Separated into clear modules (personality, voice, avatar, memory, AI models, PC control, plugins, and more) so you can configure, enable, disable, back up, and update compatible parts without editing core source code.
- **Resource-aware:** Built specifically to respect laptop RAM, VRAM, CPU, battery, and thermals on an ASUS ROG Strix G16 (never assuming all 16 GB RAM or 8 GB VRAM is free).
- **Safe and user-controlled:** Every PC control action follows the mandatory safety chain: **SCAN → REPORT → APPROVE → EXECUTE → VERIFY**. SAM can never grant herself extra permissions.
- **Built to last across 100 versions (`V1`–`V100` / `v0.1.0`–`v10.0.0`):** Every release must pass strict testing, security, privacy, and performance gates before it can be marked complete.

> **Important Honesty Note:** Installing and configuring an *already-developed compatible module* will not require editing the core app. However, creating a *brand-new capability* that does not exist yet still requires writing compatible code for that module or plugin.

---

## Project Location Status

- **Old repository (strictly protected):** `<USER_HOME>\SAM` (`15` items, HEAD `f979d05`, remote `https://github.com/vedanshsinghyadav/sam.git`). **Never touched, modified, deleted, renamed, or reused.**
- **Backup workspace:** `<USER_HOME>\Downloads\SAM` (preserved intact after verified SHA-256 copy).
- **Permanent workspace (`OQ-01` — Done):** `<USER_HOME>\Projects\SAM` (copied with `.git/`, verified `51/51` files, `0` SHA-256 mismatches).

---

## Target Machine & Verified Environment Snapshot

Inspected on this machine before writing any code:

| Component | Verified Value | What It Means for SAM |
|---|---|---|
| **Operating System** | Microsoft Windows 11 Home Single Language (`10.0.26300`, 64-bit) | Primary target OS is Windows 11 desktop |
| **CPU** | Intel Core Ultra 9 275HX (24 cores / 24 logical processors) | Strong CPU headroom, but avoid burning battery at idle |
| **GPU** | NVIDIA GeForce RTX 5060 Laptop GPU — `8151 MiB` total VRAM (`7899 MiB` free during inspection), Driver `591.91` | Supports modest local AI/voice workloads if polled lazily and shared carefully |
| **RAM** | `15.38 GB` total visible — **`2.62 GB` free during inspection** | Critical constraint: SAM must stay lightweight at idle |
| **Storage (`C:`)** | `367.33 GB` free / `556.75 GB` used (~1 TB SSD class) | Plenty of room for code, backups, and optional local models |
| **Baseline Python** | **Python 3.12.10** (`<USER_HOME>\AppData\Local\Programs\Python\Python312\python.exe`), `pip 25.0.1` | Official project baseline for best Windows AI/audio compatibility |
| **Other Python** | Python 3.14.8 (currently default for `py` launcher) | Never run bare `py` for `.venv`; always use **`py -3.12`** |
| **`python3` command** | Windows Store stub (not a real interpreter) | Do not use `python3` in scripts or commands |
| **Git** | `2.56.1.windows.2` (`user.name` and `user.email` globally configured) | Ready for clean `sam-companion` remote separation |
| **GitHub CLI (`gh`)** | Not installed | Create `sam-companion` manually on GitHub web UI |
| **Secret Scanners** | `gitleaks`, `detect-secrets`, `trufflehog` not installed | Install `detect-secrets` in `.venv` during V1 (or optional `gitleaks` binary) |
| **Other Dev Tools** | VS Code (`code`) and `node` installed; `ollama`, `uv`, `poetry`, `ruff`, `pytest`, `bandit`, `pip-audit` not installed globally | V1 uses plain `py -3.12 -m venv .venv` + `pip` — no `uv`/`poetry` required |

*Note: Windows WMI reports GPU `AdapterRAM` as 4 GB due to a 32-bit reporting cap; `nvidia-smi` confirmed the real total VRAM is `8151 MiB` (~8 GB).*

---

## Beginner-Friendly Python 3.12 Setup (For When V1 Begins)

*(Not run yet — reference commands for V1 only!)*

```powershell
# 1. Confirm Python 3.12 (never bare `py` or `python3`)
py -3.12 --version

# 2. Create the project virtual environment inside the approved folder
py -3.12 -m venv .venv

# 3. Activate the environment in PowerShell
.\.venv\Scripts\Activate.ps1

# 4. Run Python explicitly inside .venv (always safe even without activation)
.\.venv\Scripts\python.exe --version
```

SAM uses plain standard **`venv` + `pip`** so beginners do not need extra package managers like `uv` or `poetry`.

---

## Documentation Map

1. **[README.md](README.md)** — Project overview, verified environment, beginner Python 3.12 setup, and navigation.
2. **[SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md)** — Vision, absolute rules, hardware limits, V1 (`v0.1.0`) plan, and synced open questions (`OQ-01`–`OQ-16`).
3. **[ARCHITECTURE.md](ARCHITECTURE.md)** — All 17 modular areas, extension interfaces (including `ResearchProvider` & `BrowserProvider`), separated modes (`personality_mode` / `resource_mode` / `network_mode`), Windows atomic writes, and lazy GPU polling.
4. **[PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md)** — SAM's Rev `2.0` core identity, 10 pillars, 7 personality modes, emotional intelligence, voice direction & cloning consent, boundaries, integrity checksum, and prompt-injection resistance.
5. **[SECURITY_POLICY.md](SECURITY_POLICY.md)** — Zero-trust local rules, hash-bound/single-use `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`, `127.0.0.1` loopback binding, secret-exposure incident response, and plugin safety.
6. **[PRIVACY_POLICY.md](PRIVACY_POLICY.md)** — Local-first data rules, "no secrets in `config/`", SSD crypto-shredding limitation, consent, and memory rights.
7. **[TESTING_STRATEGY.md](TESTING_STRATEGY.md)** — All 15 mandatory test & security gates, `detect-secrets` vs. `gitleaks` note, and rollback drill requirement.
8. **[GITHUB_WORKFLOW.md](GITHUB_WORKFLOW.md)** — Fresh **Public** `sam-companion` repository setup, public security checklist, `V1`–`V100` ↔ SemVer rules, and rollback guide.
9. **[VERSION_ROADMAP.md](VERSION_ROADMAP.md)** — Official `V1` (`v0.1.0`) through `V100` (`v10.0.0`) roadmap across 11 eras.
10. **[CHANGELOG.md](CHANGELOG.md)** — Official history covering Prompt 01, Prompt 02 audit, and Prompt 03 finalization.

---

## Current Status

- [x] Prompt 01 — Environment inspected & 10 foundation docs created
- [x] Prompt 02 — Read-only documentation audit completed & issues classified
- [x] Prompt 03 — Documentation corrections, narrowed `.gitignore`, `.gitattributes`, and `V1`–`V100` SemVer mapping finalized locally
- [x] Permanent workspace migrated to `<USER_HOME>\Projects\SAM` (`51/51` files SHA-256 verified; `<USER_HOME>\Downloads\SAM` kept as backup)
- [x] Empty **PUBLIC** GitHub repo `https://github.com/vedanshsinghyadav/sam-companion.git` created (no README, no `.gitignore`, no license)
- [x] Local `origin` separated from `SAM.git` to `https://github.com/vedanshsinghyadav/sam-companion.git` & public privacy cleanup completed
- [ ] User final approval to push `main` to `sam-companion.git`
- [ ] V1 (`v0.1.0`) `.venv`, code, tests, and security scans (not started)

---

## Next Step

1. Approve pushing `main` to **`https://github.com/vedanshsinghyadav/sam-companion.git`**.
2. Begin **Prompt 05 — SAM V1 (`v0.1.0`)** inside `<USER_HOME>\Projects\SAM`.
