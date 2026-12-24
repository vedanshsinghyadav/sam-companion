# SAM — Permanent Development & Release Protocol

This protocol governs every future milestone (`V4`–`V100`), feature, bugfix, refactor, and dependency change.

---

## 1. Mandatory Engineering Workflow

**`INSPECT → UNDERSTAND → PLAN → IMPLEMENT → TEST → REGRESSION CHECK → SECURITY CHECK → REPORT → COMMIT`**

1. **Inspect before coding:** Read existing code, tests, docs, and Git state. Never assume a file or helper is absent without checking.
2. **Extend, don't duplicate:** Prefer extending existing modules and helpers over rewriting working code.
3. **Plan small, verifiable milestones:** Separate read-only planning from implementation; stop for user approval on destructive or high-risk changes.
4. **Never weaken tests or security gates:** Test normal, invalid, boundary, failure, and recovery conditions.
5. **Verify resource footprint:** Check startup latency, idle RSS, CPU, and confirm zero unwanted background threads or GPU wakeups.
6. **Commit locally per milestone** using clear Conventional Commits (`feat(v4-...): ...`, `fix(...)`, `docs(...)`).
7. **Never fabricate evidence:** Only report tests, scans, or benchmarks actually executed.

## 2. Standard Verification Commands (Windows 11 / Python 3.12)

Always use the project's virtual environment (`.\.venv\Scripts\python.exe` or `py -3.12` — **never** bare `py`).

```powershell
Set-Location "C:\Users\vedan\Projects\SAM"
$env:PYTHONPATH = "src"

.\.venv\Scripts\python.exe -m pytest --cov=sam --cov-report=term-missing
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\bandit.exe -r src -q
.\.venv\Scripts\pip-audit.exe
.\.venv\Scripts\detect-secrets.exe scan <changed-or-new-files>
git diff --check
```

### Current Verified Baseline (`v0.3.0`, commit `e7fb27a`)
- `pytest --cov=sam`: **`151 passed in 24.17s`**, **`88%` total coverage** (`4547` stmts, `530` miss)
- `ruff check src tests`: `All checks passed!`
- `bandit -r src -q`: `0` issues
- `pip-audit`: `No known vulnerabilities found`
- `detect-secrets`: `0` real secrets (4 known pre-V3 false positives: `src/sam/personality/loader.py:16`, `tests/test_config.py:59`, `tests/test_logging.py:17`, `tests/test_logging.py:20`)

## 3. Git & Publication Rules

- **Active repo:** `C:\Users\vedan\Projects\SAM` → `https://github.com/vedanshsinghyadav/sam-companion.git`
- **PROTECTED LEGACY REPO:** `C:\Users\vedan\SAM` — **NEVER access, read, modify, or touch.**
- Use feature/version branches (`version/v004-...`) branched from `main`.
- **Never** force-push, use `--force-with-lease`, rewrite history, amend published commits, or move/delete existing tags.
- **Never** push, merge into `main`, tag, or publish a GitHub Release without **explicit user approval**.
- Release merges use `--no-ff` and annotated tags (`v{N // 10}.{N % 10}.0`).
- *(Note: `gh` CLI is not installed on this workstation; GitHub Releases can be published manually or via browser UI.)*
