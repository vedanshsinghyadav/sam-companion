# SAM V7 (`v0.7.0`) — Emotional Intelligence & Adaptive Personality: Release Notes

Tested on Windows 11 with Python 3.12: 1325 automated tests passed, 3 skipped, 0 failed.

## What is new

- SAM notices clear signs of joy, sadness, frustration, worry, confusion, uncertainty, and tiredness in Hindi, English, and Hinglish, and fits her words and the pace of her voice to them.
- Modes that differ audibly, such as `teacher`, and modes of your own: `sam companion`, "teacher mode" in a conversation, or `/mode` in `sam chat`.
- "Forget that …" deletes a saved note after a yes, and preferences you asked SAM to remember are known in every conversation.
- "Who are you?", "Are you human?", and "Which AI model are you?" have fixed, honest answers.
- Clear signs that somebody is in danger get a fixed answer with the helplines 14416 (India) and 112.

Moods are guesses. They are never saved, logged, or sent, and `sam companion set notice_feelings off` turns them off. Results and limits are in the [V7 design](../V7_EMOTIONAL_DESIGN.md).

## Before you upgrade

- Existing settings and memories work unchanged. There is nothing new to download.
- Restart SAM in windows where it is already running.

## Not fully tested

- Whether the answers and the pace feel right has not been checked systematically with real people.
- Interrupting SAM with a real voice, and an hour of normal use (open since V6).

## Known limits

- **SAM is not a safe way to detect that somebody is in danger.** Hints are often missed.
- Feelings that are not named openly are mostly missed: 34 of 168 were found in unseen messages. The tone of your voice is not used.
- Some answers still sound like a helpline.
- Unusual wordings of "which model are you?" can miss the fixed answer.
- The AI model can invent facts, quotes, and poems.

To go back, check out tag `v0.6.0`.
