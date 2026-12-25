# SAM V9 (`v0.9.0`) — PC Intelligence & Automation: Release Notes

Tested on Windows 11 with Python 3.12: 2,189 automated tests passed, 5 skipped, 0 failed. One of the skipped tests was run separately and passed.

## What is new

- SAM can look at this PC, open and close apps, sort files, write documents, use websites, run project tests, and run your own workflows.
- Everything is off until you allow it, area by area, folder by folder, and app by app. Start with `.\sam pc on`.
- Every change is shown first and needs your yes to exactly that. Only opening apps can go without, if you turn that on. Bigger changes need a typed yes.
- Files are never overwritten or deleted permanently. Moves, copies, and new files can be undone.
- `.\sam pc history` shows everything SAM did.
- In a spoken conversation, "mic off" really closes the microphone, and "chup" ends the conversation.

Setup, protection, and limits are in the [V9 design](https://github.com/vedanshsinghyadav/sam-companion/blob/v0.9.0/docs/V9_PC_AUTOMATION_DESIGN.md).

## Before you upgrade

- Existing settings, memories, voice, and avatar work unchanged. PC control stays off.
- There is no new package and nothing to download. PDF export and SAM's browser window use Microsoft Edge.
- Restart SAM in windows where it is already running.

## Not fully tested

- Real websites. The browser was tested with a website on the same computer.
- Most requests by voice. Opening apps was tried with a real voice.
- npm and Node projects, moving files between two drives, and switching a real startup app.

## Known limits

- Code of a project that you allow to run has all your Windows rights. Allow it only for projects you trust.
- Only common wordings are understood.

To go back, check out tag `v0.8.0`. If you allowed SAM to use websites, first set `network_mode` back to `offline` in your settings, because v0.8.0 refuses any other value.
