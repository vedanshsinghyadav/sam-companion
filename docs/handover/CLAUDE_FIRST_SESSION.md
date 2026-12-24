# Claude — First-Session Onboarding Checklist

> **Start here in READ-ONLY mode.** Do **NOT** modify code, install packages, create commits, or begin V4 implementation until the user approves your V4 plan.  
> **NEVER access `C:\Users\vedan\SAM`.**

---

## 1. Read Core Context (in order)

1. [CLAUDE_MASTER_HANDOFF.md](CLAUDE_MASTER_HANDOFF.md)
2. [PROJECT_STATUS.md](PROJECT_STATUS.md)
3. [ARCHITECTURE_REFERENCE.md](ARCHITECTURE_REFERENCE.md)
4. [SECURITY_AND_PRIVACY_RULES.md](SECURITY_AND_PRIVACY_RULES.md)
5. [DEVELOPMENT_PROTOCOL.md](DEVELOPMENT_PROTOCOL.md)
6. [FUTURE_ROADMAP.md](FUTURE_ROADMAP.md)
7. Existing repo docs: [README.md](../../README.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [VERSION_ROADMAP.md](../VERSION_ROADMAP.md), [V3_MEMORY_DESIGN.md](../V3_MEMORY_DESIGN.md), [V003_RELEASE_REPORT.md](../releases/V003_RELEASE_REPORT.md).

## 2. Verify Live Repository State (Read-Only)

Run in `C:\Users\vedan\Projects\SAM` (using `.\.venv\Scripts\python.exe` or `py -3.12`):
- Confirm branch (`main`), `HEAD` (`e7fb27a40b5caf56d9a7f9821216819b90bbdfc6`), tags (`v0.1.0`, `v0.2.0`, `v0.3.0`), and `git status`.
- Note whether these `docs/handover/` files are still untracked or have been committed by the user.
- Inspect `src/sam/core/`, `src/sam/memory/`, `src/sam/cli/memory_cli.py`, and `tests/` to build your own mental model.
- Check whether `Ollama` or any local AI runtime is installed only if requested by the user (do not install anything automatically).

## 3. Identify Gaps & Reconcile Docs

- Specifically compare [VERSION_ROADMAP.md](../VERSION_ROADMAP.md) (`V4` resource/network policy, `V5` config backup) with [FUTURE_ROADMAP.md](FUTURE_ROADMAP.md) (`V4` local AI/Ollama, `V5` voice, `V6` advanced memory) and ask the user which numbering they want to lock in for V4.
- Note any outdated references in older docs (e.g., `ARCHITECTURE.md` line 4 still references M1–M7b status).

## 4. Deliver Your First-Session Output & STOP

Produce a concise, **read-only V4 architecture assessment and implementation plan** covering:
- Proposed V4 scope, exclusions, and dependencies.
- How V4 integrates cleanly with `SamApp`, `ModuleRegistry`, `ConfigManager`, `PersonalityLoader`, and `MemoryManager`.
- Resource/VRAM budget on the RTX 5060 (8 GB) / 16 GB RAM system.
- Security, privacy, offline/cloud-consent, and testing plan.

**STOP and wait for explicit user approval before writing any V4 code.**
