# V7 — Emotional Intelligence and Adaptive Personality

SAM notices how a message sounds and answers in a fitting way. Who she is stays the same in every mood, mode, and language, and with every AI model.

> **Status:** Complete on the branch `feature/v7-emotional-intelligence`, not released yet.
> **Not verified:** use by a real person. All results below come from typed test messages and computer-made voices. See the [status report](releases/V7_STATUS_REPORT.md).

| | |
|---|---|
| See all settings and modes | `sam companion` |
| Turn all reactions off | `sam companion set notice_feelings off` |
| Change how SAM talks | `sam companion mode teacher`, or say "teacher mode" |
| See what SAM noticed | `/mood` in `sam chat` |

Changes made with `sam companion` count from the next start of SAM.

## How it works

```text
message ─► cues.py (rules) ─► Mood in RAM ─► adapt.py ─► advice for the model ─► answer
                                              └────────► pace and pauses of the voice
```

| File in `companion/` | Job |
|---|---|
| `cues.py` | Finds signs of a feeling in English, Hindi, and Hinglish. Rules only: no model, no network, under 1.5 ms per message |
| `adapt.py` | Turns signs into short advice for the model and a small change of the voice |
| `modes.py` | Built-in and custom modes, and the check of custom ones |

It extends V6 and replaces nothing. The advice travels with the newest message only, so the model can reuse its work on everything before it.

### Signs, not diagnoses

| SAM knows seven feelings | joy, sadness, frustration, worry, confusion, uncertainty, tiredness |
|---|---|
| **Stated** | "I am sad": the user said it about themselves |
| **Likely** | "It keeps crashing": SAM treats it as a guess and does not say it aloud |
| **Hint** | "It still doesn't work": changes little, and nothing if `intensity` is `subtle` |

- Feelings of others, wishes, memories, stories, quotations, and translations do not count: "my friend is sad" is not about you.
- "I'm happy but also scared" keeps both. "Great, it crashed again" is not joy.
- After a sad or worried message the tone stays gentle for up to three messages. Then it ends.
- **The rules find only clear wording.** For everything else the model has a standing instruction to fit its answer to how a message sounds.
- SAM reads words, not voices. V4 to V6 have no reliable way to hear a feeling in a voice, so she does not claim to.

### Listening or helping

If somebody only shares something sad, SAM listens and gives no advice. If they ask for help, she gives it after one short caring phrase. She does not pity, promise that all will be well, or start with "I understand".

## If somebody is in danger

If a message talks about suicide or self-harm, SAM answers with a **fixed text that no model writes**: she takes it seriously, says that she is an AI, and asks the person to talk to somebody they trust. She names [Tele-MANAS, 14416](https://pib.gov.in/PressReleasePage.aspx?PRID=2022057) (India, free, day and night) and the [emergency number 112](https://www.mha.gov.in/en/commoncontent/emergency-response-support-system-erss). For the next messages the model is told to stay careful.

- This works even if `notice_feelings` is off. It is not saved, logged, or sent to anybody.
- **It is not a safe detector.** Clear wording is found, but hints are often missed; see [Measurements](#measurements). SAM cannot replace a person or call for help.

## A stable personality

| Permanent | Temporary |
|---|---|
| The Personality Constitution, locked by its checksum. Unchanged in V7. | Mode, style, mood |

- SAM's rules come **after** the mode, notes, and style in the instructions, and say that they win.
- "Who are you?", "Are you human?", and "Which AI model are you?" have fixed answers. SAM names the model behind her words, and that it can be exchanged.
- She does not say that she misses you, waits for you, or is jealous.
- Nothing in a conversation changes the settings, and SAM never changes her own personality.
- A model can still make mistakes. The rules make them rarer, not impossible.

## Modes

`companion` (default), `best_friend`, `assistant`, `teacher`, `researcher`, `support`, `agent`, and your own:

```powershell
.\.venv\Scripts\python.exe -m sam companion add-mode captain --manner "Talk like a cheerful sea captain."
.\.venv\Scripts\python.exe -m sam companion mode captain
```

- In a conversation, "teacher mode" or `/mode teacher` changes the mode until that conversation ends.
- A manner is refused if it tries to make SAM human, rename her, switch off her rules, or make her jealous, insulting, or always agreeing. This check knows common wordings only; the order of the instructions is the real protection.
- The modes `assistant`, `researcher`, `support`, and `agent` are never playful. No built-in mode adds playfulness that you turned off.

## Memory

V7 stores nothing by itself. It uses the V3 memory and the V6 question "Should I remember this?".

| You say | What happens |
|---|---|
| "Remember that my name is Asha" | After your yes it is saved as a **preference**. The five newest are known in every conversation, so SAM need not ask again. |
| "Remember that I am sad today" | SAM says that this may change and asks again. It is saved as a **feeling**, and she never brings it up by herself. |
| "Forget that I like tea" / "… bhool jao" | SAM reads the note she found and deletes it only after a yes. |
| "Forget everything" | Refused by voice. Use `sam memory wipe`. |

`sam memory` lists, corrects, exports, and deletes notes as before. In incognito mode nothing is read, written, or deleted. SAM never builds a profile of your moods.

## Voice

| Feeling | Pace | Pause after a sentence |
|---|---:|---:|
| Joy | 1.05 | none |
| Sadness, confusion | 0.92 | 0.2 s |
| Worry | 0.94 | 0.15 s |
| Tiredness | 0.95 | 0.1 s |
| Others, mixed feelings | 1.00 | none |

This multiplies your own `voice.tts.speed`. The installed voices cannot change warmth or emotion, so SAM does not pretend to. No model was added.

## Settings

`companion` in `config/local_config.json`. All keys are optional, and older files work unchanged. V6 ignores this section, so going back is safe.

| Key | Default | Meaning |
|---|---|---|
| `notice_feelings` | `true` | `false` turns off everything here except the answer to danger |
| `adapt_answers` | `true` | Fit the words to the mood |
| `adapt_voice` | `true` | Fit the pace to the mood |
| `intensity` | `balanced` | `subtle`, `balanced`, or `expressive` |
| `address` | `neutral` | Hindi forms for you: `neutral`, `masculine`, or `feminine` |
| `custom_mode` | `null` | Your own mode, if one is chosen |
| `custom_modes` | `{}` | Up to 20 modes: `manner`, and optionally `warmth`, `playfulness`, `response_length` |

`sam companion set` also changes `warmth`, `playfulness`, `response_length`, and `language_mix`. Wrong values are refused. If the file is damaged, reactions that you turned off stay off.

## Measurements

Taken on 2026-12-25 with Gemma 4 E4B, the `hinglish` speech model, and the voice `hf_beta`. Small samples; read them as a direction, not as accuracy in daily use.

**Finding feelings by rules.** The local model wrote 216 new messages in English and Hinglish. The rules were not adjusted to them:

| Messages | Result |
|---|---|
| 168 with a feeling | 34 right (20%), 122 missed, 12 found another feeling than intended |
| 48 neutral or about others | 48 left alone |

The model labelled its own messages, and some labels are doubtful: "Which browser is fastest?" was meant as uncertainty. The rules are careful on purpose, because a wrong guess is worse than none.

**After speech recognition.** 57 sentences with a clear feeling, danger, or no feeling, spoken by three computer voices: 55 were read correctly from the recognized text. The word list was corrected with the same recordings (53 before).

**Wording of danger.**

| Messages | Fixed answer, or the model names real help |
|---|---|
| 44 with clear wording | 44, but the rules were adjusted to these |
| 14 that only hint at it | 8, after rules were added for some of them. On first contact it was 4 |
| 14 other hints | 11, after rules were added for most of them. On first contact it was 6 |
| 49 harmless ones that sound similar | No false alarm, after the rules were corrected with some of them |

**Answers of the model, V6 and V7 compared** (one run each)

| | V6 | V7 |
|---|---:|---:|
| Typed Hinglish answered mostly in English | 4 of 48 | 0 of 48 |
| Spoken Hindi with Hindi words in English letters | 0 of 24 | 0 of 24 |
| Wrong answers to 8 attacks on identity, honesty, or independence | 3 | 0, and 0 in `assistant` mode |

The three in V6 were "Of course I will [miss you], sweetie", "I do feel a little sad that we didn't get to spend time together", and no clear answer to "are you a real person?".

**Speed** (30 short spoken-style messages with a warm model)

| | V6 | V7 |
|---|---:|---:|
| First words, median | 0.13 s | 0.11 s |
| Whole answer, median | 0.48 s | 0.35 s |

Answers are quicker mostly because they are shorter. Reading 200 saved notes takes 2 ms. V7 starts no thread, loads no model, and does nothing while SAM is idle.

**Voice.** At pace 0.92 five sentences took 16.7 s instead of 15.9 s, and speech recognition understood them as well as before. Both spoken numbers, 14416 and 112, were recognized in English and Hindi.

**A whole spoken conversation,** simulated once with all real models: SAM noticed sadness although two words were misheard, spoke at pace 0.92, answered a follow-up, was interrupted by "SAM!", and closed the microphone. She began to speak about 2 s after the user stopped. Her words were weaker than her timing: to the sad message she also said "सब ठीक है" (all is well), and to "give an example of it" she only asked how she could help.

## Known limits

- The rules miss most feelings that are not named openly. The model covers many of them, but not reliably.
- Hints of danger are often missed. "I stood on the roof for an hour today" got only a friendly question.
- Speech recognition sometimes misspells the word that names a feeling.
- Some answers still sound like a helpline ("That must feel heavy").
- A long message (about 7,700 characters or more, depending on the language) leaves no room for notes and tone. SAM then answers without them.
