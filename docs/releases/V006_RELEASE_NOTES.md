# SAM V6 (`v0.6.0`) — Conversation Engine: Release Notes

Tested on Windows 11 with Python 3.12: 1013 automated tests passed, 3 skipped, 0 failed.

## What is new

- `sam chat` holds a typed conversation in Hindi, English, or Hinglish.
- `sam voice standby` holds a spoken one: follow-up questions need no wake phrase, and a wake phrase interrupts SAM.
- Answers come from an AI model on your own computer. There is no cloud service and no paid API.
- SAM can remember a note, but only after you say yes. Logins and card numbers are refused.
- SAM starts to speak about 3-4 s after you stop, instead of 9 s before (simulated conversation, RTX 5060 Laptop).

Setup, results, and limits are in the [V6 design](../V6_CONVERSATION_DESIGN.md).

## Before you upgrade

- Existing settings and memories work unchanged.
- Answers need an optional download of about 5 GB: Gemma 4 E4B and `llama-server`. Nothing is downloaded without your yes. Without it SAM says that she cannot answer.
- The tested setup used 2.9 GB of graphics memory and 3.2 GB of RAM.

## Not fully tested

- One short conversation with a real voice worked. Interrupting SAM with a real voice, on speakers or headphones, is not verified.
- An hour of normal use.

## Known limits

- Answers can be wrong. SAM has no internet, does not know the weather, and cannot control the computer.
- Without headphones, SAM's own voice can hide yours when you interrupt her.
- Speech recognition makes mistakes, mostly in Hindi, Hinglish, and very short messages.
- Anyone near the microphone can continue a conversation.

To go back, check out tag `v0.5.0`.
