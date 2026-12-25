# V9 PC Intelligence & Automation — Status Report

Complete on `feature/v9-pc-automation`, built on V8. State on 2026-12-25, before the release as `v0.9.0` ([notes](V009_RELEASE_NOTES.md)).

## Result per milestone

| Milestone | Status | Basis | Not tested |
|---|---|---|---|
| V9.1 Architecture and PC inspection | PASS | Tests, and read-only runs on this PC | Other PCs |
| V9.2 Applications | PASS | Tests; Calculator opened, brought to the front, and closed for real | Other real apps |
| V9.3 Files and folders | PASS | Tests on real files, links, and once with the real Recycle Bin | Moving between two drives |
| V9.4 Browser | PASS | Real Edge without a visible window, against a website on this computer | Real websites, the visible window, DuckDuckGo |
| V9.5 Development | PASS | Tests with real Git, Python, and pytest | `explain` with the real AI model |
| V9.6 Documents | PASS | The installed Word, Excel, and PowerPoint opened the files | LibreOffice, looking at a PDF by eye |
| V9.7 Commands | PASS | Blocked list, options, timeouts, output, exit codes | npm and Node projects |
| V9.8 Settings and troubleshooting | PASS | Tests; startup switch tested on its own registry key | Switching a real startup app, opening a real settings page |
| V9.9 Workflows | PASS | Tests for order, failure, stop, and unclear results | |
| V9.10 Integration | PASS | Full suite, scans, measurements; the user opened Notepad, Opera GX, and VS Code by voice with a spoken yes | Other spoken requests |

## Tests

2,190 passed, 0 failed, 4 skipped, over 55 files. V8 had 1,511 passed. No earlier test was
weakened; three that count modules or name the version were updated. New code is covered to 76–100%
per file, all of SAM to 92%. Ruff, Bandit, and `pip check` report nothing.

## Security review

Tested: use without permission, expired, repeated, foreign, and parallel approvals, changed targets,
permissions taken back in between, path tricks, links, secret files, unsafe commands, redirects,
payment and password forms, hostile documents, a damaged or missing log, and requests from a model or file.

Found by rereading the code, fixed, and covered by tests:

- Git accepted shortened options such as `--outp`, which could write a file.
- Git settings of a project could start a program during `git status`. That now needs a typed yes.
- `ruff check` could change files through project settings.
- A look that turned into a change before it ran did not ask again.
- "Undo last" could pick the wrong one of two actions in the same second.
- "Mic off" by voice left the microphone on while the AI model claimed to be quiet (seen in the
  user's test). A fixed rule now closes it. Confirmed
  with a real voice: the user's terminal showed that the microphone was closed.
- The AI model said "I am opening Opera" and "you have allowed Opera" while nothing happened (seen in
  the user's test). Unknown names now get a fixed answer, and such claims are replaced before they
  are spoken or shown. Seen working with the real model and a real voice.
- The commands that SAM told the user to type did not work (found by the user). `.\sam` now does.
- "Chup" did not end the conversation, and "Theek hai. Open calculator" was not understood (seen in
  the user's test). Not yet tried again with a real voice.
- By voice, the AI model claimed that it could turn PC control on (found by the user). Fixed rules
  now answer with the command to type.
- The question before every app was too much for the user. `sam pc open-apps any` now opens installed
  apps at once. One sentence can open several. Tried with real apps, not yet by voice.
- "Mera laptop slow kyun hai" got no normal answer while PC control was off.

This was a review by the developer, not by an independent person.

## Commits

| Content | Commit |
|---|---|
| Permission gate and log | 783af31 |
| System and apps | 3e1af0c |
| Files | 53c8bd6 |
| Documents and browser | 589759b |
| Commands and projects | 93b3c7c |
| Workflows, plain requests, and tests | b59bc6e |
| Conversation | 737cf4b |
| Settings, module, `sam pc`, version | 9ec47e0 |

The documents, including this report, follow in a later commit.

## Known limits

See the [design](../V9_PC_AUTOMATION_DESIGN.md#limits). The most important: code of a project that
you allow to run has all your Windows rights.

## Before a release

1. Release V8 first, because V9 is built on it.
2. Try one real website.
