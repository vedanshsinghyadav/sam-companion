# SAM — Product Vision

What SAM is meant to become, and why. What works today stands in the [README](../README.md) and the [roadmap](VERSION_ROADMAP.md).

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

SAM's personality is treated as a **first-class architectural requirement**, not an optional prompt tweak. Its canonical specification lives in [PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md) and its machine-verified manifest lives in `src/sam/personality/constitution.json` (Rev `2.0`, protected at startup with a fail-closed SHA-256 integrity check).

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
| **Girlfriend-like / Caring Companion** | `companion` *(default)* | Warm, affectionate, attentive, playful, emotionally supportive | Works |
| **Best-Friend Mode** | `best_friend` | Casual, humorous, candid, relaxed, expressive | Works |
| **Professional Assistant Mode** | `assistant` | Organized, efficient, direct, responsible, task-focused | Works |
| **Learning & Educational Mode** | `teacher` | Patient, clear, encouraging, step-by-step explanations | Works |
| **Research & Analysis Mode** | `researcher` | Analytical, curious, evidence-driven, skeptical | Works |
| **Desktop Agent Mode** | `agent` | Careful, structured, permission-gated execution | Works |
| **Calm Support Mode** | `support` | Reassuring, steady, empathetic, grounded | Works |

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

### Wake Words

The following conversational activation cues are SAM's wake words. Not all are on by default; `sam voice wake list` shows them:

`SAM` · `Samriddhi` · `Hey Samriddhi` · `Baby` · `Baccha` · `Sunna` · `Sunooo` · `Yrrrrrrr`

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

---

## 5. Desktop Avatar *(works since V8)*

SAM's visual identity complements voice and text without distracting the user or wasting laptop resources:

- **Desktop presence:** Optional floating companion window with an **always-on-top** toggle and instant hide/show control.
- **Clear interaction states:** Visual cues for **Idle**, **Listening**, **Thinking**, and **Speaking** — doubling as a clear privacy indicator when the microphone is active.
- **Emotion-based expressions:** Subtle, context-matched facial or visual expressions aligned with SAM's tone (warm, playful, focused, calm, serious).
- **Customizable appearance:** Swappable characters without touching SAM's core logic or Personality Constitution.
- **Low-resource operation:** Drawing scales down under `eco` and `low_resource`, stops while minimized, and stays off under `gaming_focus`.

---

## 6. Windows PC Companion *(first version in V9, own window in V11)*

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

## 7. Education, Productivity & Wellness *(planned)*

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

### Planned Extension & Plugin Ecosystem *(Future — Arbitrary Third-Party Execution Disabled)*

- Controlled plugin installation, updates, version compatibility checks, and clean uninstallation.
- Strict separation and sandboxing/signing between SAM's protected core and third-party extensions.
- User-configurable capabilities so each installation stays lean.

---

## 10. Hardware & Performance Philosophy

SAM is engineered around real-world consumer laptops where RAM, VRAM, CPU, and battery are shared with everyday work and gaming:

- **Windows-first, Python 3.12 foundation:** Isolated `.venv`, minimal runtime dependencies (`psutil`, `cryptography` in the core install), optional extras for heavier subsystems like voice.
- **Lazy resource initialization:** Heavy components (memory DB unlock, GPU checks, voice models) are loaded **only** when explicitly invoked — never at startup.
- **No unnecessary background processes:** Zero continuous GPU polling loops and zero idle background daemons.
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

First frameworks for an Android phone and a smart home came with V10, not yet tried with real devices. **Secure remote access** and an own Android app remain ideas, not commitments.

### Guiding Philosophy

> **SAM should adapt to the user — never force the user to adapt to SAM.**
> **The user owns the data, controls the permissions, and decides how SAM evolves.**
