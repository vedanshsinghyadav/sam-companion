# SAM — Testing & Security Verification Strategy

> **Status:** Active Strategy — **V2 (`v0.2.0`) test suite released** (`67` tests, `89%` coverage; see [V002_RELEASE_REPORT.md](releases/V002_RELEASE_REPORT.md)). **V3 (`v0.3.0`)** adds adversarial memory tests covering nonce uniqueness, AAD swapping, crash-safe key rotation, multi-file vector replacement, manifest HMAC verification, generation-locked concurrent backups, two-phase delete recovery, and live vs. backup wipe honesty (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)). **V4 voice** tests use simulated devices and engines; set `SAM_VOICE_MODELS` to the models folder to also run the real engines, and use `tools/voice_benchmark.py` for measurements. **V5 wake word** tests run whole sessions with simulated audio. Measure accuracy with `tools/wake_benchmark.py`, which feeds one unbroken stream: resetting the detector for each clip once hid that it went deaf after a few seconds.
> **Core Rule:** **Never mark a version complete just because the app opens.** Never fabricate test results or claim "100% bug-free" / exhaustive testing of every theoretical possibility.

---

## 1. Plain-Language Goal

Testing answers one honest question before every release:
> *"Does this version actually work safely, keep SAM's personality intact, protect your privacy, and respect your laptop's RAM/CPU/VRAM — and can we prove it with real output?"*

Every test that runs produces real saved evidence inside `docs/releases/VXXX/` so you can inspect exactly what passed, what failed, and what was skipped (and why).

---

## 2. The 15 Mandatory Testing & Security Gates

Every completed version (`V1` through `V100`) must evaluate all 15 gates. If a gate does not apply yet in an early version (for example, *Plugin security testing* in V1 when no plugin system exists yet), it must be marked **`N/A — [reason]`**, never falsely marked `PASS`.

| # | Gate | What It Checks (Simple Terms) | Tool / Method Examples (TBD in V1) | Blocks Release If Failed? |
|---|---|---|---|---|
| 1 | **Unit testing** | Each small function works correctly on its own | `pytest` | **Yes** |
| 2 | **Integration testing** | Modules talk to each other properly (e.g., Core + Config + Personality) | `pytest` integration markers | **Yes** |
| 3 | **Functional testing** | Real user flows work end-to-end (startup, mode switch, save/load) | Automated CLI/UI scenarios | **Yes** |
| 4 | **Regression testing** | New changes did not break older features **or SAM's personality** | Full prior test suite + personality prompts | **Yes** |
| 5 | **Edge-case testing** | Empty input, weird characters, Hindi/Hinglish/emoji, missing files, huge input | Parameterized `pytest` + Hypothesis (fuzzing) | **Yes** |
| 6 | **Failure & recovery testing** | Corrupt config, low RAM, missing GPU/model, interrupted Windows atomic write, **tested rollback drill** | Simulated fault tests + rollback verification | **Yes** |
| 7 | **Performance testing** | Startup time, response latency, shutdown time | Timed benchmark script | Yes (if severely regressed) |
| 8 | **Resource consumption testing** | Idle & active RAM, CPU %, VRAM, battery behavior on target laptop | `psutil` / `nvidia-smi` sampling | Yes (if exceeds agreed caps) |
| 9 | **Privacy testing** | Zero covert network calls, logs redact secrets/messages, delete really deletes | Mocked network guard + log inspection | **Yes** |
| 10 | **Dependency vulnerability scanning** | Checks Python packages for known security holes (CVEs) | `pip-audit` | **Yes** (Critical/High) |
| 11 | **Secret scanning** | Ensures no passwords, tokens, API keys, or private paths leaked in code or Git history | `detect-secrets` (pip-installable in `.venv`) or optional external `gitleaks` Go binary | **Yes** (any real secret) |
| 12 | **Static code analysis** | Spots bugs, unsafe patterns, bad coding practices without running code | `ruff` + `bandit` (+ optional `mypy`) | **Yes** (Critical/High) |
| 13 | **Permission & access-control auditing** | Verifies modules stay in their lane and PC Control enforces `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` | Automated policy tests + manual audit | **Yes** |
| 14 | **Plugin security testing** *(where applicable)* | Manifest check, permission denial, crash isolation, malicious input fuzzing | Sandbox test fixtures | **Yes** (once plugins exist) |
| 15 | **Manual real-world testing** | You actually run SAM on your ROG Strix G16 and verify feel, tone, and safety | Human checklist in release report | **Yes** |

*Tooling honesty note:* `gitleaks` is a separate external Go binary (not installed here yet), whereas `pytest`, `hypothesis`, `ruff`, `bandit`, `pip-audit`, and `detect-secrets` can all be installed cleanly inside Python 3.12's `.venv` during V1. Never claim a scanner ran if it was not installed and executed.

- **Where risk is highest** (config parser, permission gate, PC Control commands, memory encryption, plugin manifest parser, Hinglish/Unicode input handling), use **property-based testing / fuzzing** (e.g., `hypothesis`) to throw unexpected inputs automatically.
- **Risk-based focus:** Spend the deepest testing effort on features that can touch files, run commands, store private data, spend VRAM/RAM, or alter SAM's personality.

---

## 4. Handling Failed Tests

When any test or security check fails:

1. **Document the exact failure** (command, error summary, affected file/module) — never hide or skip silently.
2. **Fix the root cause** (not a fake workaround that silences the test).
3. **Re-run the failed test plus regression tests** to prove the fix did not break anything else.
4. **If a non-critical issue cannot be fixed immediately**, record it under **Known Limitations** in the version's release report.
5. **Critical or High-risk security issues ALWAYS block release** — no exceptions.

---

## 5. Evidence File Required Per Version

Each released version `VXXX` gets a real report in `docs/releases/VXXX_RELEASE_REPORT.md` containing:

- Version number, date, Git commit hash, and tag.
- Summary of changes (plain language).
- Table of all 15 gates with honest status: `PASS`, `FAIL`, `BLOCKED`, or `N/A (reason)`.
- Actual measured numbers (test counts, startup ms, idle RAM MB, CPU %, VRAM MB if used).
- Security & dependency scan summary (with tool versions and date run).
- Known limitations and deferred issues.
- Manual test checklist signed off by the user.
- Restore / rollback instructions.

---

## 6. Open Testing Questions

- **`OQ-10`** Lock exact pass/fail numeric budgets for idle RAM, CPU %, VRAM, and startup time after collecting V1's real baseline measurements.
- **CI Automation:** Once the public `sam-companion` repository is active and pushed, decide whether to add GitHub Actions running safe checks (never place secrets or private data in CI).
- **Mandatory Rollback Drill:** Every release report (`V1`+) must verify that checking out the previous tag and restoring the saved config/data backup works cleanly on Windows 11.
