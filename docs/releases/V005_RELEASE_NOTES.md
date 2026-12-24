# SAM V5 (`v0.5.0`) — Wake Word & Voice Activation: Release Notes

Tested on Windows 11 with Python 3.12: 625 automated tests passed, 3 skipped, 0 failed.

## What is new

- Say "Hey Samriddhi" or "SAM" to start a voice command, fully offline.
- `sam voice standby` shows at all times whether the microphone is on.
- `M` mutes by closing the microphone.
- Turn phrases on or off, or add your own, with `sam voice wake`.

Setup, results, and limits are in the [V5 design](../V5_WAKE_WORD_DESIGN.md).

## Before you upgrade

- The wake word is off until you turn it on. Nothing else changes.
- Existing settings and memories work unchanged.
- It needs one more package (`sherpa-onnx`) and one 33 MB model. Both are optional.

## Not fully tested

- With a real microphone, one person woke SAM with both phrases. Missed calls and mistaken wake-ups were not counted.
- An hour of normal use and unplugging the microphone during standby. See the [open checks](../V5_WAKE_WORD_DESIGN.md#open-checks).

## Known limits

- Loud noise or distance can stop SAM from hearing the phrase.
- "SAM" woke her by mistake about 1.8 times per hour of non-stop synthetic talk. "Hey Samriddhi" did not.
- She does not recognize who is speaking.
- She cannot answer questions yet. That comes with `v0.6.0`.

To go back, check out tag `v0.4.0`.
