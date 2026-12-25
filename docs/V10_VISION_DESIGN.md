# SAM V10: Vision, Awareness, and Connected Devices — Design

SAM can look at the screen, a window, a picture, a document, or a camera picture **when the user
asks**, say what stands there, and help with errors. There is no loop, no timer, and no background
thread that looks at anything.

## 1. Completion gate

Checked on 2026-12-25 on `feature/v9-pc-automation` (`ab9af3b`) by running the code, not by reading
documents: 2,190 tests passed, 4 skipped, 0 failed in 55 test files; Ruff, Bandit, and `pip check`
clean; `sam health` reports 8 healthy modules. V9 is complete and stable. It is not released yet,
which does not stop V10: V9 was built on an unreleased V8 in the same way.

## 2. Technology

Chosen by running it on the target computer (Core Ultra 9 275HX, RTX 5060 Laptop 8 GB, 16 GB RAM,
Windows 11), where often only 1 to 3 GB of memory is free.

| Need | Chosen | Why | Not chosen |
| --- | --- | --- | --- |
| Take a picture of the screen | GDI (`BitBlt`, `PrintWindow`) through `ctypes` | Part of Windows, one picture per call | Capture streams: made for video |
| Text in English | `Windows.Media.Ocr` | Part of Windows, no download, under a second | see below |
| Text in Hindi | Tesseract 5 (`hin+eng`), **if the user installs it** | Apache-2.0, own process, gives confidence, about 21 MB | Windows has no Hindi text recognition |
| Pages of a PDF | `Windows.Data.Pdf` | Part of Windows | PyMuPDF (AGPL), poppler |
| Parts of a window | UI Automation | Real names from the program, not a guess from pixels | Finding buttons in pixels |
| Office documents | The reader from V9 (`ooxml.py`) | Exists and is tested | Office automation |
| Describe a picture | Gemma 4 E4B, which SAM already uses, plus its picture file (`mmproj`), **if the user installs it** | No second large model; Apache-2.0 | Qwen3-VL 4B (another 3 GB), SmolVLM2 and Moondream (no Hindi) |
| Camera | `Windows.Media.Capture` | Part of Windows, obeys its privacy settings | OpenCV |

Other text recognition that was looked at: RapidOCR with PP-OCRv5 (Apache-2.0, has a Devanagari
model of 8 MB, but pulls in OpenCV, Shapely, and more), EasyOCR (needs PyTorch), Surya (1.4 GB and
a restricted licence for its weights), and the Windows AI text recognition (needs an NPU of a
Copilot+ computer). `TextReader` is an interface, so any of them can be added.

**Nothing is downloaded by SAM.** Without the optional parts she says what she cannot do.

Known limits of the choice: Windows text recognition gives **no confidence values**, so SAM says
that the confidence is unknown instead of inventing a number. Microsoft documents the interface for
packaged programs; it works here without a package, but that is not promised.

## 3. Architecture

```
user's words ──> vision/requests.py (fixed rules) ──┐
sam vision …  ──────────────────────────────────────┤
                                                    v
                        pc_control/engine.py: permission, plan, yes, audit log
                                                    v
        vision/actions.py  screen.* · documents.read · camera.* · phone.* · home.*
                                                    v
                vision/eyes.py  Eyes: the last look (RAM, 5 minutes), sign, readers
          ┌──────────────┬──────────────┬───────────┴──┬─────────────────┐
     capture.py     reading.py     troubles.py     elements.py       camera.py
     (GDI, one      (TextReader:   (errors: seen,  (window parts)    (one picture)
      picture)       Windows,       known, guess)
                     Tesseract)
          └──────────────┴── worker.py ──> worker.ps1 (own process per job) ──┘

        conversation/engine.py  explains the text with the local model, as untrusted material
```

- **One gate.** Everything runs through the V9 `ActionEngine`. There is no second permission
  system. New permissions, all off: `screen`, `input`, `camera`, `phone`, `home`.
- **Own process for untrusted files.** Pictures and PDFs are opened by a helper process that is
  limited to 1.5 GB, has a time limit, and is ended after each job. A picture that claims a huge
  size is refused from its header.
- **No model decides.** What the user asks for is found by fixed rules. Text from the screen, a
  picture, or a document is given to the model as material with a warning. Nothing in it can start
  an action, and nothing a model writes is executed.
- **Memory.** The model for pictures is loaded only for a question about a picture. The normal
  model is unloaded first, so there are never two large models at once.

### Confidence

| Where it comes from | What SAM says |
| --- | --- |
| UI Automation | the program itself reports it |
| Tesseract | its own average, in percent |
| Windows text recognition | unknown, with a note when the letters are very small |
| A model, for an unknown error | "this is only my guess" |

## 4. Plan

| Part | Content | Verified by |
| --- | --- | --- |
| V10.1 | Interfaces, helper process, permissions | damaged, huge, and wrong files; timeout; stop |
| V10.2 | Screen, window, and copied picture | windows made by the tests |
| V10.3 | Text, order, confidence, copy, export | pictures made by the tests |
| V10.4 | Parts of a window; press and fill with a typed yes | a real test window |
| V10.5 | Pictures, PDF, Office documents | files made by the tests |
| V10.6 | Known errors, what was seen, what is a guess | pictures of errors made by the tests |
| V10.7 | One camera picture after a typed yes | a stand-in, and one picture with a real webcam |
| V10.8 | Phone over ADB, paired by the user | a stand-in; needs a phone and ADB |
| V10.9 | Home Assistant in the home network | a stand-in; needs the user's server |
| V10.10 | Conversation, avatar, PC control, documents | all tests, review, measurements |

## 5. Use

```powershell
.\sam vision on                       # SAM may take one picture when you ask
.\sam vision read                     # Text of the front window; add --copy or --export FILE
.\sam vision read "C:\full\path.pdf" --pages 1-5
.\sam vision ask "what does this error mean?" copied
.\sam vision parts                    # Buttons and fields of the front window
.\sam vision camera                   # Needs: .\sam pc allow camera, and a typed yes
.\sam vision off                      # Takes back screen, input, and camera
```

In a conversation: "look at my screen", "what does this error mean?", "look at the copied picture",
"meri screen dekho", "यह एरर क्या है", "forget the picture".

Permissions are given with `.\sam pc allow AREA`: `screen` (look), `input` (press a button, fill in a
field), `camera`, `phone`, `home`, and `documents` from V9 (read files in allowed folders).

### Optional parts

SAM never downloads these. She says what is missing.

| Part | For | How |
| --- | --- | --- |
| Tesseract 5 with Hindi | Hindi in pictures | Install it with the Hindi language data. SAM finds it in its usual folder or on `PATH`. |
| Picture part of the AI model (560 MB) | Describing pictures without text | `gemma-4-e4b.mmproj.gguf` next to the model in `data/models/chat` |
| ADB | A phone | The SDK Platform Tools of Google |
| Home Assistant | Lights, switches, sensors, scenes | Your own server in your network |

### Phone

There is no SAM app for Android. SAM uses ADB, which the owner of the phone has to turn on (USB
debugging) and to allow on the phone itself. Then `.\sam phone pair` allows it on SAM's side as well.
She has five fixed jobs: list, status, send a file, fetch a file (only from Downloads), and show a
notification. `.\sam phone remove NAME` takes the pairing back.

### Smart home

`.\sam home connect ADDRESS` asks for an access key of Home Assistant and stores it encrypted by
Windows. SAM searches no network and refuses addresses outside the home network. She uses only
devices that you add with `.\sam home allow DEVICE`. A light needs a yes, a switch or scene a typed
yes. Locks, alarms, doors, heaters, and similar things are refused, also inside a group or scene and
after a new name on the server. SAM knows them only by their names, so a heater that is called
"plug 3" is not noticed. For your own automation, use the actions `home.switch` and `home.scene` in a
workflow of V9. `.\sam home disconnect` deletes the key and the list.

## 6. Protection

- **Looking** needs the `screen` permission and your request, each time. A line in the terminal and
  an eye next to the avatar show it. SAM's own window is never in the list.
- **The picture and its text** stay in memory for five minutes or until "forget the picture". They
  are not written to the disk, the log, or the memory of V3, and nothing is sent anywhere. What SAM
  told about them leaves the conversation when you say that, or with your next message after the
  five minutes.
- **Passwords:** password fields are never read. Recognized passwords and keys are hidden before a
  model sees the text. This cannot find every secret.
- **Pressing and filling in** need the `input` permission and a typed yes for exactly this button in
  exactly this window. The yes is void if the window has another title or dialog by then, and for a
  sensitive label also if any text in it changed. A label that often pays, deletes, sends, or
  installs gets an extra warning.
  Terminals, editors, the Explorer, browsers, password managers, and security settings are blocked.
- **The camera** is off by default. It needs its own permission and a typed yes; a spoken request is
  never enough. It lives in a process of its own that is ended after one picture, after a minute, or
  when SAM ends.
- **People:** SAM does not recognize anybody and does not guess feelings, age, origin, religion, or
  health.
- **Text in a picture is not a request.** SAM's rules read only what the user says. The words from a
  screen are also removed from what SAM remembers of the conversation.
- **Unknown files** are opened in a separate process with limits for memory and time.

## 7. Limits

- Without Tesseract, Hindi is read only where a program reports its own text, not in pictures.
- Windows gives no confidence for English text, so SAM cannot say how sure it is.
- Whether a press had the wanted effect, only the window shows. SAM says so.
- Windows that forbid pictures of themselves stay unreadable. Games may report no buttons.
- An optional cloud model for pictures is not built. A later one would need its own permission.
- If SAM runs in the terminal of an editor such as VS Code, she does not see that editor's windows.
- Of a scan with several pages in one TIFF file, only the first page is read. SAM says so.
- The errors that SAM explains without a model are a short list. Everything else is called a guess.
- The avatar's eye is a sign, not a protection against other programs on the computer.
