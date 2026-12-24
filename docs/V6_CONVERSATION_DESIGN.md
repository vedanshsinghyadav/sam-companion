# V6 — Conversation Engine

SAM understands a message in its context, answers in the user's language, and can hold a spoken conversation. Everything runs on this computer.

> **Status:** Released in `v0.6.0` ([notes](releases/V006_RELEASE_NOTES.md)).
> **Partly verified:** one short conversation with a real voice worked. Interruptions by a real voice and longer use are not verified. See [Open checks](#open-checks).

| | |
|---|---|
| Type to SAM | `sam chat` |
| Talk to SAM | `sam voice standby`, then "Hey Samriddhi" or "SAM" |
| Is a model ready? | `sam chat status` |
| Needs | The optional model below. Without it SAM says honestly that she cannot answer. |

## Setup (optional)

SAM never downloads a model herself. This script shows names, sizes, and addresses, asks, and checks every file by SHA-256:

```powershell
.\.venv\Scripts\python.exe tools\get_chat_model.py runtime-cuda gemma-4-e4b
.\.venv\Scripts\python.exe -m sam chat status
```

| Set | Size | What it is | Licence |
|---|---:|---|---|
| `runtime-cuda` | 656 MB | `llama-server` from llama.cpp v1.2.0 for NVIDIA cards | MIT; the NVIDIA libraries have their own licence |
| `runtime-vulkan` | 31 MB | The same program for other cards, or if CUDA does not start | MIT |
| `gemma-4-e4b` | 4.2 GB | Gemma 4 E4B, a language model with about 4 bits per weight | Apache-2.0 |

If you already run Ollama, LM Studio, or another server with an OpenAI-compatible address on this computer, set `conversation.own_server` instead of downloading anything:

```json
"own_server": { "url": "http://127.0.0.1:11434", "model": "name-of-your-model" }
```

## Using it

`sam chat` keeps the conversation until you leave. `/new` starts over, `/quit` ends, and `Ctrl+C` stops an answer. `sam chat --text-stdin` answers one message.

These work the same by voice and by typing, and never depend on what a model writes:

| Say | What happens |
|---|---|
| "New conversation" / "Nayi baat shuru karo" | The conversation is forgotten |
| "Remember that my exam is on Monday" / "Yaad rakhna ki …" | SAM repeats the note and asks. Only a clear yes within 2 minutes saves it. |
| "Remember this" | The same for your last message |
| "What do you remember about me?" / "Mere baare mein kya yaad hai?" | SAM reads the saved notes |
| "Reply in Hindi" / "English mein baat karo" | SAM keeps that language until you ask for another |
| "Give an example" without a topic | SAM asks "About what?" |

## A spoken conversation

```text
STANDBY ─► WAKE_DETECTED ─► LISTENING ─► PROCESSING ─► speaking ─► LISTENING ─► … ─► STANDBY
                                ▲            │             │
                                └─ unfinished┘             └─ interrupted ─► LISTENING
```

- **End of a message:** 1.2 s of silence, as in V5.
- **Recognition starts early:** After 0.3 s of silence SAM already recognizes what was said, while the microphone still waits. If you go on speaking, that result is thrown away and the whole message is recognized. SAM's voice is loaded while you speak, if there is enough memory.
- **Unfinished sentences:** After "Explain Python and …" SAM listens for 3 s more and joins both parts. If nothing follows, she answers what she has.
- **Follow-ups:** After an answer SAM listens for 8 s without a wake phrase, then returns to standby.
- **The model is ready early:** It loads when standby begins, which takes about 7 s, and again at a wake phrase if it was released after 5 minutes without use. At the first pause SAM wakes the graphics card, which saves about half a second.
- **Speaking starts early:** The first sentence is spoken while the rest is still being written, and it may be cut at a comma or before a word like "and". Until then the microphone stays closed.
- **One answer per message.** A new message ends the previous answer.

### Interrupting SAM

| `barge_in` | You interrupt by | Microphone while SAM speaks |
|---|---|---|
| `wake_word` (default) | Saying "SAM" or "Hey Samriddhi" | Open, shown as "microphone ON, you may interrupt" |
| `speech` | Just speaking. For headphones. | Open, shown the same way |
| `off` | Pressing `C` | Closed |

SAM stops at once and listens. The rest of the answer is dropped, not resumed. She remembers only what was spoken, so "continue" works. While she speaks a wake phrase herself, that phrase is ignored.

This was simulated with computer-made voices and an artificial echo of SAM's own voice (36 interruptions, 8 answers without one):

| Your voice compared with SAM's echo | `wake_word` | `speech` | False stops |
|---|---:|---:|---:|
| 30 dB louder (headphones) | 34 | 36 | 0 of 8 |
| 20 dB louder | 32 | 36 | 0 of 8 |
| 10 dB louder | 34 | 23 | 0 of 8 |
| Equally loud (loud speakers) | 8 | 0 | 0 of 8 |

It took about 1.0 s with a wake phrase and 0.3 s with speech. SAM does not remove her own echo from the microphone signal, so **with loud speakers use `C` or headphones**.

## Architecture

```text
sam chat / standby ─► SamApp ─► ConversationEngine ─► ChatModel ─► llama-server (own process)
                                  │        │
                              Session   MemoryLink ─► V3 encrypted memory
```

| File in `conversation/` | Job |
|---|---|
| `engine.py` | One message in, one streamed answer out. Order, limits, and fallback |
| `session.py` | One conversation in RAM, and the part of it that fits the model |
| `intents.py` | Finds new conversation, remember, recall, yes, no, follow-up, and unfinished sentences by rules |
| `phrases.py`, `prompt.py` | SAM's fixed sentences, and the instructions built from the Personality Constitution |
| `recall.py` | The only door to V3 memory |
| `reply.py`, `spoken.py` | A streamed answer that can be cancelled, and its connection to the voice |
| `interfaces.py` | `ChatModel`, the socket for any language model |
| `local_server.py`, `managed_server.py` | A server on this computer, and one that SAM starts and ends herself |
| `setup.py` | Builds the engine from the settings |

- **Another model or provider** needs only a new `ChatModel`. No cloud provider is included. One would need its own approval step first, because `LocalServerModel` refuses every address outside this computer.
- **The voice package does not import the conversation package.** They meet in `core/app.py`.
- **Nothing a model writes is executed.** An answer is text that is shown or spoken.
- **Fallback:** If a model is missing or lacks memory, the next in `models` is tried. Once an answer has begun, no other model takes over.

### Context

- The newest messages that fit `context_tokens` are sent. Older ones are left out. Token counts are estimates on the careful side.
- A session forgets everything after 30 minutes without a message, on "new conversation", and when the program ends.
- A cancelled answer stays in the context as far as it was received. A message whose answer failed is removed.

### Tested with real speech engines

One simulated conversation used the real wake word, speech recognition, and voice, with a computer-made user, SAM's echo 25 dB quieter than the user, and a scripted language model. SAM woke up, answered, understood a follow-up without a wake phrase, stopped when "SAM!" was said over her answer, answered the new question, and returned to standby with the microphone closed. This is one run, not an accuracy measurement.

### Language model process

- Starts when a wake phrase or a message arrives, and ends after 5 minutes without use or with SAM, even if she crashes.
- Runs on the graphics card if the model fits. If it does not fit, SAM says so instead of slowing the computer. It runs on the processor only on computers without an NVIDIA card.
- Never starts while `modes.resource_mode` is `gaming_focus`.

## Privacy and safety

- **Conversations are kept in RAM only.** They are not saved, logged, or sent to another computer.
- **Nothing is remembered without a yes** to the exact note, and only after you heard the whole question. "Yes, but later" is not a yes.
- **Notes about passwords, PINs, or card and account numbers are refused,** even harmless ones, because notes are read aloud and shown to the model. Older notes of this kind, saved with `sam memory`, are not used in conversations. The check knows common wordings only.
- Only approved long-term notes that are not marked sensitive are used, at most three that fit the message. In incognito mode, with `use_memory: false`, and while the memory module is off, memory is neither read nor written.
- **Your own server:** SAM connects to this computer only, but cannot see what your server does with the text. Ollama's cloud models are refused by name.
- **Model process:** listens on `127.0.0.1` only, needs a random key that changes at every start, and runs with `--offline`. Its messages are discarded, because they could repeat the conversation. Other programs of the same Windows user could still read its memory; no program can prevent that.
- **A stored note cannot give orders.** Notes reach the model as marked information on one line each. A language model can still be misled, which is one more reason why its text is never executed.
- **Microphone:** Every state with an open microphone is shown. Mute closes it at any moment, also while SAM speaks.

## Configuration

`conversation` in `config/local_config.json`. All keys are optional, and older files work unchanged.

| Key | Default | Meaning |
|---|---|---|
| `models` | `["gemma-4-e4b"]` | Installed models, best first |
| `own_server` | `null` | Your own server on this computer, tried first |
| `context_tokens` | `4096` | How much the model sees at once (2048–32768) |
| `max_reply_tokens` | `320` | Longest answer (32–2048, at most half of the context) |
| `temperature` | `0.7` | Lower is more predictable (0–2) |
| `first_wait_seconds`, `next_wait_seconds` | `60`, `20` | Give up if the model is silent for this long |
| `session_idle_minutes` | `30` | Forget the conversation after this pause |
| `keep_loaded_minutes` | `5` | Keep the model in memory after the last answer |
| `use_memory` | `true` | Whether approved notes may be used |
| `follow_up_seconds` | `8` | Listen without a wake phrase after an answer. `0` is off. |
| `barge_in` | `wake_word` | See [Interrupting SAM](#interrupting-sam) |

`sam modules --disable conversation` turns everything off.

## Measured results

Target laptop: Core Ultra 9 275HX, 15.4 GB RAM, RTX 5060 Laptop with 8 GB. Repeat with `tools/chat_benchmark.py`.

| Measurement | Result |
|---|---:|
| SAM's own time before a model gets the message, 300-message conversation | median 0.2–0.4 ms, slowest 1.9 ms |
| RAM growth over those messages | 0 MB |
| Finding notes among 10 saved ones | 1–2 ms |
| Right note found for a question about it | 9 of 10 |
| First check of the graphics card after a pause | 2.5 s, in the background; later 0.04 s |
| Whole voice process at its peak, `small` recognition and Kokoro voice, without the language model | 1.0 GB |
| End of a question until SAM speaks, `hinglish` recognition, with a scripted model that starts after 0.3 s | 3.0–3.2 s; the version before early recognition and the shorter window took 9.0–9.4 s in the same test |
| `hinglish` recognition of one short sentence | 0.9 s instead of 3.7 s on an idle computer; 1.2 s instead of 4.8 s while other programs were busy |
| Wrong words with the shorter window, computer-made voices | 31 instead of 34 of 166 clean, 37 instead of 35 of 166 with loud noise, 24 and 24 of 101 in long messages |
| Gemma 4 E4B: first word | median 0.17 s; 0.25–0.8 s if the graphics card was idle, 0.1–0.4 s if it was woken before; 7–8 s if the model must load first |
| Gemma 4 E4B: a whole short answer | 0.4–1.6 s |
| Gemma 4 E4B: memory | 2.9 GB graphics memory, all freed at the end; 3.2 GB RAM, mostly the model file, which Windows can take back |
| End of a question until SAM speaks, `hinglish` recognition and Gemma 4 E4B | usually 3–4 s, 2.8–5.7 s over 15 turns; slowest when other programs were busy |
| Spoken Hindi that the model wrote in English letters, which the voice mispronounces | 0 of 24 answers; 18 of 24 with the first wording of the instruction |

These times come from a simulated conversation: real engines, but a computer-made user and no real room.

**What the real answers were like.** In about 30 answers the model followed the conversation, used the user's language, refused to delete files or to open YouTube, and said that it cannot see the weather. Weak points: some odd sentences and grammar slips in Hindi, simple stories and jokes, and at least one wrong fact (it said that binary search takes less time for longer lists). A person must still judge how natural it sounds.

Notes are matched by similar words, not by meaning: "koi achhi movie batao" did not find "mujhe horror movies pasand nahi hai". Of 8 unrelated messages, 2 found a note that shares common words with them.

## Known limits

- Answers can be wrong. The model has no internet, does not know today's date or weather, and cannot do anything on the computer.
- Intents follow fixed wordings in English, Hindi, and Hinglish. Unusual wordings reach the model as normal talk.
- Hindi and Hinglish speech recognition has the limits listed in the [V4 design](V4_VOICE_DESIGN.md#known-limits).
- Anyone near the microphone can continue a conversation. SAM does not recognize who is speaking.
- One conversation at a time.
- If the microphone fails right after unmuting, the screen still says "muted" next to the error until it works again. It is closed in that case.

## Open checks

- [x] Download the model and measure speed and memory.
- [x] Is the Hindi, Hinglish, and English of real answers natural? The user said on 2026-12-25 that it sounds good, after a few short answers.
- [x] A short conversation with a real voice: four questions in a row, three of them without a wake phrase. All were understood well enough to answer.
- [ ] Interrupting SAM with a real voice, on speakers and on headphones.
- [ ] One hour of use.
