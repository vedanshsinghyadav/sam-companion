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
| **1. Core Foundation** | `V1`–`V5` | Trustworthy Skeleton | Repo, Python 3.12 env, config+backups, core lifecycle, immutable personality loader, resource monitor, privacy-safe logs, CLI diagnostics, baseline benchmarks | `OQ-01`, `OQ-02`, `OQ-10`, `OQ-13`, `OQ-16` |
| **2. First Desktop UI & Modes** | `V6`–`V10` | Clean Local Window | Lightweight dashboard, mode switcher, module toggles, permissions viewer, resource/thermal display, Gaming/Focus Mode | `OQ-05` |
| **3. Encrypted Memory Foundation** | `V11`–`V15` | User-Owned Memory | Encrypted local storage, view/edit/delete/export UI, incognito chat, backup/restore snapshots, memory consent rules | `OQ-09`, `OQ-12` |
| **4. AI Brain & Personality Integration** | `V16`–`V25` | Real Conversations | Pluggable local AI model adapter, Hindi/English/Hinglish tuning, streaming responses, personality regression suite, optional opt-in cloud adapter (if approved) | `OQ-03`, `OQ-04`, `OQ-15` |
| **5. Voice Engine & Profiles** | `V26`–`V35` | Hearing & Speaking | Consent-gated mic indicator, local STT, natural feminine TTS, dashboard voice switcher, speed/pitch/expression controls, importable compatible voice profiles | `OQ-06`, `OQ-07` |
| **6. Avatar & Expressive Presence** | `V36`–`V45` | Visual Companion | Modular avatar loader, appearance packs, mood/lip-sync hooks, Eco/Gaming zero-GPU fallback | `OQ-08` |
| **7. Safe PC Control** | `V46`–`V55` | Assisted Actions | Full `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` engine, allowlisted read-only scans, reversible file/app actions, audit log viewer | Security sign-off |
| **8. Research & Browser Integration** | `V56`–`V65` | Smart Exploration | Consent-gated web research with citations, local doc Q&A, opt-in browser assistance, Offline Mode hard switch | Network policy review |
| **9. Plugin Ecosystem & Safe Updates** | `V66`–`V75` | Easy Expansion | Versioned plugin manifest, isolated plugin host, install/uninstall/enable/disable from dashboard, independent compatible module updates, rollback engine | `OQ-11` |
| **10. Intelligence, Personalization & Polish** | `V76`–`V90` | Deep Companion Quality | Adaptive routines (opt-in), study/teacher tools, coding/productivity workflows, deeper Hinglish emotional nuance, thermal/battery tuning | Benchmarks & feedback |
| **11. Hardening, Reliability & V100 Milestone** | `V91`–`V100` | Long-Term Stability | Full security & privacy audits, disaster-recovery drills, long-run memory/leak tests, accessibility, complete user handbook, **V100 Milestone Release** | Full 15-gate audit |

---

## Detailed Breakdown of Era 1 (`V1`–`V5`) — Starting Point

| Version | Focus | Status |
|---|---|---|
| **Pre-V1 (Prompt 01)** | Environment inspection + 10 Master Blueprint docs | **In Progress (Docs Created)** |
| **V1** | Fresh repo, Python 3.12 `.venv`, config validator + backup-before-write, core engine lifecycle, read-only Personality Constitution loader, read-only resource monitor, redacted rotating logger, basic CLI diagnostic shell, first real test/security gate report | Proposed — awaiting approval |
| **V2** | Module registry & dependency checks (enable/disable modules from config), improved error recovery & fault-injection tests | Planned |
| **V3** | Resource policy engine (`Normal` / `Eco` / `Low-Resource` / `Gaming` / `Offline` mode transitions) + battery/thermal checks | Planned |
| **V4** | Configuration backup/restore manager (snapshot, diff, one-command rollback) + automated secret/config fuzz tests | Planned |
| **V5** | Era 1 hardening, complete beginner setup guide, baseline performance report locked into `OQ-10` thresholds | Planned |

---

## Note on Version Numbering (`OQ-16`)

To stay compatible with both the **100-version plan (`V1`–`V100`)** and standard Python/Git conventions (`SemVer`), we recommend pairing them — for example:
- `V1` = `v0.1.0`
- `V10` = `v1.0.0` (first desktop UI milestone)
- *(or `v0.1.0` through `v10.0.0` — exact mapping to be confirmed under `OQ-16` before tagging V1).*
