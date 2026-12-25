# V8 — Lightweight 2D Avatar

SAM gets a face: a small 2D figure on the desktop that blinks, shows expressions, and moves her mouth while she speaks.

> **Status:** Released in `v0.8.0` ([notes](releases/V008_RELEASE_NOTES.md)).
> **Not verified:** a spoken conversation with a real person and the real AI model while the avatar is shown. See the [status report](releases/V8_STATUS_REPORT.md).

## Use

```powershell
.\.venv\Scripts\python.exe -m sam avatar show --demo   # Look at all faces and states
.\.venv\Scripts\python.exe -m sam avatar on            # Show her in `sam chat` and `sam voice standby`
.\.venv\Scripts\python.exe -m sam avatar set size 420  # Change one setting
```

Drag the figure to move it, turn the mouse wheel over it to resize it, and right-click it for a menu. `V` in standby and `/avatar` in the chat hide and show it. Size and place are remembered.

| Setting | Values | Default |
|---|---|---|
| `enabled` (`on` / `off`) | – | off |
| `character` | a name from `sam avatar status` | `samriddhi` |
| `size` | height 120 to 1000, at a Windows scale of 100% | 360 |
| `position` | `auto` (bottom right) or `X,Y` | `auto` |
| `always_on_top` | `on`, `off` | on |
| `click_through` | `on`, `off`. When on, the mouse cannot move or close the figure. | off |
| `animation` | `on`, `off`. When off, only the face and the signs change. | on |
| `idle_motion` | `on`, `off`: breathing, glances, small head movements | on |
| `lip_sync` | `on`, `off` | on |
| `intensity` | `subtle`, `balanced`, `expressive` | `balanced` |
| `performance` | `auto` (saves power in `eco` and `low_resource`), `smooth`, `saver` | `auto` |

In `gaming_focus` the avatar does not open. Turning the `avatar` module off removes it completely.

## Technology decision (`OQ-08`)

| Option | New download | Licence | Soft edges on the desktop | Verdict |
|---|---|---|---|---|
| **Windows layered window + GDI+ through `ctypes`** | none | Part of Windows | Yes, per pixel | **Chosen** |
| `tkinter` canvas | none | Python | No: jagged edges and a coloured fringe | Rejected |
| PySide6 (Qt) | 82 MB for the smallest package | LGPL-3.0 | Yes | Rejected: too large for one figure. Can return with a full desktop UI (`OQ-05`). |
| pygame-ce | small | LGPL-2.1 | No transparent windows of its own | Rejected |
| Live2D Cubism | SDK | Own licence, needed at a release | Yes | Rejected: licence |
| Sprite sheets | none | – | – | Rejected: every expression times every mouth shape needs its own picture |

The figure is drawn from **vector layers with target shapes**: each part has a normal outline and outlines for "closed", "smiling", and so on, which are mixed. Expressions, blinks, and mouth shapes can be combined freely and stay sharp at any size.

## How it works

```text
V4 speech, V5 states, V7 mood ─► SamApp ─► Avatar ─► window thread
                                                      │ animator: pose for this moment
                                                      │ character: checked JSON, no code
                                                      └ GDI+ ─► layered window
```

- **One thread, only while the avatar is shown.** No extra process. It sleeps between pictures and draws nothing while minimized.
- **It only listens.** It cannot change an answer, SAM's personality, or the microphone. If it fails, it closes and SAM goes on.
- **One avatar per SAM folder.** Windows releases the lock even after a crash.

### Expressions and states

A state decides the sign beside the figure, and the face only where that matters more than the mood.

| State | Comes from | Shows |
|---|---|---|
| Idle | standby, end of an answer | mood, or neutral |
| Listening | wake phrase, open microphone for a message | sign, attentive eyes |
| Thinking | recognition, waiting for the model | sign, thinking face |
| Speaking | first sound or first words | mood, moving mouth |
| Interrupted | speech was cut off | short surprise, then the next state |
| Muted | microphone muted | sign, neutral face |
| Error | SAM needs attention | sign, confused face |

A separate small sign shows whenever the microphone is open, also in standby and during an answer.

| Mood that V7 noticed | Face |
|---|---|
| Joy | Excited if you said it, Happy if it only sounds like it |
| Sadness | Sad if you said it, otherwise Concerned |
| Frustration, danger | Concerned |
| Worry, confusion, tiredness, mixed feelings | Calm: SAM does not copy your worry |
| Uncertainty | Thinking |
| Weak signs, nothing, or `notice_feelings` off | Neutral (danger still shows Concerned) |

The face fades back to neutral after the talk. The model's instructions are the same with and without the avatar.

### Lip-sync

The installed Kokoro voice reports no times for its sounds, so the mouth follows **loudness**, and the sharpness of the sound makes it wider or rounder. This works the same in every language but does not form exact letters. The movement starts 0.2 s after the sound is handed to Windows, which matches the measured delay of this laptop's speaker. Wireless headphones can be later.

In the typed chat there is no sound, so the mouth stays still.

## Characters

The built-in `samriddhi` was drawn for SAM and contains no material from others. It is one JSON file with paths, colours, and movements: [`character.json`](../src/sam/avatar/characters/samriddhi/character.json).

To add your own, copy it to `data/avatars/<name>/character.json`, change it, and run `sam avatar check <name>`. A file cannot run code, name other files, or open a connection. Unknown keys, wrong numbers, more than 1 MB, 400 shapes, or 20,000 points are refused, and a built-in name cannot be replaced.

## Privacy and safety

- The avatar opens no microphone, camera, network connection, or file besides its character, its lock, and SAM's settings.
- It never reads the screen, the keyboard, or other windows. It asks Windows only for the size of the screens and its own position, and for the place of the mouse when you open the menu.
- It stores and logs no mood and no spoken word.
- Windows libraries are loaded only from the Windows folder.

## Measurements

Core Ultra 9 275HX, Windows 11, size 360, 2026-12-25. Four measurements of 6 s each, one of 4 s when minimized.

| | CPU, of one core | Pictures per second |
|---|---:|---:|
| Idle | 2.3 to 5.5% | 12 |
| Speaking | 2.1 to 5.7% | 21 |
| Minimized | 0.4% | 0 |
| Idle, `saver` | 0 to 4.2% | 1 to 8 |
| Speaking, `saver` | 3.4 to 5.0% | 13 |
| Idle, animation off | 0.0% (once) | 0 |

- **The values vary** because Windows counts such short work roughly and uses fast and slow cores. All are below 0.25% of the whole processor. `saver` helps while idle; while speaking no saving could be measured.
- **RAM:** 4 to 5 MB more. **Opening:** 0.01 s.
- **GPU:** none in SAM's process. Windows itself puts the desktop together: its GPU load rose from about 1.4% to 2.4% when idle and to 4.1% while speaking.
- **100 times opened and closed:** no thread left, 3 more handles that did not grow after the 50th time, and 1.5 MB more RAM.
- **Voice:** in 35 pairs the time until the first speech differed by a median of 0.03 s, which is below the uncertainty of 0.05 s.
- **Mouth on the real voice:** 7 Hindi, English, and Hinglish clips. It was closed in every silent moment, open in every loud one, and followed the loudness with a correlation of 0.99 or more.

## Limits

- Windows only.
- Hinglish, Hindi, and English share one kind of mouth movement.
- Not tried with several screens or wireless headphones.
- Changed settings count for a running SAM only after a restart; moving and resizing work at once.
