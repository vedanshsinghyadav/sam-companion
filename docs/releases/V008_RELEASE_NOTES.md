# SAM V8 (`v0.8.0`) — Lightweight 2D Avatar: Release Notes

Tested on Windows 11 with Python 3.12: 1511 automated tests passed, 3 skipped, 0 failed.

## What is new

- A small 2D figure of SAM on the desktop. She blinks, looks around, and shows ten expressions that fit the mood.
- Her mouth moves with the sound of her voice.
- Signs show when SAM listens, thinks, is muted, or has a problem, and whenever the microphone is open.
- You can drag, resize, minimize, and close her. She takes no keyboard focus and remembers her place.
- Turn her on with `sam avatar on`, key `V` in standby, or `/avatar` in `sam chat`. Try `sam avatar show --demo` first.
- You can add your own character as one checked JSON file that cannot run code.

She needs 2 to 6% of one processor core and about 5 MB of RAM. She records nothing and never reads your screen or keyboard. Details are in the [V8 design](../V8_AVATAR_DESIGN.md).

## Before you upgrade

- Existing settings, memories, and voices work unchanged. The avatar is off until you turn it on.
- There is no new package and nothing to download.
- Restart SAM in windows where it is already running.

## Not fully tested

- A spoken conversation with the real AI model and the avatar together.
- Whether people read the expressions as intended, and how well the mouth fits by eye.
- Moving and resizing her by hand, several screens, and wireless headphones.

## Known limits

- Hindi, English, and Hinglish share one kind of mouth movement.
- Changed settings reach a running SAM only after a restart; moving and resizing work at once.
- The limits of V7 still apply.

To go back, check out tag `v0.7.0`.
