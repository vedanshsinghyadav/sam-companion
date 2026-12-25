# V10 Vision, Awareness & Connected Devices — Status Report

Complete on `feature/v10-vision`, built on V9, which is released. Pushed, not merged or released. State on 2026-12-25.
"Stand-in" means a program made for the tests that answers like the real thing.

## 1. Result per milestone

| Milestone | Status | Basis | Not tested |
|---|---|---|---|
| V10.1 Architecture | PASS | Damaged, huge, and wrong files, timeouts, stops, too little memory | Other PCs |
| V10.2 Screenshots | PASS | Real windows made by the tests | Everyday programs, more than one screen |
| V10.3 Text recognition | PASS for English | Real Windows text recognition | **Hindi in pictures:** only with a stand-in for Tesseract |
| V10.4 Parts of a window | PASS | A real test window was read, pressed, and filled | Pressing in everyday programs |
| V10.5 Pictures and documents | PASS for text | PDF, pictures, Office, and text files made by the tests | **Describing a picture without text:** only with a stand-in |
| V10.6 Errors | PASS | Known errors, Windows codes, and the real AI model on made-up errors | Real installers |
| V10.7 Camera | PASS for one picture | One picture with the real webcam, in 4 seconds; refused without a yes; the sign was on for the whole time; the helper was gone afterwards | How good the picture is, reading text from it, other cameras |
| V10.8 Android | **NOT TESTED** with a real phone | Built; stand-in for ADB | Everything on a real phone |
| V10.9 Smart home | **NOT TESTED** with a real server | Built; stand-in for Home Assistant | A real server and real devices |
| V10.10 Integration | PASS, except the parts above | Full suite, scans, measurements, review | A spoken request by a person, the avatar's eye judged by a person |

## 2. Features

See the [changelog](../../CHANGELOG.md) and the [design](../V10_VISION_DESIGN.md#5-use).

## 3. Technology

Text recognition, PDF pages, window parts, and the camera come with Windows. The reasons, and what
was not chosen, stand in the [design](../V10_VISION_DESIGN.md#2-technology).

## 4. Models and licences

No new model or package was installed. The existing Gemma 4 E4B (Apache-2.0) explains text. Two parts
are optional, and SAM never downloads them:

- Picture part of Gemma 4 E4B: Apache-2.0, 560 MB.
- Tesseract 5 with Hindi: Apache-2.0, about 21 MB.

## 5. Changed files

New: `src/sam/vision/`, `src/sam/devices/`, `src/sam/cli/vision_cli.py`, and four test files.
Extended: PC control (five permissions), conversation (pictures, quotes), avatar (the eye), config.

| Content | Commit |
|---|---|
| Vision, phone, smart home, and tests | ef84e8a |
| One test that still used an old name | e34ab1e |
| What the review found | 5811c69 |

`ef84e8a` was committed with one failing test. `e34ab1e` repairs it. The documents follow in a later
commit.

## 6. Tests

2,525 passed, 0 failed, 4 skipped, over 59 files. V9 had 2,190 passed. No earlier test was weakened;
the one that names the version was updated. All of SAM is covered to 92%. The new code is covered to
90–100% per file, except `capture.py` (71%) and `vision_cli.py` (52%), which partly need a real
screen, camera, or phone. Ruff, Bandit, `pip check`, and `pip-audit` report nothing.

## 7. Security and privacy

Four AI reviewers tried to break the code; no independent person has reviewed it. They reported 37
points, some of them twice. All were handled. The most important:

- A lock or heater could be switched through a scene, a group, or after a new name.
- Names of buttons from a window could get into the log on the disk.
- Words from a window or camera picture stayed in the conversation, also after "forget the picture".
- A yes for a button stayed valid when the window asked something else by then.
- Normal talk such as "explain the display property in CSS" started a look.
- Some errors got a wrong explanation that sounded certain.
- Every real read with Tesseract would have failed.

In a trial with the real AI model, instructions planted in a screen text were not followed. This does
not prove that a model can never be fooled. What protects the user is that nothing a model says can
start an action.

## 8. Measurements

On the target computer with about 6 GB of free memory, with test windows and files.

| What | Time (median) | Memory of the helper (peak) |
|---|---|---|
| Picture of one window | 0.01 s | none |
| Look at a window: picture, text, parts | 0.51 s | 248 MB |
| Parts of a window | 0.44 s | 114 MB |
| PDF with two pages | 1.00 s | 350 MB |
| Answer of the AI model about a text, once it is loaded | 0.6–1.4 s | — |
| First answer, with loading the model | about 7 s | — |

After a job the helper is gone. SAM herself grew by 4 MB. While idle there was no measurable use of
the processor, no helper, and no memory used on the graphics card. Starting SAM takes 4–15 ms and
loads no vision code. The picture part of the model was not measured, because it is not installed.

## 9. V6, V8, and V9

- **Conversation:** Requests in English, Hindi, and Hinglish work with the real model, typed.
- **Avatar:** The eye shows during a look. Tested by numbers, not judged by a person.
- **PC control:** Every look, press, camera picture, and device goes through the same permission, yes,
  and log.

## 10. Android and smart home

Both are frameworks. There is no SAM app for Android; a phone needs ADB and USB debugging. SAM
claims no compatibility with a phone or device until it was tried.

## 11. Known limits

See the [design](../V10_VISION_DESIGN.md#7-limits). Also: when it answers in Hindi, the AI model
sometimes speaks to the user in the feminine or masculine form without knowing which is right.

## 12. Left for later

An optional cloud model for pictures, an Android app, reading all pages of a TIFF file, and text
recognition of Hindi without Tesseract.

## 13. Ready for a release?

Not yet:

1. Merge the released V9 from `main` into this branch.
2. Try "look at my screen" by voice.
3. Try a phone and a smart home, or name both as untested in the release notes.
