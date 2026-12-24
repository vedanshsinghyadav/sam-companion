# V6 Conversation Engine — Status Report

**Not released.** Branch `feature/v6-conversation`, built on the V5 branch at `d7f5209`. State on 2026-12-25.

## Result per milestone

| Milestone | Status | Basis |
|---|---|---|
| V6.1 Architecture | PASS | Automated tests |
| V6.2 Turn-taking | PASS in simulation | Tests, and one simulated conversation with real speech engines |
| V6.3 Context | PASS | Limits, expiry, and separate sessions are tested |
| V6.4 Follow-ups | PASS | Tests, and the real model used the context correctly in the conversations tried |
| V6.5 Interruptions | WARNING | Works in simulation; does not work when SAM's echo is as loud as the user |
| V6.6 Encrypted memory | PASS | Tested with a real temporary encrypted store |
| V6.7 Hindi, English, Hinglish | WARNING | The real model answers in the right language and script, and the user finds that it sounds good after a few short answers |
| V6.8 Speed and models | PASS | Measured with Gemma 4 E4B on the target laptop |
| V6.9 Full voice conversation | WARNING | A short conversation with a real voice worked; interruptions by a real voice are not verified |
| V6.10 Stabilization | WARNING | Audit, tests, and scans are done; checks by a person are missing |

## Evidence

- **Tests:** 1013 passed, 0 failed, 3 skipped. All older V1–V5 tests are included. Coverage was last measured before the model was installed: 90% of all code.
- **Skipped:** two V3 recovery cases that cannot occur in that combination, and one check of a real speech engine.
- **Independent audit:** 29 findings (6 high, 15 medium, 8 low; two of them were reported twice). All were fixed, and nearly all got a test of their own.
- **Found later in the simulated conversation:** an interruption that crossed two of SAM's sentences was lost. Fixed and tested.
- **Reviews of the faster voice answers:** two more independent reviews found 6 smaller defects. All were fixed and tested.
- **Security scans:** Bandit reports 1 medium and 2 low known findings in `tools/`, none new. pip-audit found no known vulnerabilities. The secret scan reports only checksums and made-up test values.
- **Measurements and limits:** see the [V6 design](../V6_CONVERSATION_DESIGN.md#measured-results).

## Before a release

1. Judge longer Hindi, Hinglish, and English answers.
2. Interrupt SAM with a real voice, on speakers and on headphones.
3. Finish the open checks of [V5](../V5_WAKE_WORD_DESIGN.md#open-checks). The V6 branch contains fixes that a V5 release needs too.

## Files and commits

| File | Lines | Commits, oldest first |
|---|---:|---|
| `CHANGELOG.md` | +25 −0 | 8a9347c 10bdcb8 7bc488f cacc866 |
| `README.md` | +13 −4 | 86ebb9a |
| `config/default_config.json` | +16 −1 | b573213 |
| `docs/ARCHITECTURE.md` | +2 −2 | 8acb3ce |
| `docs/PRIVACY_POLICY.md` | +1 −0 | cbcf56f |
| `docs/V4_VOICE_DESIGN.md` | +4 −4 | d267735 a884b80 |
| `docs/V5_WAKE_WORD_DESIGN.md` | +6 −4 | 67a7a79 |
| `docs/V6_CONVERSATION_DESIGN.md` | +201 −0 | 2d2122e 4eea2b3 86cffcd e35a634 b39d5cb 0d99346 2d7bde4 |
| `docs/VERSION_ROADMAP.md` | +1 −0 | 53c7950 8842ce3 |
| `docs/releases/V6_STATUS_REPORT.md` | +98 −0 | c2e05f8 |
| `src/sam/cli/chat_cli.py` | +106 −0 | 3b2eaad d5f5545 |
| `src/sam/cli/main.py` | +5 −0 | 3b2eaad |
| `src/sam/cli/voice_cli.py` | +23 −12 | 8d7eee2 f2dd916 |
| `src/sam/conversation/__init__.py` | +5 −0 | 455ab92 |
| `src/sam/conversation/engine.py` | +444 −0 | 9265b4a 648793f 60fead6 39e1cf7 b432b85 0072672 |
| `src/sam/conversation/errors.py` | +25 −0 | d286e6b |
| `src/sam/conversation/intents.py` | +213 −0 | f02afd7 39e1cf7 b432b85 |
| `src/sam/conversation/interfaces.py` | +85 −0 | 04fd401 c89f2d8 |
| `src/sam/conversation/local_server.py` | +161 −0 | 12c5f65 1ac5d9a 3a8033e |
| `src/sam/conversation/managed_server.py` | +318 −0 | 4801065 03bc398 cb17c00 d45182c |
| `src/sam/conversation/phrases.py` | +90 −0 | 2c0b286 08f078f 39e1cf7 |
| `src/sam/conversation/prompt.py` | +153 −0 | 6977c46 39e1cf7 b432b85 |
| `src/sam/conversation/recall.py` | +118 −0 | 8c18669 08ad150 7c7d79e |
| `src/sam/conversation/reply.py` | +134 −0 | 4d1562a c810f1c bbba583 0d8b4dd |
| `src/sam/conversation/session.py` | +102 −0 | 4996de3 39e1cf7 |
| `src/sam/conversation/setup.py` | +66 −0 | 8892769 a9c8d1f 7c7d79e |
| `src/sam/conversation/spoken.py` | +50 −0 | aed2ebe |
| `src/sam/conversation/text.py` | +137 −0 | 3dc5671 bbba583 0d8b4dd ac670ea |
| `src/sam/core/app.py` | +136 −7 | 30b440b 7c7d79e f1bb871 |
| `src/sam/core/config.py` | +85 −1 | b573213 f4f46c1 |
| `src/sam/core/language.py` | +75 −0 | 6805cff 6809c1e a5834ca |
| `src/sam/voice/__init__.py` | +11 −2 | 076fd5b f2dd916 55951e3 |
| `src/sam/voice/activation.py` | +36 −14 | 72bd137 d47d27e |
| `src/sam/voice/audio.py` | +13 −2 | 31f488e 7ef55ca |
| `src/sam/voice/barge_in.py` | +139 −0 | 34d1df9 fcf9787 |
| `src/sam/voice/interfaces.py` | +18 −1 | de35bb7 |
| `src/sam/voice/manager.py` | +122 −19 | c1d1fc1 c70dad0 55ea2d7 f81588a |
| `src/sam/voice/standby.py` | +311 −39 | b09306b ced5eaa 5cb6cc5 d32b2ab 55951e3 |
| `src/sam/voice/stt.py` | +48 −13 | c2fc5e9 a2fdc80 |
| `src/sam/voice/wake.py` | +2 −0 | 0a7fe37 |
| `tests/conversation_fakes.py` | +133 −0 | 4aba5e4 1fe6316 b432b85 |
| `tests/fake_llama_server.py` | +53 −0 | 5d7c340 |
| `tests/test_app_lifecycle.py` | +3 −2 | 30b440b |
| `tests/test_chat_cli.py` | +367 −0 | 74ce2fd 9796e01 f4f46c1 f1bb871 |
| `tests/test_chat_tools.py` | +109 −0 | 481f3ee |
| `tests/test_cli.py` | +2 −1 | 30b440b |
| `tests/test_conversation_engine.py` | +598 −0 | c70c609 b6a795a 39e1cf7 b432b85 0072672 |
| `tests/test_conversation_intents.py` | +178 −0 | 39e1cf7 b432b85 ac670ea |
| `tests/test_conversation_managed.py` | +205 −0 | b653342 cb17c00 d45182c |
| `tests/test_conversation_memory.py` | +258 −0 | 38828b5 7c7d79e |
| `tests/test_conversation_server.py` | +146 −0 | 20235db |
| `tests/test_language.py` | +47 −0 | 2eaf649 a5834ca |
| `tests/test_voice_activation.py` | +24 −2 | 0dbd2b5 b30c75d |
| `tests/test_voice_conversation.py` | +619 −0 | e0a572d 886e331 528e363 52fa97f 55951e3 |
| `tests/test_voice_engines.py` | +53 −1 | a2fdc80 |
| `tests/test_voice_manager.py` | +33 −0 | d4ad94d |
| `tests/test_voice_standby.py` | +92 −0 | df40e8d 944eb84 d32b2ab |
| `tests/test_voice_wake.py` | +18 −0 | 88effdd |
| `tests/test_voice_wake_cli.py` | +11 −3 | 8d7eee2 f2dd916 |
| `tools/chat_benchmark.py` | +172 −0 | ffef5dd |
| `tools/chat_models.json` | +33 −0 | 90356c6 |
| `tools/get_chat_model.py` | +98 −0 | 908ef9d |
