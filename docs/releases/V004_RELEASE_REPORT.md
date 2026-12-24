# SAM V4 (`v0.4.0`) — Voice Foundation: Release Report

## What is new

- `sam voice listen` records only between two presses of Enter and recognizes Hindi or English offline.
- `sam voice say` speaks Hindi, English, or mixed text offline. Enter stops it.
- `sam voice status` and `sam voice devices` show what is ready without opening a microphone.

Audio is never saved. The speech engines and models are optional; see the [V4 design](../V4_VOICE_DESIGN.md) for setup and measured results.

## Verification

| Check | Result |
|---|---|
| `pytest` on Windows 11, Python 3.12 | 356 passed, 3 skipped, 0 failed |
| `ruff` | Clean |
| `bandit` | 1 medium and 2 low known findings in `tools/`, none in `src/` |

Accuracy was measured with computer-made speech. With a real microphone, one short English recording was recognized, with a mistake in one phrase.

## Known limits

- SAM cannot answer yet. That comes with `v0.6.0`.
- Real-voice accuracy, unplugging the microphone, and blocked permission are not tested. A microphone that disappears while recording may show a technical error; `v0.5.0` handles it.
- Open V3 findings A-14, A-15, A-16, A-20, and A-21 remain. A-15 is fixed in `v0.5.0`.

## Upgrade

Existing settings and memories work unchanged. To go back, check out tag `v0.3.2`.
