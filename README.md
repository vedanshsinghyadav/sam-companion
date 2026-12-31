<div align="center">

# SAM 

**A personal AI companion for Windows that lives on your own computer**

![Version](https://img.shields.io/badge/version-v1.1.0-blue)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6)
![Local](https://img.shields.io/badge/runs-locally-success)

<img src="docs/images/samriddhi.png" alt="SAM's avatar with a happy, a thinking, a surprised, and a calm face" width="640">

</div>

SAM talks with you in English, Hindi, and Hinglish, by typing or by voice. She can remember what you allow, help on your PC, and explain what is on your screen. She is warm and playful, says honestly when she disagrees, and never pretends to be a human.

- **Local:** Conversations, voice, and pictures are processed on your computer. No account, no paid service.
- **Permission first:** Microphone, screen, camera, and PC control are off until you turn them on.
- **Honest:** What has not been tested stands in [Known limits](#known-limits).

## What SAM can do

| | | Guide |
|---|---|---|
| **One window** | Chat, settings, notes, and permissions, opened with an icon on the desktop | [Control Center](docs/V11_CONTROL_CENTER_DESIGN.md) |
| **Talk** | Conversations by typing or voice, follow-up questions, interruptions | [Conversation](docs/V6_CONVERSATION_DESIGN.md) |
| **Listen and speak** | Offline speech, wake words such as "Hey Samriddhi" | [Voice](docs/V4_VOICE_DESIGN.md) · [Wake word](docs/V5_WAKE_WORD_DESIGN.md) |
| **Remember** | Encrypted notes, saved only after your yes | [Memory](docs/V3_MEMORY_DESIGN.md) |
| **Fit the mood** | Tone, pace, and modes such as `teacher` or `best_friend` | [Feelings and modes](docs/V7_EMOTIONAL_DESIGN.md) |
| **Show herself** | A small 2D figure on the desktop | [Avatar](docs/V8_AVATAR_DESIGN.md) |
| **Help on the PC** | Open apps, sort files, write documents, use websites, run workflows | [PC control](docs/V9_PC_AUTOMATION_DESIGN.md) |
| **See** | Read the screen, pictures, and PDFs once when you ask, and explain errors | [Vision](docs/V10_VISION_DESIGN.md) |
| **Connect** | An Android phone and a Home Assistant server *(not tried with real devices yet)* | [Devices](docs/V10_VISION_DESIGN.md#5-use) |

![Home, Personality, Voice, and Permissions in the Control Center](docs/images/control-center.png)

## Install

You need Windows 11, Python 3.12, and Git. The voice and the AI model are optional.

**1. Get SAM**

```powershell
git clone https://github.com/vedanshsinghyadav/sam-companion.git
cd sam-companion
& ".\Install SAM.cmd"
```

It asks before it downloads the two or, with voice, six Python packages, and puts SAM on the desktop and in the Start menu. No administrator rights are needed. Then double-click **SAM**.

**2. Add an AI model, so that she can answer** (about 5 GB)

```powershell
.\.venv\Scripts\python.exe tools\get_chat_model.py runtime-cuda gemma-4-e4b
```

This is for NVIDIA cards; use `runtime-vulkan` for others. If you already run Ollama or LM Studio, SAM can [use that instead](docs/V6_CONVERSATION_DESIGN.md#setup-optional).

**3. Add a voice** (about 900 MB)

```powershell
.\.venv\Scripts\python.exe tools\get_voice_models.py whisper-small kokoro wake-word
```

Then press "Start listening" in the window and say "Hey Samriddhi". Use headphones, or SAM may hear herself.

The two download tools list every file and its size, wait for your `yes`, and check each file. SAM herself downloads nothing, except an update when you press the button for it.

## Try it

The window is enough for daily use. A terminal is needed for downloading models, backups of your notes, and workflows of your own. Run these in the project folder; `.\sam --help` shows everything.

| Command | What it does |
|---|---|
| `.\sam app` | Open the window. `.\sam app install` makes the icons, `.\sam app uninstall` removes them |
| `.\sam chat` | Talk by typing. `/quit` ends, `Ctrl+C` stops an answer |
| `.\sam voice standby` | Talk by voice. `M` closes the microphone, `Q` quits |
| `.\sam avatar on` | Show her figure in conversations |
| `.\sam memory init` | Create the encrypted memory |
| `.\sam memory backup` | Save an encrypted copy of your notes, with a passphrase of your own |
| `.\sam pc on` | Allow PC control; then allow single areas, folders, and apps |
| `.\sam vision on` | Let her look at the screen when you ask |
| `.\sam pc history` | See everything she did on the PC |
| `.\sam pc revoke` | Take back every permission |

Things you can say or type:

- "Explain photosynthesis like I'm ten."
- "Yaad rakhna ki mera exam Monday ko hai."
- "Open Notepad" · "mera laptop slow kyun hai" · "organize my downloads"
- "Look at my screen" · "what does this error mean?" · "meri screen dekho"

## Privacy and safety

- **Nothing runs in secret.** SAM works only while you keep her open. A sign shows when the microphone is open, or when she looks at the screen or uses the camera. With the window closed, the icon by the clock gets a yellow dot.
- **Sound and pictures are not saved,** and nothing is uploaded. Websites open only if you allow them.
- **Every change on the PC is shown first** and needs your yes to exactly that. Only opening apps can go without, if you choose so. Files are never overwritten or deleted permanently.
- **The AI model can't start actions.** Neither can text in a file, a website, or a picture.
- **Updates come only when you press the button.** They are checked and tried first, and you can go back.
- **Notes are encrypted** with AES-256-GCM, and the key is protected by your Windows account.
- **She recognizes no faces** and guesses no feelings from pictures.

No software is perfectly secure. Details: [Security](docs/SECURITY_POLICY.md) · [Privacy](docs/PRIVACY_POLICY.md)

## Known limits

- The AI model is small and can be wrong. Do not rely on it for medical, legal, or financial decisions, or in an emergency.
- Not tried with the real thing yet: an Android phone, a smart home, Hindi text in pictures, and describing photos. Asking her by voice to look at the screen is also untested.
- The window is in English and works poorly with screen readers. Updating from GitHub to a newer version was tested only with stand-ins.
- Voice was tested by few people. Without headphones she can hear herself.
- `.\sam` does not work in a folder whose name contains `%`, `^`, or `;`. Hindi letters and spaces are fine.
- Tested on one computer: Windows 11, 16 GB of memory, NVIDIA RTX 5060 with 8 GB.

Each guide lists its limits and measurements.

## If something goes wrong

| Problem | Solution |
|---|---|
| Something does not start | `.\sam diagnose`, `.\sam chat status`, or `.\sam voice status` says what is missing |
| SAM does not open, or not well | Open it again: after two crashes it starts carefully. The System page writes a report |
| Settings are damaged | `.\sam config --reset` makes a backup and starts with the defaults |
| A change of the memory did not finish | `.\sam memory status` says which one: see [the three cases](#an-unfinished-change-of-the-memory) |
| A file of the memory is missing | Put the file back into `data/memory`, or restore a backup: `.\sam memory restore FOLDER --confirm "RESTORE SAM MEMORY"` |
| Personality integrity error | `git checkout -- src/sam/personality/constitution.json` |
| Hindi turns into `?` when you pipe text | First run `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` |

### An unfinished change of the memory

SAM leaves everything as it is until you decide. `.\sam memory status` shows one of these under `recovery_artifacts`:

| It shows | What helps |
|---|---|
| `rotation_...` (changing the key) | `.\sam memory reconcile` finishes the change. No note is lost |
| `interrupted_restore_artifacts` | `.\sam memory restore-rollback --confirm "ROLLBACK SAM RESTORE"` brings back the notes from before |
| `interrupted_wipe` | `.\sam memory wipe --confirm "WIPE SAM MEMORY"` finishes deleting. The notes cannot be saved any more, except from a backup |

## For developers

SAM is written in Python and needs only `psutil` and `cryptography`; Windows does most of the rest.

```text
src/sam/
├── desktop/       window, starter, install, updates
├── settings/      every setting with its limits
├── core/          start-up, settings, modules, logging
├── personality/   the protected personality
├── monitoring/    processor, memory, battery, loaded models
├── memory/        encrypted notes, backup, wipe
├── voice/         microphone, speech, wake word
├── conversation/  sessions and the local AI model
├── companion/     moods and modes
├── avatar/        the 2D figure
├── pc_control/    permissions, actions, workflows, log
├── vision/        screen, text recognition, errors, camera
├── devices/       phone and smart home
└── cli/           commands
```

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\bandit.exe -r src -q -c pyproject.toml
```

| Document | About |
|---|---|
| [Changelog](CHANGELOG.md) · [Releases](https://github.com/vedanshsinghyadav/sam-companion/releases) | What changed in each version |
| [Roadmap](docs/VERSION_ROADMAP.md) · [Vision](docs/PRODUCT_VISION.md) | Where SAM is going, and why |
| [Architecture](docs/ARCHITECTURE.md) · [Blueprint](docs/SAM_MASTER_BLUEPRINT.md) | How SAM is built |
| [Personality](docs/PERSONALITY_CONSTITUTION.md) | Who SAM is, and what she never does |
| [Testing](docs/TESTING_STRATEGY.md) · [Git workflow](docs/GITHUB_WORKFLOW.md) | How versions are checked and released |

## License

There is no license file yet, so the usual copyright applies. The optional models and voice engines have their own licenses, which the guides name.
