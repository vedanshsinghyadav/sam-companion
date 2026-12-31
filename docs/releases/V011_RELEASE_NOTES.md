# SAM V11 (`v1.1.0`) — Performance, Control Center & Windows App: Release Notes

Tested on Windows 11 with Python 3.12: 2,769 automated tests passed, 13 skipped, 0 failed.

## What is new

- Double-click **SAM** on the desktop. Chat, voice, personality, avatar, AI models, notes, and permissions are all in one window.
- Every change counts at once, is checked, and is backed up. Anything that gives SAM more access asks you first.
- SAM starts faster and gives memory back: after speaking, 120 MB stay reserved instead of 867 MB.
- Updates come only when you press the button. SAM checks and tries them first, and you can go back.
- Nothing starts with Windows, and the microphone stays closed, unless you choose otherwise.

## Install or upgrade

New: get the project, then double-click `Install SAM.cmd`. It asks before each download.

From V10: get the new version of the project, then run `.\sam app install` once. Your settings, notes, and models stay. There is no new package.

## Not fully tested

- **Listening from the window** with a real person. The same code was used by voice before.
- **Updating from GitHub:** tested with real packages from this computer, and with stand-ins for GitHub.
- **`Install SAM.cmd`** on a computer without Python packages.
- **Screen readers** get little information from this window. The terminal commands work better with them.
- Other computers than the one SAM was made on.

The updates are not signed. See the [V11 design](https://github.com/vedanshsinghyadav/sam-companion/blob/v1.1.0/docs/V11_CONTROL_CENTER_DESIGN.md#7-install-update-go-back).

To go back, run `.\sam app uninstall` and check out tag `v1.0.0`. V10 can read the settings of V11.
