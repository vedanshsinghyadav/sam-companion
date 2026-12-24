# SAM V4 — Voice Input & Output Foundation

> **Status:** Released in `v0.4.0` ([report](releases/V004_RELEASE_REPORT.md)). Real-voice accuracy is only partly checked (see [Open checks](#open-checks)).

V4 lets you press Enter, speak, check the recognized text, and hear text spoken aloud. Everything runs on your PC. V4 itself is not a conversation; answers come with the [V6 conversation engine](V6_CONVERSATION_DESIGN.md).

## Setup (optional)

SAM works without voice. The engines and models are separate so the normal install stays small.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[voice]"
```

```powershell
.\.venv\Scripts\python.exe tools\get_voice_models.py whisper-small kokoro
```

The second command lists each file and its size, waits for you to type `yes`, then checks every file against a pinned SHA-256. SAM itself never downloads anything.

| Model set | Size | Use |
|---|---|---|
| `whisper-small` | 486 MB | Speech recognition for Hindi and English (default) |
| `whisper-hinglish` | 819 MB | Better for Hindi and Hinglish; writes them in English letters. Set `stt.model` to `hinglish` |
| `whisper-base` | 148 MB | Speech recognition for **English only** |
| `kokoro` | 354 MB | Speech output, Hindi and English (default) |
| `piper-priyamvada` | 64 MB | Lighter Hindi voice; also needs `pip install "piper-tts>=1.9,<2"` |

Models are stored in `data/models/voice/`, which Git ignores.

## Commands

```powershell
sam voice status     # Are packages and models ready? Opens and loads nothing
sam voice devices    # List microphones and speakers without opening them
sam voice listen     # Enter to start, Enter to stop, then accept, edit, or discard
sam voice say        # Type text and hear it; Enter stops at once
```

- `listen --language hi|en|auto` overrides the configured language.
- `listen --seconds N` stops by itself, and is required when there is no terminal.
- `say --text-stdin` reads UTF-8 text from a pipe. Text is never accepted on the command line, because that ends up in shell history.

## Configuration

Every key in the `voice` section is optional, so V1–V3 config files still work.

| Key | Default | Allowed |
|---|---|---|
| `input_device`, `output_device` | `null` (Windows default) | Device name or part of it |
| `sample_rate` | `16000` | 8000–48000 |
| `max_record_seconds` | `60` | 1–300 |
| `press_enter_to_record` | `true` | `false` starts right after the model loads |
| `stt.backend` | `faster_whisper` | `faster_whisper` |
| `stt.model` | `small` | A folder name after `faster-whisper-`, such as `hinglish` |
| `stt.language` | `auto` | `auto`, `hi`, `en` |
| `stt.device` | `cpu` | `cpu`, `cuda` (CUDA is untested) |
| `stt.compute_type` | `int8` | `int8`, `int8_float16`, `float16`, `float32` |
| `tts.backend` | `kokoro` | `kokoro`, `piper` |
| `tts.voice` | `hf_alpha` | Kokoro voice, or a Piper file name such as `hi_IN-priyamvada-medium` |
| `tts.speed` | `1.0` | 0.5–2.0 |

Turn voice off completely with `sam modules --disable voice`.

## Architecture

```text
sam voice (CLI) ──> VoiceManager ──> AudioInput    (Microphone)
                         │      ├──> SpeechToText  (FasterWhisperStt)
                         │      ├──> TextToSpeech  (KokoroTts, PiperTts)
                         │      └──> AudioOutput   (Speaker)
                         └── registered as the "voice" module, so SAM's normal start,
                             health, disable, and shutdown apply
```

| File | Role |
|---|---|
| `voice/interfaces.py` | `AudioClip`, `Transcript`, and the four replaceable interfaces |
| `voice/audio.py` | Microphone and speaker through PortAudio |
| `voice/stt.py`, `voice/tts.py` | Engine adapters; third-party packages load only on first use |
| `voice/manager.py` | States, one operation at a time, memory rules, cleanup |
| `cli/voice_cli.py` | Commands, recording indicator, transcript review |

Design decisions:

- **One model at a time.** Loading speech recognition unloads the voice, and the other way round. During a V6 conversation both stay loaded if enough RAM is free. A model loads only if its measured memory need is free.
- **Load before recording.** Missing files or low memory show up before you speak, not after.
- **Speech stops at once.** Audio is generated on a worker thread, so stopping does not wait for the model.
- **Recordings are cut at pauses.** Whisper cuts off or repeats long Hindi and uses one language per call. Short parts fix both, so Hindi and English sentences can follow each other.
- **Hindi or English only.** Whisper can label spoken Hindi as Urdu. SAM then uses the more likely of Hindi and English.
- **Mixed text keeps one voice.** Kokoro pronounces Devanagari words with Hindi rules and Latin words with English rules in the same sentence.
- **Replaceable answers.** `SamApp.text_handler` can replace the V6 conversation engine. A wake word can call the same `VoiceManager.start_recording()`.

To add an engine, implement `SpeechToText` or `TextToSpeech`, then add its name to the allowed list in `core/config.py` and to `create_voice_manager()`.

## Privacy

- The microphone opens only during `sam voice listen`, after you press Enter (or right after the model loads if you use `--seconds` without a terminal or turn off `press_enter_to_record`). Startup, health checks, `status`, and `devices` never open it.
- `● RECORDING` shows while it is open and `■ Microphone off` when it closes. Windows shows its own microphone icon too.
- Audio stays in RAM and is dropped after recognition. Ctrl+C, errors, a disconnected microphone, and shutdown all close the microphone.
- Audio and text are never logged, uploaded, or added to SAM's memory. Logs hold only facts such as model name and duration.
- No administrator rights are needed.

Python cannot guarantee that freed RAM is wiped, and Windows may page memory to disk.

## Engines evaluated

| Engine | Licence | Result |
|---|---|---|
| faster-whisper `small` | MIT (code and model) | **Default.** Best tested option for Hindi |
| [`hinglish-whisper-roman`](https://huggingface.co/VishalG4u/hinglish-whisper-roman) | Apache-2.0; training text was made with Gemini from YouTube audio | Optional, as `hinglish`. Best tested for Hinglish |
| [`duolect-hinglish-turbo`](https://huggingface.co/Hamzakhan27/duolect-hinglish-turbo-ct2) | CC BY-SA 4.0 | Tested, not chosen: good text, but often adds a stray word at the end |
| faster-whisper `base` | MIT | Good English, but writes Hindi in Urdu script |
| Kokoro v1.0 | Apache-2.0 model; needs GPL espeak-ng and phonemizer | **Default.** Hindi and English with one voice |
| Piper `priyamvada` | GPL-3.0 engine; voice trained on CC BY-NC-SA data | Fastest and lightest, but its English is poor |

The GPL packages are optional and are not shipped with SAM. If SAM is ever distributed with them included, the licence question must be settled first.

## Benchmarks

Measured on 2026-12-24 on an Intel Core Ultra 9 275HX with 15.4 GB RAM, on the CPU only (no VRAM used), with other apps open. Each model ran in its own process.

**All speech here was generated by the voices below, not spoken by a person.** The set is small: 6 sentences (2 Hindi, 2 English, 2 Hinglish) plus one 39-second recording. Expect real microphone results to be worse.

### Speech recognition

| | `small` (default) | `base` |
|---|---|---|
| Load time | 1.1 s | 0.5 s |
| Peak memory (whole process) | 726 MB | 346 MB |
| Time for a 4–5 s sentence | about 3–4 s | about 1 s |
| English word errors (Kokoro speech) | 0 of 42 | 0 of 42 |
| Hindi word errors (Kokoro speech) | 9 of 50 (18%) | 51 of 50: Urdu script |
| Hinglish word errors (Kokoro speech) | 20 of 44 (45%) | 47 of 44 |
| Hindi with added noise | 8 of 25 (32%) | 25 of 25 |
| Hinglish with added noise | 13 of 22 (59%) | 22 of 22 |
| 39 s of alternating Hindi and English | 18 of 95 (19%) in 33 s | 52 of 95 in 10 s |
| Silence, or quiet hiss | Nothing invented | Nothing invented |

Word errors count every spelling difference except a missing nukta dot. An English word written in Devanagari counts as an error, which explains much of the Hinglish figure. Example:

- Spoken: `मुझे आज अपना project complete करना है और फिर report submit करनी है।`
- Recognized: `मुझे आज अज अपना प्रोजेक्त कमपीट करना है और फिर रिपोट सबमित करनी है`

**Pauses inside a sentence.** Pieces cut at short pauses are now joined again unless their languages clearly differ. Letter errors on 28 synthetic sentences with a 0.35 s pause, before and after: Hindi 12% and 6%, English 2% and 0%, Hinglish 37% and 36%. Recordings that switch language kept their result (2–3%) but took about 40% longer.

**Hinglish model.** 32 synthetic commands (4 voices, half with added hiss), 12 threads:

| | `small` | `hinglish` |
|---|---|---|
| "मेरा laptop बहुत slow चल रहा है" | मेरा लाप्टाब बहुत स्लोग चल रहा है | Mera laptop bahut slow chal raha hai. |
| Commands fully right | Not counted: many small spelling errors in Hindi | 24 of 32 |
| Time for one command (V6 needs about a quarter to a third of it) | 1.9–5.7 s | 3.3–3.6 s |
| Memory, loaded and peak | 440 and 693 MB | 1,024 and 1,629 MB |
| Silence or hiss | Nothing invented | Nothing invented |

The eight errors were "meri meeting" heard as a name, and "jaga dena" (wake me) heard as "jagah dena" (give space). The model cannot report the spoken language, so SAM looks for common Hindi words to choose the language of her answer.

### Speech output

| | Kokoro `hf_alpha` | Kokoro `hf_beta` | Piper `priyamvada` |
|---|---|---|---|
| Load time | 1.1 s | 1.1 s | 0.6 s |
| Peak memory (whole process) | 597–705 MB | 577–659 MB | 289–385 MB |
| Time until the first sentence is ready | 0.5–1.0 s | 0.5–0.8 s | 0.1 s |
| Generation time per second of audio | 0.13–0.18 s | 0.13–0.18 s | about 0.02 s |

With the computer busy, Kokoro took up to about twice as long.

### Everything else

- Voice adds no measurable cost while idle: SAM started in 0.2 s, used 32 MB, and used no CPU over 5 seconds, the same as v0.3.2.
- Stopping playback took about 70 ms on the real speaker.
- Unloading returns the memory (about 90–125 MB remains for the loaded libraries).

Repeat it with `python tools\voice_benchmark.py --out results.json --wav-dir data\voice_test`. Add `--samples DIR` to score your own recordings.

## Known limits

- **Real Hinglish is not reliable yet.** In the first real test on 2026-12-24, one of three spoken commands kept its meaning. Hinglish is also weak with perfect synthetic sound, so the `small` model itself is the main suspect.
- **English words in Hinglish come back in Devanagari** and are often misspelled. Review the text before using it.
- **Hinglish typed in Latin letters** (`kaise ho`) is spoken with English pronunciation. Devanagari sounds better.
- Only Devanagari and Latin letters can be spoken. Emoji are skipped, and other scripts are refused with a clear message.
- There is a short pause between sentences because each one opens the speaker again.
- Enter-to-stop works on Windows only.
- Device names can be cut to 31 characters, because Windows' older audio interface is used.
- GPU speech recognition is untested. It needs about 700 MB of extra NVIDIA libraries.

## Troubleshooting

| Message | What to do |
|---|---|
| `is not ready. Missing: ...` | Run the setup commands above |
| `Not enough free memory` | Close a browser or another large app, then try again |
| `The microphone could not be opened` | Check Windows Settings > Privacy & security > Microphone, including "Let desktop apps access your microphone" |
| `No microphone named ...` | Run `sam voice devices` and copy the name into `voice.input_device` |
| Hindi appears in Urdu script | Set `voice.stt.model` to `small` |
| `The text arrived as '?' marks` | Set `$OutputEncoding` as shown in the README |

## Open checks

These need a person and are still open or only partly done:

1. **Real speech accuracy.** The benchmark used computer-generated speech, which is cleaner than a real voice in a real room.
2. **Listening check.** One person listened to the voices on 2026-12-24 and chose Kokoro `hf_beta`. Nobody has judged longer speech.
3. **More real microphone use.** `sam voice listen` recognized one short English recording from a real microphone, with a mistake in one phrase. Hindi, Hinglish, unplugging, and blocked permission are not tested yet.
