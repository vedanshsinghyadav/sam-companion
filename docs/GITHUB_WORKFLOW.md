# SAM — GitHub Workflow & Version Management

> **Status:** Connected to **PUBLIC** empty repository `https://github.com/vedanshsinghyadav/sam-companion.git` (`main` push awaits final user approval).
> **Hard Safety Rules:**
> - **Never** use the old repository (`<USER_HOME>\SAM` / `https://github.com/vedanshsinghyadav/sam.git` or its case-insensitive alias `SAM.git`) as the new project's remote.
> - **Never** force-push, delete existing Git history, or publish secrets/private user data.

---

## 1. Fresh Public Repository Setup Plan

| Setting | Final Decision | Notes |
|---|---|---|
| **Repository name** | `sam-companion` | Completely distinct from old `sam` / `SAM` repo |
| **Owner** | `vedanshsinghyadav` | |
| **Visibility** | **PUBLIC** | Every tracked file & commit message is visible to everyone — strict security audit required! |
| **Remote URL** | `https://github.com/vedanshsinghyadav/sam-companion.git` | Must match exactly before any push |
| **Default branch** | `main` | Single verified source of truth |
| **Initial release target** | `V1` = `v0.1.0` | See official mapping below |
| **License** | **No license initially** | Do not add a license file without explicit user approval |
| **Repo creation** | Completed (empty **PUBLIC** repo verified via GitHub API & `git ls-remote`) | `gh` CLI not installed |
| **Empty creation rules** | **Uncheck** README, `.gitignore`, and License | Avoids conflicting histories on first push |

### Safe Remote Separation & Push Checklist (Execute ONLY After User Approval)
1. Confirm permanent folder (`<USER_HOME>\Projects\SAM` proposed — do not move/copy until approved).
2. Create empty **PUBLIC** repo `sam-companion` on GitHub (`https://github.com/vedanshsinghyadav/sam-companion.git`).
3. Verify via `git ls-remote "https://github.com/vedanshsinghyadav/sam-companion.git"` that it exists and is empty (0 refs).
4. Set/confirm `origin` strictly equals `https://github.com/vedanshsinghyadav/sam-companion.git` (`git remote -v`). Confirm it does **not** resolve to `SAM.git` or `sam.git`.
5. Verify `<USER_HOME>\SAM` (old repo) remains completely untouched.
6. Audit every tracked file & full Git history for secrets, personal paths, private logs, DBs, memory, or voice samples (`detect-secrets` / `gitleaks` once installed, plus manual inspection of `git status` and `git diff --cached`).
7. If any secret is found: **STOP immediately**, follow [SECURITY_POLICY.md](SECURITY_POLICY.md#9-secret-exposure-incident-response--reporting-a-security-issue). Never silently rewrite history.
8. Push `main` **only after explicit user approval**, then verify with `git ls-remote origin`.

---

## 2. Official Version Numbering (`V1`–`V100` ↔ SemVer)

Official formula: **`V{N}` = `v{N // 10}.{N % 10}.0`**

| Roadmap Version | Git Tag / SemVer |
|---|---|
| `V1` | `v0.1.0` |
| `V2` | `v0.2.0` |
| `V3`–`V9` | `v0.3.0`–`v0.9.0` |
| `V10` | `v1.0.0` |
| `V11`–`V99` | `v1.1.0`–`v9.9.0` |
| `V100` | `v10.0.0` |

Every completed version must ship with **all 11 artifacts**:

1. Source code (clean, modular, beginner-readable)
2. Updated documentation
3. Updated [CHANGELOG.md](../CHANGELOG.md)
4. Real test results (15-gate summary)
5. Security audit report (static analysis, secret scan, dependency audit, permission review)
6. Performance & resource report (RAM RSS MB, CPU %, VRAM if used, startup ms)
7. Known limitations (honest list)
8. Clean Git commit history
9. Git version tag (e.g., `v0.1.0`)
10. GitHub Release (summary notes + artifacts)
11. Restore / rollback instructions **plus tested rollback drill result**

> **Never mark a version complete merely because the application launches.**

---

## 3. Branching & Commit Style (Simple for Beginners)

- **`main`** — Always holds the latest verified, releasable version.
- **Work branches** — One short branch per version or fix (e.g., `version/v001-foundation`, `fix/config-atomic-write`, `docs/update-voice-spec`).
- Merge to `main` **only** after all applicable testing and security gates pass.
- Clear plain commit messages: `feat:`, `fix:`, `docs:`, `test:`, `security:`, `chore:`.

---

## 4. What Must NEVER Enter This PUBLIC Repository

- Passwords, API keys, tokens, `.env` files, SSH keys, or private certificates
- Personal memories, conversation history (`data/memory/`), or exported backups (`backups/`)
- Voice recordings, webcam images, or personal screenshots
- Local logs (`logs/`, `*.log`) — which may reveal usernames, paths, or runtime details
- Virtual environments (`.venv/`), caches, databases (`*.db`, `*.sqlite*`), and large AI model weights

---

## 5. How to Restore / Roll Back (In Plain Language)

1. **Back up `data/` and `config/` first** (inside `backups/<timestamp>/`).
2. **List versions:** `git tag --sort=-v:refname`
3. **Peek at a prior safe tag (read-only):** `git checkout <tag>`
4. **Create a clean rollback branch:** `git switch -c rollback/<tag> <tag>`
5. **Restore matching config/memory snapshot** from `backups/<timestamp>/` if schema changed.
6. **Re-verify** by running SAM's health check and test suite before resuming daily use.
