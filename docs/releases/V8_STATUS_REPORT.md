# V8 Lightweight 2D Avatar — Status Report

Complete on `feature/v8-avatar`, built on V7. State on 2026-12-25, before the release as `v0.8.0` ([notes](V008_RELEASE_NOTES.md)).

## Result per milestone

| Milestone | Status | Basis | Not tested |
|---|---|---|---|
| V8.1 Architecture | PASS | Comparison of six technologies, no new package | |
| V8.2 Character | PASS | Tests with damaged and hostile files; drawings looked at by the developer | |
| V8.3 Eyes | PASS | Tests over simulated minutes | |
| V8.4 Expressions | PASS | All ten differ and change smoothly | Whether people read them as intended |
| V8.5 Lip-sync | PASS | Seven clips of the real voice in Hindi, English, and Hinglish | How well it fits by eye and ear; wireless headphones |
| V8.6 States | PASS | A full standby turn with fake sound and a fake model; 400 random events | |
| V8.7 Moods | PASS | Real V7 recognition; the model gets the same text with and without the avatar | |
| V8.8 Window | PASS | Real windows, 100 times opened and closed | Moving it by hand; several screens |
| V8.9 Settings | PASS | Commands, wrong values, damaged and older files | |
| V8.10 Stabilization | PASS | Everything below | A spoken conversation with the real AI model and the avatar together: too little free memory |

## Evidence

- **Tests:** 1511 passed, 0 failed, 3 skipped. V7 had 1325. No older test was removed or weakened; only the number of modules and the version number changed in `tests/test_app_lifecycle.py` and `tests/test_cli.py`.
- **Skipped:** the same three as in [V6](V6_STATUS_REPORT.md#evidence).
- **Coverage:** 92% of all code, 90–100% of each file in `avatar/`.
- **Commits:** each one passes the related tests on its own.
- **Security scans:** Ruff is clean. Bandit reports the 1 medium and 2 low known findings in `tools/`, none in `src/`.
- **Privacy:** a test opens the avatar while connections, programs, and the sound system are forbidden. Another one searches the code for functions that read the screen, the keyboard, or other windows.
- **Licences:** no new package and no material from others. GDI+ is part of Windows. The character is original.
- **Measurements and limits:** see the [V8 design](../V8_AVATAR_DESIGN.md#measurements).
- **Reviews:** by the developer only.

## Found and fixed on the way

- The mouth would have moved about 0.12 s too early; the delay is now based on a measurement.
- One older test depended on the free memory of the computer (`dc0a2a4`).

## Not done

- **Left out on purpose:** exact mouth shapes per sound, because the installed voice reports no times.
- **Not checked:** building an installable package, because `setuptools` is not installed here. The character is listed in `pyproject.toml` like the Constitution.
- **Needs a person:** talk to SAM with the avatar on, move and resize it, and judge her looks.

## Files and commits

| Files | Commit |
|---|---|
| `core/config.py`, `config/default_config.json` | a24fb27 |
| `avatar/character.py`, `pose.py`, `errors.py`, `characters/`, `pyproject.toml`, `test_avatar_character.py` | b1afa00 |
| `avatar/expressions.py`, `eyes.py`, `lipsync.py`, `animator.py`, `test_avatar_animation.py` | 1c2e8e8 |
| `avatar/gdiplus.py`, `window.py`, `avatar.py`, `test_avatar_window.py` | 6997e51 |
| `voice/interfaces.py`, `voice/manager.py` | f8149af |
| `core/app.py`, `cli/`, `test_avatar_app.py`, `test_app_lifecycle.py`, `test_cli.py` | fc9b0c3 |
| Version number in five files | 7d93e8f |

The documents, including this report, follow in later commits.
