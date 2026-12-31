# SAM — Privacy Policy (Local-First Data Contract)

> **Status:** Foundational Privacy Promise (applies from V1 onward)
> **In One Sentence:** Your conversations, memories, voice, settings, and files belong strictly to **you** — they stay on your computer by default and are never silently collected or uploaded.

---

## 1. Local-First & Free-by-Default Promise

- **No mandatory account or cloud subscription.**
- **No hidden analytics, telemetry, crash auto-upload, or tracking pixels.**
- **No selling, sharing, or training external models on your personal data.**
- **No uploading private user data to GitHub** — ever.
- Core features (startup, configuration, personality core, local memory management, resource monitoring, and offline local AI when installed) run on your Windows 11 PC without needing internet access.

---

## 2. What Data Exists & Where It Lives

| Data Type | Storage Location | Encrypted? | Leaves Your PC? |
|---|---|---|---|
| **Core settings & module toggles** | `config/` (non-secret defaults tracked; local overrides gitignored) | **No secrets allowed in `config/`** (API keys go in OS Credential Manager / DPAPI) | Never |
| **Conversations & personal memories** | `data/memory/` *(gitignored)* | **Yes (mandatory)** | Only if you explicitly enable & confirm a cloud AI request |
| **Voice profiles (imported / cloned)** | `data/voice_profiles/` *(gitignored)* | Sensitive metadata protected | Never *(cloned voice requires voice owner's explicit, informed permission)* |
| **Voice recordings (if you opt in to save)** | Off by default — never recorded covertly | If saved, **Yes** | Never without explicit opt-in |
| **Avatar assets** | `data/avatars/` *(gitignored)* | No (visual assets) | Never |
| **Diagnostic & audit logs** | `logs/` *(gitignored)* | Redacted by default | Never |
| **Backups** | `backups/` *(gitignored)* | **Yes** when containing memories/secrets | Only if *you* manually copy them |
| **API keys (optional cloud only)** | OS credential store / untracked local secret store | **Yes** | Sent only as auth header to the provider you chose |

---

## 3. Your Memory Rights (Full User Control)

Whenever the Memory module is active (moved to **`V3 / v0.3.0`** — see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md) and [VERSION_ROADMAP.md](VERSION_ROADMAP.md)), SAM must give you easy controls to:

1. **View** every memory stored about you in plain language (including why it was saved and when).
2. **Edit** or correct any memory.
3. **Delete** individual memories, topics, or **wipe all memory** completely (with clear confirmation).
4. **Export** your memories into a readable, user-owned format (e.g., JSON/Markdown) and choose whether the export is encrypted.
5. **Pause / Incognito Chat** so sensitive conversations are never saved to long-term memory.
6. **Consent Before Saving Sensitive Facts** (such as health, finances, private relationships, or passwords — passwords must never be saved to memory at all).

### Honest Note on SSD Deletion, Backups & Crypto-Shredding
On modern SSDs/NVMe drives (like the target 1 TB laptop SSD), **wear-leveling** means normal file deletion does not guarantee raw flash blocks are immediately overwritten.
- `sam memory wipe` deletes the live DPAPI `key.envelope`, live DBs, and `-wal`/`-shm` sidecars — rendering **live** ciphertext unreadable, **but NOT invalidating independently passphrase-wrapped backups** under `backups/memory/`.
- `sam memory wipe --include-backups` also removes all SAM-managed snapshots and their wrapped backup keys in `backups/memory/` (cannot track external copies manually moved by the user).
- Before an update of the program SAM copies your settings and the encrypted memory to `backups/before_update/` and keeps the last three copies. Both forms of the wipe remove the memory in them. A **single** note that you delete stays in these encrypted copies until they are replaced or wiped.
- Physical SSD erasure is **never** promised.

---

## 4. Camera, Microphone & Screen Privacy

- **Off by default.**
- **Zero covert recording.**
- **Clear visual indicator** whenever the microphone or camera is actively listening/watching.
- **V4 push-to-talk:** The microphone opens only during `sam voice listen`, after you press Enter. Audio stays in RAM and is dropped after recognition, and the text is never logged or added to memory (see [V4_VOICE_DESIGN.md](V4_VOICE_DESIGN.md#privacy)).
- **V5 wake word:** Off until you run `sam voice wake on`. While `sam voice standby` runs, the microphone is open and live sound is checked for the wake phrases only. At most 3 seconds are held in RAM. Mute and quit close the microphone, and SAM never opens it again by herself (see [V5_WAKE_WORD_DESIGN.md](V5_WAKE_WORD_DESIGN.md#privacy)).
- **V6 conversation:** After an answer the microphone opens again for 8 seconds for a follow-up. While SAM speaks it stays open so that you can interrupt her; the screen says so, and `conversation.barge_in: "off"` turns it off. Conversations are kept in RAM only and answered by a model on this computer. A note enters encrypted memory only after your yes (see [V6_CONVERSATION_DESIGN.md](V6_CONVERSATION_DESIGN.md#privacy-and-safety)).
- **V7 moods:** SAM guesses from your words how a message sounds. The guess stays in RAM for a few messages and is never saved, logged, or sent. `sam companion set notice_feelings off` turns it off. A note about a mood is saved only if you ask for it and confirm it (see [V7_EMOTIONAL_DESIGN.md](V7_EMOTIONAL_DESIGN.md#memory)).
- **V8 avatar:** The figure on the desktop is off until you turn it on. It records nothing, opens no connection, and never reads your screen or keyboard. A small sign on it shows whenever the microphone is open (see [V8_AVATAR_DESIGN.md](V8_AVATAR_DESIGN.md#privacy-and-safety)).
- **V9 PC control:** Off until you turn it on, then limited to the areas, folders, apps, and websites you allow. The log in `data/pc/` holds file paths, app names, and page addresses, but no contents. It also keeps the old version of files that SAM changed. Nothing is uploaded, except what you send to a website yourself with a yes. While SAM's browser window is open, Microsoft Edge can contact Microsoft (see [V9_PC_AUTOMATION_DESIGN.md](V9_PC_AUTOMATION_DESIGN.md#protection)).
- **V10 vision:** Off until you turn it on. SAM looks once when you ask, and shows it. The picture and its text stay in RAM for five minutes, are never saved or logged, and never leave the computer. Paired phones and allowed smart-home devices are listed in your config, and the access key of your smart home is encrypted by Windows. SAM talks to them only in your own network (see [V10_VISION_DESIGN.md](V10_VISION_DESIGN.md#6-protection)).
- **V11 window:** The microphone stays closed until you press Start listening, or choose that SAM listens as soon as she opens. The icon by the clock has a yellow dot while the microphone is on or SAM looks at something, because the window can be closed. Checking for updates is the only connection the window makes, only when you press the button; GitHub then sees your internet address. A report about problems stays on the computer and leaves out notes, conversations, and folder names (see [V11_CONTROL_CENTER_DESIGN.md](V11_CONTROL_CENTER_DESIGN.md#6-the-window)).
- **Instant stop button / hotkey** plus automatic release when switching to Gaming/Focus Mode or closing SAM.
- **No silent screenshots or keylogging.** Screen inspection only happens if you explicitly trigger it and approve it through the safety gate.

---

## 5. Transparent Cloud Usage & Data Routing

SAM is free and offline-first by default. If you later *choose* to enable an online feature (Research, Browser integration, Update check, or an optional Cloud AI provider):

- You must **explicitly opt in** for that feature.
- SAM clearly labels **LOCAL** vs. **CLOUD** responses so you always know where a message went.
- Before sending personal memory or files to a cloud provider, SAM tells you *what* will be sent and *to whom*.
- Switching to **`network_mode = offline`** instantly cuts all outbound requests from SAM.

*(Whether any optional cloud AI adapter is allowed at all in early versions is tracked as **`OQ-04`** in [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md).)*

---

## 6. Privacy in Logs & GitHub Releases

- Default logs record **operational facts** (e.g., `module voice disabled`, `RAM low: 1.8 GB free`), **never** message contents, voice transcripts, API keys, or personal memories.
- Automated `.gitignore` rules plus secret scanning prevent accidental commits of:
  - `data/`
  - `logs/`
  - `backups/`
  - `.env` / credential files
  - personal voice/audio/image captures
  - exported conversation histories
- Before every GitHub push, inspect `git status` and `git diff` to double-check that zero private data is staged.

---

## 7. Open Privacy Questions

- **`OQ-04`** Optional cloud AI fallback policy (strictly offline vs. opt-in per-request cloud).
- **`OQ-09`** *(DECIDED for V3)* `AES-256-GCM` + `HKDF-SHA256` subkeys + Windows DPAPI envelope + optional `scrypt` passphrase backup export (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)).
- **`OQ-12`** *(DECIDED for V3)* Local-only `backups/memory/`, retain last `5` generation-locked snapshots, user-initiated off-device copy.
