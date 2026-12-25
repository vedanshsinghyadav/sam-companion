# SAM V10 (`v1.0.0`) — Vision, Awareness & Connected Devices: Release Notes

Draft. V10 is not released yet.

## What is new

- Say "look at my screen", and SAM looks once, reads the text, and explains it or the error in it.
- She reads pictures, PDF, Office, and text files. The text can be copied or exported.
- She can press a button or fill in a field of an app after your typed yes.
- She can take one camera picture after your typed yes.
- An Android phone (over ADB) and a Home Assistant server can be connected.
- Everything is off until you allow it. Pictures are never saved and never leave your computer.

Setup, protection, and limits are in the [V10 design](../V10_VISION_DESIGN.md).

## Not tried with the real thing yet

The quality of a camera picture, a phone, a smart-home server, Hindi in pictures, and describing pictures
without text. The last two need optional parts that SAM does not download.

## Before you upgrade

- Existing settings, memories, voice, avatar, and PC control work unchanged.
- No new package and no download.

To go back, check out the previous tag. Remove the settings `pc.phones` and `pc.home` and the new
permissions first, because older versions do not know them.
