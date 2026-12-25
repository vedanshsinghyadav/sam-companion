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
| A model | "This is my guess" |

## 4. Plan

| Part | Content | Verified by |
| --- | --- | --- |
| V10.1 | Interfaces, helper process, permissions | damaged, huge, and wrong files; timeout; stop |
| V10.2 | Screen, window, and copied picture | windows made by the tests |
| V10.3 | Text, order, confidence, copy, export | pictures made by the tests |
| V10.4 | Parts of a window; press and fill with a typed yes | a real test window |
| V10.5 | Pictures, PDF, Office documents | files made by the tests |
| V10.6 | Known errors, what was seen, what is a guess | pictures of errors made by the tests |
| V10.7 | One camera picture after a typed yes | a stand-in; the real camera needs the user |
| V10.8 | Phone over ADB, paired by the user | a stand-in; needs a phone and ADB |
| V10.9 | Home Assistant in the home network | a stand-in; needs the user's server |
| V10.10 | Conversation, avatar, PC control, documents | all tests, review, measurements |
