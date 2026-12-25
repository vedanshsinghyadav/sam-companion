# SAM V5 — Wake Word & Voice Activation

> **Status:** Released in `v0.5.0` ([notes](releases/V005_RELEASE_NOTES.md)).
> **Tested by:** automated tests with simulated audio. All accuracy numbers below come from synthetic voices.
> **Not verified yet:** most real microphone use (see [Open checks](#open-checks)).

Say "Hey Samriddhi" or "SAM", then speak. SAM shows what she heard and answers aloud. Everything runs on this computer. She has no AI brain yet, so for now the answer is an honest "I heard you, but I can't answer yet."

## Setup (optional)

Wake word needs the V4 voice setup plus one 33 MB model:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[voice]"
.\.venv\Scripts\python.exe tools\get_voice_models.py wake-word
```

The setup script lists the file, waits for `yes`, and checks its SHA-256. SAM never downloads anything herself.

## Commands

| Command | What it does |
|---|---|
| `sam voice wake on` / `off` | Allows or forbids standby. It is **off** by default. |
| `sam voice standby` | Waits for a wake phrase until you stop it. `M` mutes, `C` cancels, `Q` quits. |
| `sam voice wake list` | Shows every phrase, whether it is on, and any problem with it. |
| `sam voice wake enable NAME` / `disable NAME` | Turns one phrase on or off. |
| `sam voice wake add NAME` / `remove NAME` | Adds or deletes your own phrase. |

Only `standby` opens the microphone, and only while it runs in front of you. Nothing starts with Windows or stays in the background.

### Your own phrases

English words need no extra work: `sam voice wake add hey_friend`, then `sam voice wake enable hey_friend`. For other words, spell the sounds in [ARPAbet](https://en.wikipedia.org/wiki/ARPABET), and repeat `--sounds` for different pronunciations:

```powershell
.\.venv\Scripts\python.exe -m sam voice wake add hey_dost --text "Hey Dost" --sounds "HH EY1 D OW1 S T"
```

A new phrase starts switched off. SAM refuses unknown sounds, phrases with fewer than three sounds, duplicates, and phrases made for another model. A phrase of four or more syllables works best.

## Which phrases work

Scores are for seven synthetic voices that were not used to choose settings, each at a slow and a fast speed, in one unbroken stream. "False" counts wake-ups in 175 sentences without a call, half of them written to sound similar, plus the other phrases.

| Phrase | Default | Heard, quiet | Heard, fan 10 dB below voice | False, quiet | Judgement |
|---|---|---:|---:|---:|---|
| **Hey Samriddhi** | **On** | 13 of 14 | 11 of 14 | 11 | Best choice. False ones were "Hey, somebody…" and "वह समृद्ध…". |
| **SAM** | **On** | 26 of 28 | 16 of 28 | 2 | Good, but short: some false wake-ups in long talk. |
| Samriddhi | Off | 12 of 14 | 8 of 14 | 29 | Also reacts to "somebody". |
| Baby | Off | 25 of 28 | 18 of 28 | 4 | Works, but it is an everyday word. |
| Baccha | Off | 10 of 14 | 10 of 14 | 0 | Works, but it is an everyday word. |
| Sunna | Off | 10 of 14 | 6 of 14 | 7 | Weak. Confused with "Sunooo". |
| Sunooo | Off | 12 of 14 | 4 of 14 | 7 | Weak. Confused with "Sunna". |

More conditions for the two default phrases:

| Phrase | Music | Keyboard | Another person talking | Far away, with echo | Fan as loud as the voice |
|---|---:|---:|---:|---:|---:|
| Hey Samriddhi | 13 of 14 | 12 of 14 | 9 of 14 | 7 of 14 | **1 of 14** |
| SAM | 22 of 28 | 21 of 28 | 18 of 28 | 10 of 28 | **0 of 28** |

- **Precision and recall in the quiet test:** Hey Samriddhi 54% and 93%, SAM 93% and 93%. The test contains such look-alikes on purpose, so precision in daily use should be higher.
- **Delay after the phrase ends:** SAM 0.34 s (95% within 0.49 s), Hey Samriddhi 0.07 s (95% within 0.34 s).
- **Any length of silence or talk before the call** (0.6 to 15 s, tuning voices): SAM 93%, Hey Samriddhi 85%. All five calls hidden in a 43-minute stream of talk were heard.

### Quiet microphones

On 2026-12-24 one person said "Hey Samriddhi" six times to a laptop microphone, and SAM missed all six. The loudest part of the voice was only about -38 dB of full scale, in a very quiet room (-80 dB). The tables above were measured before the change below, with louder voices.

SAM now amplifies the wake model's copy of the sound, up to 10 times, when both the voice and the room are quiet. The phrase "Hey Samriddhi" is also favoured more (boost 2.5 instead of 1.5). Before and after, on the seven voices that were not used to choose settings:

| Voice, room | Hey Samriddhi | SAM | False wake-ups |
|---|---:|---:|---:|
| -20 dB, quiet | 13 and 13 of 14 | 27 and 26 of 28 | 13 and 14 |
| -38 dB, quiet | 10 and 12 of 14 | 22 and 25 of 28 | 12 and 14 |
| -44 dB, quiet | 5 and 12 of 14 | 15 and 23 of 28 | 5 and 14 |
| -20 dB, noisy (-40 dB) | 11 and 11 of 14 | 17 and 19 of 28 | 10 and 13 |

False wake-ups are counted in the same kind of look-alike sentences as above. The numbers per hour below were not measured again. Synthetic voices at the same loudness were often heard before the change, so loudness may not be the only reason for the six misses. The change still needs a test with the real voice.

### False wake-ups per hour

43 minutes of synthetic Hindi and English talk without a call, default phrases:

| Background | Hours | False wake-ups |
|---|---:|---:|
| Talk | 0.71 | 2 |
| Talk with a fan | 0.71 | 0 |
| Two people at once | 0.71 | 2 |
| Talk from a TV-like speaker | 0.71 | 1 |
| Fan, music, keyboard, hiss, or silence without talk | 0.85 | 0 |

All five were "SAM": about 1.8 per hour of non-stop talk. "Hey Samriddhi" had none. If SAM wakes too often, use `sam voice wake disable sam`.

### What these numbers do not show

The voices, noises, and echo are computer-made, and the same 43 minutes were reused for each background. Real people, accents, rooms, and microphones will differ, in either direction. The groups are small: one missed call moves a score by 4 to 7 points.

## How false wake-ups are reduced

1. **Pause rule.** People pause before calling a name. The 0.3 s before the phrase must be under 40% as loud as the phrase. In the quiet test this cut false "SAM" wake-ups from 30 to 2 and cost one real call. It helped the long phrase little (12 to 11).
2. **Consecutive sounds.** The model must hear every sound of the phrase in order.
3. **One event per phrase,** then a cooldown of 1 s after SAM returns to standby.
4. **Closed microphone** while SAM thinks. While she speaks it is closed too, unless V6 interruptions are on, which ignore phrases that she says herself.

A stricter threshold was tried and rejected: for "SAM", going from 0.05 to 0.3 lost 3 of 28 calls in quiet and 9 of 28 with a fan, and removed none of the false ones in quiet. The engine reports no confidence value, so SAM shows none.

## Engine choice

| Option | Licence | Offline and free | Own phrases | Decision |
|---|---|---|---|---|
| **sherpa-onnx keyword spotting** | Code and model Apache-2.0 | Yes | Yes, by typing sounds. No training. | **Chosen** |
| LiveKit WakeWord | Apache-2.0 | Yes to run. Training needs a GPU and a cloud account. | One trained model per phrase | Later option for better Hindi names |
| openWakeWord | Code Apache-2.0, ready-made models CC BY-NC-SA 4.0 | Yes | Training needed; English only | Not chosen |
| Porcupine | Proprietary, needs an access key | No plan for personal use | Through their website | Excluded |
| Whisper on every sound | MIT | Yes | Any word | Too heavy, and it would transcribe all speech |

An older English-only sherpa-onnx model (`gigaspeech`) was downloaded but not compared, so nothing here shows that the chosen model is the more accurate of the two.

The model file has no licence inside. The maintainers confirmed in [k2-fsa/sherpa-onnx issue 3802](https://github.com/k2-fsa/sherpa-onnx/issues/3802) (2026-10-26 and 2026-12-13) that Apache-2.0 covers the whole model folder. They have not said what data it was trained on, so check again before selling or bundling it.

**Language support:** the model was trained on Chinese and English, not Hindi. The Hindi names work only because they are spelled with the English sounds the model was measured to hear.

### Optional: training a model for Hindi names

Not done, and needs your approval first, because it uses a cloud account and a large download.

1. Create synthetic speech for the phrase and for similar words, with many voices, speeds, and Indian accents.
2. Mix in noise, music, and echo. Keep some voices aside for the final score.
3. Train, then score it with `tools/wake_benchmark.py` against the current model.
4. Add it as a new `WakeDetector` class, with a versioned model id and pinned SHA-256.

Real recordings are never needed for this. If you ever offer some, SAM must ask for permission each time and keep them on this computer.

## Architecture

```text
Microphone ──► SherpaWakeDetector ──► WakeEvent ──► ActivationController ──► StandbySession
(one stream)   (sounds only)          (id, time)    (may this count now?)     (V4 VoiceManager)
```

| File | Job |
|---|---|
| `voice/phrases.py` | Built-in phrases, your changes, and all checks |
| `voice/wake.py` | The engine, the pause rule, and model file checks |
| `voice/activation.py` | States, allowed changes, and cooldown. No audio. |
| `voice/standby.py` | One session: standby, command, reply, mute, and retries |
| `voice/audio.py`, `voice/manager.py` | V4 microphone and engines, extended for standby |

- `WakeDetector` in `voice/interfaces.py` is the socket for another engine.
- A wake event only opens listening. It can never run a command.
- Wake word, speech recognition, and "who is speaking" are separate. SAM does **not** recognize the speaker: anyone who says the phrase can wake her.

### States

```text
DISABLED ─► STANDBY ─► WAKE_DETECTED ─► LISTENING ─► PROCESSING ─► SPEAKING ─► RETURNING ─► STANDBY
```

Every active state can go to `MUTED`, `ERROR`, or `DISABLED`. `MUTED` leads only to `STANDBY` or `DISABLED`. The microphone is open only in `STANDBY`, `WAKE_DETECTED`, `LISTENING`, and V6's `INTERRUPTIBLE`, in which SAM speaks and may be interrupted.

V6 adds follow-up messages, unfinished sentences, and interruptions; see the [V6 design](V6_CONVERSATION_DESIGN.md#a-spoken-conversation).

- Listening ends after 1.2 s of silence, after 20 s, or after 5 s if nobody speaks.
- Only one standby can run per SAM folder. A second one is refused before it opens the microphone, because two would answer together and could wake each other. The lock (`data/standby.lock`) is freed even if SAM crashes.
- If the microphone fails, SAM retries after 1, 2, 5, 10, and 30 s, then stops and says why.
- A command from before a mute is dropped, even if you unmute at once.

### Why the model runs only after a jump in loudness

The engine restarts itself after every 1.5 s of silence and loses a phrase that starts at that moment. In tests, calls at the wrong moment dropped from 26 to 6 of 28. SAM therefore starts a fresh listener at each jump in loudness and first gives it the 0.6 s before the jump. This also means the model does no work in a quiet room.

## Privacy

- **Standby does process live sound.** The microphone is open and Windows shows its microphone icon. SAM looks only for the enabled phrases and does not turn other speech into text.
- At most 3 s of sound is held in RAM during standby, and it is overwritten constantly. It is dropped on mute.
- After a wake phrase, up to 20 s is held to recognize your command, then dropped.
- No sound and no recognized text is saved, logged, or sent. The log holds the phrase name and the time it was heard.
- **Mute closes the microphone** instead of ignoring it. Only you can unmute.
- **You can mute by voice:** say "mic off", "mic band karo", or "stop listening" (since V9), with a short pause around it if others are talking. A fixed rule does this, not the AI model. SAM cannot hear you afterwards, so only `M` turns the microphone on again.
- **"Chup" or "be quiet"** ends the conversation, and SAM waits for a wake phrase. The microphone stays on for that, and she says so.
- **Hardware mute switches:** Windows gives apps no reliable way to read them. SAM never claims to know. She only warns if the microphone delivers no sound at all.
- Changed or damaged model files are refused.

## Configuration

`voice.wake` in `config/local_config.json`. All keys are optional.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Whether standby may run |
| `cooldown_seconds` | `1.0` | Ignore phrases for this long after returning to standby (0–30) |
| `start_timeout_seconds` | `5.0` | Give up if nobody speaks (1–30) |
| `end_silence_seconds` | `1.2` | Silence that ends a command (0.5–5) |
| `max_command_seconds` | `20.0` | Longest command (3–60) |
| `return_to_standby` | `true` | `false` stops after one command |
| `speak_reply` | `true` | `false` shows the reply without speaking |
| `phrases` | `{}` | Only what you changed or added |

A phrase entry may hold `enabled`, `text`, `sounds`, `threshold`, `boost`, `language`, and `model`. Built-in phrases stay in the program, so an update can improve them without touching your choices. Each change is checked, backed up, and written in one step. `voice.sample_rate` must stay `16000`.

## Performance

Measured on the target laptop (Core Ultra 9 275HX, 15.4 GB RAM), CPU only.

| Measurement | Result | Budget |
|---|---:|---:|
| SAM start, compared with v0.3.2 | 0.16 s and 32 MB, unchanged | No change |
| `standby` until the microphone is open | 0.5 s | 2 s |
| Standby CPU, quiet room | 0.7% of one core | 5% |
| Standby CPU, non-stop talk | About 5% of one core | 10% |
| CPU while muted | 0% | 0% |
| Standby RAM, whole process | 92 MB | 200 MB |
| RAM growth over 43 min of talk | 0.2 MB | None |
| Shutdown | 37 ms | 500 ms |

After a wake phrase, speech recognition loads while you speak. In the full test, recognition took 2.3–2.5 s for one short sentence. Recognition and speech models are unloaded again after each conversation, because this laptop often has little free RAM.

The GPU is not used: one CPU core is already mostly idle.

## Known limits

- Loud noise defeats it, and distance hurts. Use a headset or sit close.
- Anyone, or a video, can wake SAM by saying a phrase.
- Interrupting SAM by voice needs V6 and a voice clearly louder than her echo. `C` and `M` always work.
- If a USB microphone is plugged in after standby started, restart standby.
- Hindi and Hinglish recognition has the accuracy limits listed in the [V4 design](V4_VOICE_DESIGN.md).

## Troubleshooting

| Problem | Try |
|---|---|
| "Wake word is turned off" | `sam voice wake on` |
| "is not ready. Missing: …" | Do the [setup](#setup-optional) |
| "is damaged or was changed" | Run the setup script again |
| "The microphone could not be opened" | Windows Settings > Privacy & security > Microphone |
| "delivers no sound at all" | Check the mute key or switch, and the input device |
| "Standby is already running in another window" | Press `Q` in the other terminal, or close it |
| SAM does not wake up | Pause before the phrase, come closer, or use "Hey Samriddhi" |
| SAM wakes up by herself | `sam voice wake disable sam` |
| "Not enough free memory" | Close some apps. Standby keeps running. |

## Repeating the measurements

```powershell
.\.venv\Scripts\python.exe tools\wake_testset.py --out data\wake_test
.\.venv\Scripts\python.exe tools\wake_benchmark.py --set data\wake_test --split test
.\.venv\Scripts\python.exe tools\wake_benchmark.py --stream long_talk.wav
```

The first command takes about 25 minutes. `data/` is never committed.

## Open checks

- [x] `sam voice standby` with a real microphone: on 2026-12-24 SAM's log showed that one person woke her with "SAM" and with "Hey Samriddhi". Missed calls were not counted, and two sessions were running for part of the time.
- [ ] Is "Hey Samriddhi" heard with a real, quiet voice after the amplification change? Before it: 0 of 6.
- [ ] Is the command after the phrase recognized correctly, in Hindi and English? First try on 2026-12-24: one of three was. See the [V4 limits](V4_VOICE_DESIGN.md#known-limits).
- [ ] An hour of normal use: how often does she wake by mistake?
- [ ] Mute with `M`: does the Windows microphone icon disappear? SAM's log shows that the microphone stayed closed for a 22-minute mute.
- [ ] Unplug and block the microphone while standby runs.
