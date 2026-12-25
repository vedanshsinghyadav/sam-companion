# SAM V10 (`v1.0.0`) — Vision, Awareness & Connected Devices: Release Notes

Tested on Windows 11 with Python 3.12: 2,525 automated tests passed, 4 skipped, 0 failed.

The version is called 1.0.0 because it is the tenth one. It does not mean that everything is finished; see "Not fully tested".

## What is new

- Say "look at my screen", and SAM looks once, reads the text, and explains it or the error in it.
- She reads pictures, PDF, Office, and text files. The text can be copied or exported.
- She can press a button or fill in a field of an app after your typed yes.
- She can take one camera picture after your typed yes.
- An Android phone (over ADB) and a Home Assistant server can be connected.
- Everything is off until you allow it. Pictures are never saved and never leave your computer.
- The README is new and shows how to install and use SAM.

Start with `.\sam vision on`. Setup, protection, and limits are in the [V10 design](https://github.com/vedanshsinghyadav/sam-companion/blob/v1.0.0/docs/V10_VISION_DESIGN.md).

## Not fully tested

- **Phone and smart home:** only with stand-ins, never with a real phone, server, or device.
- **Hindi in pictures and describing pictures without text:** only with stand-ins. They need optional parts that SAM does not download.
- **Camera:** one real picture worked. Its quality was not checked.
- **By voice:** asking SAM aloud to look at the screen was not tried.
- **Pressing buttons:** only in a test window, not in everyday programs.

## Before you upgrade

- Keep a copy of `config\local_config.json` if you may want to go back.
- Existing settings, memories, voice, avatar, and PC control work unchanged.
- There is no new package and nothing to download.
- Restart SAM in windows where it is already running.

To go back, check out tag `v0.9.0` and put your copy of the settings back. V9 refuses settings that V10 has added.
