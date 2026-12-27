# SAM — 100-Version Roadmap (`V1`–`V100`)

> **Important Note:** This is a **living strategic roadmap**, not a promise that every distant detail is locked in today. Only **V1** has a concrete proposed scope (pending your approval). Technical choices for later eras (AI runtime, UI, STT/TTS, avatar, database, plugin sandbox) remain marked as `OPEN QUESTIONS` in [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md) until we reach those milestones and benchmark them on your ROG Strix G16.

---

## Roadmap Philosophy

- **Small, reliable steps:** Each version adds focused value, passes all applicable gates in [TESTING_STRATEGY.md](TESTING_STRATEGY.md), and gets its own tag, release report, and rollback instructions.
- **No silent personality loss:** Every era runs personality checks against [PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md).
- **Resource discipline first:** Keep SAM lightweight at every step before stacking heavier AI/voice/avatar features.

---

## High-Level Eras (`V1`–`V100`)

| Era | Versions | Theme | Core Outcome | Key Open Decisions Needed |
|---|---|---|---|---|
| **1. Core & Memory Foundation** | `V1`–`V5` (`v0.1.0`–`v0.5.0`) | Trustworthy Skeleton & Memory | Separated repo, Python 3.12 env, config+atomic writes, core lifecycle, registry (`V2`), **encrypted local Memory Foundation (`V3`)**, resource/network policy engine (`V4`), full config backup/restore & baseline hardening (`V5`) | `OQ-01`, `OQ-02`, `OQ-09`, `OQ-10`, `OQ-12` |
| **2. First Desktop UI & Modes** | `V6`–`V10` (`v0.6.0`–`v1.0.0`) | Clean Local Window | Lightweight dashboard, mode switcher (`personality_mode` / `resource_mode` / `network_mode`), module toggles, permissions viewer, resource/thermal display, Gaming/Focus Mode | `OQ-05` |
| **3. Memory UI & Deep Context** | `V11`–`V15` (`v1.1.0`–`v1.5.0`) | Rich Memory UX | Dashboard memory viewer/editor/exporter, relation graph UI, optional neural embedding adapter exploration, memory consent & retention controls | `OQ-09`, `OQ-12` |
| **4. AI Brain & Personality Integration** | `V16`–`V25` (`v1.6.0`–`v2.5.0`) | Real Conversations | Pluggable local AI model adapter, Hindi/English/Hinglish tuning, streaming responses, personality + prompt-injection regression suite, optional opt-in cloud adapter (if approved) | `OQ-03`, `OQ-04`, `OQ-15` |
| **5. Voice Engine & Profiles** | `V26`–`V35` (`v2.6.0`–`v3.5.0`) | Hearing & Speaking | Consent-gated mic indicator, local STT, natural feminine TTS, dashboard voice switcher, speed/pitch/expression controls, importable compatible voice profiles | `OQ-06`, `OQ-07` |
| **6. Avatar & Expressive Presence** | `V36`–`V45` (`v3.6.0`–`v4.5.0`) | Visual Companion | Modular avatar loader, appearance packs, mood/lip-sync hooks, Eco/Gaming zero-GPU fallback | `OQ-08` |
| **7. Safe PC Control** | `V46`–`V55` (`v4.6.0`–`v5.5.0`) | Assisted Actions | Full hash-bound single-use `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` engine, allowlisted read-only scans, reversible file/app actions, audit log viewer | Security sign-off |
| **8. Research & Browser Integration** | `V56`–`V65` (`v5.6.0`–`v6.5.0`) | Smart Exploration | `ResearchProvider` (citations) & `BrowserProvider` (consent-gated), local doc Q&A, `network_mode = offline` hard switch | Network policy review |
| **9. Plugin Ecosystem & Safe Updates** | `V66`–`V75` (`v6.6.0`–`v7.5.0`) | Easy Expansion | Versioned plugin manifest, isolated plugin host, install/uninstall/enable/disable from dashboard, independent compatible module updates, rollback engine | `OQ-11` |
| **10. Intelligence, Personalization & Polish** | `V76`–`V90` (`v7.6.0`–`v9.0.0`) | Deep Companion Quality | Adaptive routines (opt-in), study/teacher tools, coding/productivity workflows, deeper Hinglish emotional nuance, thermal/battery tuning | Benchmarks & feedback |
| **11. Hardening, Reliability & V100 Milestone** | `V91`–`V100` (`v9.1.0`–`v10.0.0`) | Long-Term Stability | Full security & privacy audits, disaster-recovery drills, long-run memory/leak tests, accessibility, complete user handbook, **V100 Milestone Release** | Full 15-gate audit |

---

## Detailed Breakdown of Era 1 (`V1`–`V5`) — Starting Point

| Version | Focus | Status |
|---|---|---|
| **Pre-V1 (Blueprint)** | Environment inspection + 10 Master Blueprint docs | **Complete** |
| **Pre-V1 (Audit)** | Read-only documentation audit & pre-development checks | **Complete** |
| **Pre-V1 (Finalization)** | Doc finalization, `.gitignore` narrowing, `.gitattributes`, `V1`–`V100` SemVer lock, public `sam-companion` setup | **Complete** |
| **V1 (`v0.1.0`)** | Separated repo, Python 3.12 `.venv`, minimal config + Windows atomic write + backup-before-write, core lifecycle + discovery & **minimal** module registry, read-only Personality Constitution Rev `2.0` loader (7 modes + SHA-256 check), read-only lazy resource monitor, redacted rotating logger, diagnostic CLI (`version`/`--version` + 8 commands), baseline tests/scans | **Released (`v0.1.0`, `51/51` tests pass)** |
| **V2 (`v0.2.0`)** | **Expanded** module registry (dependency graph, SemVer bounds, cycle/missing detection, deterministic init/reverse shutdown, fault isolation, recovery hints, `modules --graph` CLI) + V1 backward compatibility | **Released (`v0.2.0`, `a13b2ec`, `67/67` tests pass)** |
| **V3 (`v0.3.0`)** | **Encrypted Memory Foundation** (SQLite + encrypted vector index, `AES-256-GCM`, DPAPI + `HKDF` subkeys, crash-safe rotation, two-phase delete, generation-locked authenticated backups, consent/incognito, `sam memory` CLI) | **Released**; recovery and privacy fixes in `v0.3.1` |
| **V4 (`v0.4.0`)** | **Voice input & output foundation** (moved here from Era 5): push-to-talk microphone, offline Hindi/English recognition, stoppable speech, see [V4_VOICE_DESIGN.md](V4_VOICE_DESIGN.md) | **Released** (2026-12-25) |
| **Not scheduled** (was V4) | Resource & network policy engine (`normal` / `eco` / `low_resource` / `gaming_focus` + `offline` / `online_approved`) + battery/thermal checks | Planned |
| **V5 (`v0.5.0`)** | **Wake word & voice activation** (offline phrases, standby, mute, activation states), see [V5_WAKE_WORD_DESIGN.md](V5_WAKE_WORD_DESIGN.md) | **Released** (2026-12-25) |
| **V6 (`v0.6.0`)** | **Conversation engine** (moved here from Era 4): local AI model, context, follow-ups, interruptions, memory with consent, see [V6_CONVERSATION_DESIGN.md](V6_CONVERSATION_DESIGN.md) | **Released** (2026-12-25) |
| **V7 (`v0.7.0`)** | **Emotional intelligence & adaptive personality** (moved here from Era 10): signs of feelings, fitting answers and voice pace, modes, preferences with consent, see [V7_EMOTIONAL_DESIGN.md](V7_EMOTIONAL_DESIGN.md) | **Released** (2026-12-25) |
| **V8 (`v0.8.0`)** | **Lightweight 2D avatar** (moved here from Era 6): figure on the desktop with expressions, states, lip-sync, and own characters, see [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md) | **Released** (2026-12-25) |
| **V9 (`v0.9.0`)** | **PC intelligence & automation** (moved here from Eras 7 and 8): permission gate, apps, files, documents, browser, projects, commands, workflows, see [V9_PC_AUTOMATION_DESIGN.md](V9_PC_AUTOMATION_DESIGN.md) | **Released** (2026-12-25) |
| **V10 (`v1.0.0`)** | **Vision, awareness & connected devices** (moved here from Eras 7 and 8): one look at a window, picture, or document, text recognition, errors, camera, frameworks for a phone and a smart home, see [V10_VISION_DESIGN.md](V10_VISION_DESIGN.md) | **Released** (2026-12-25) |
| **V11 (`v1.1.0`)** | **Performance, Control Center & Windows app** (moved here from Eras 2, 3, and 9): less memory, model manager, one settings engine, a window for everything, desktop icon, updates with a way back, see [V11_CONTROL_CENTER_DESIGN.md](V11_CONTROL_CENTER_DESIGN.md) | **Complete**, not released |
| **Not scheduled** (was V5) | Full configuration backup/restore manager (multi-snapshot, diff, one-command rollback) + Era 1 hardening & `OQ-10` baseline lock | Planned |

---

## Official Version Numbering (`OQ-16` — Decided)

Sequential roadmap versions map cleanly to SemVer using **`V{N}` = `v{N // 10}.{N % 10}.0`**:

- `V1` = `v0.1.0`
- `V2` = `v0.2.0`
- `V3`–`V9` = `v0.3.0`–`v0.9.0`
- `V10` = `v1.0.0`
- `V11`–`V99` = `v1.1.0`–`v9.9.0`
- `V100` = `v10.0.0`
