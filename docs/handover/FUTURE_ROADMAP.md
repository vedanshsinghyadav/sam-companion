# SAM — Future Roadmap (`V4+` — Proposed, NOT Implemented)

> **Status Warning:** Nothing described in this file is implemented yet. Only `V1 (v0.1.0)`, `V2 (v0.2.0)`, and `V3 (v0.3.0)` are implemented and released.

> **Roadmap Reconciliation Note for Claude:** During V3 M1, [VERSION_ROADMAP.md](../VERSION_ROADMAP.md) shifted the earlier resource/network policy engine to `V4` and config backup manager to `V5`. The proposed product direction below places local AI integration at `V4`, voice at `V5`, and advanced memory intelligence at `V6`. **Claude must reconcile this numbering with the user during V4 planning before coding.**

---

## Candidate `V4` — Intelligence & Local AI Integration *(Proposed)*
- Ollama / local LLM integration behind a clean provider abstraction.
- Resource-aware inference respecting the 8 GB RTX 5060 VRAM / 16 GB RAM budget and lazy GPU loading.
- Offline-first default; explicit, user-approved cloud fallback only.
- Model lifecycle management, timeouts, cancellation, and safe failure handling.
- Personality constitution injection (`src/sam/personality/constitution.json`) enforcing honest, non-sycophantic companion responses.

## Candidate `V5` — Natural Voice Interaction *(Proposed)*
- Offline Hinglish speech-to-text (STT).
- Wake-word concepts: `SAM`, `Samriddhi`, `Hey Samriddhi`, `Baby`, `baccha`, `sunna`, `sunooo`, `yrrrrrrr`.
- Voice identity restrictions and microphone privacy guarantees (no covert listening, visible active indicator).
- Barge-in / natural interruption handling.
- Natural Indian conversational text-to-speech (TTS).

## Candidate `V6` — Advanced Memory Intelligence *(Proposed)*
- Consent-driven memory capture (never silent permanent logging).
- Memory summarization and optional neural embedding provider replacing/complementing `hashed_ngram_v1`.
- Contextual retrieval, relevance ranking, and decay policies.
- Richer user memory inspection, editing, and forgetting controls.

## Later Roadmap Horizons *(Proposed)*
- Avatar and expressive emotion states.
- Permission-gated PC control, file, and application management (`SCAN → REPORT → APPROVE → EXECUTE → VERIFY`).
- Browser and Office automation.
- Signed/sandboxed plugin ecosystem (third-party code execution remains disabled until then).
- Android companion and smart-home integration.
- Education, wellness, and productivity ecosystems.
