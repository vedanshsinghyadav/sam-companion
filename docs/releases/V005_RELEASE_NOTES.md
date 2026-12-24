# SAM V5 (`v0.5.0`) — Wake Word & Voice Activation: Release Notes

> **Draft.** Nothing is tagged, pushed, or released. The program still reports `0.3.2`, and V4 is not released either.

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

## Must be done before release

1. Test with a real microphone and voice, including mute, unplugging, and a blocked microphone.
2. Measure false wake-ups during an hour of normal use.
3. Finish the V4 [open checks](../V4_VOICE_DESIGN.md#open-checks).
4. Approve merging V4 and V5, the version number, the tag, and the push.

## Known limits

- Loud noise or distance can stop SAM from hearing the phrase.
- "SAM" woke her by mistake about 1.8 times per hour of non-stop synthetic talk. "Hey Samriddhi" did not.
- She does not recognize who is speaking.
- She cannot answer questions until she has an AI brain.
