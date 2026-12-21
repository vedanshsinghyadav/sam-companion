# SAM — GitHub Workflow & Version Management

> **Status:** Connected to `https://github.com/vedanshsinghyadav/SAM.git` per user approval (verified empty prior to initial Prompt 01 foundation docs upload).
> **Hard Rule:** Keep the older local folder `C:\Users\vedan\SAM` completely untouched, never overwrite its files, and never push private user data or secrets.

---

## 1. Connected Repository Setup

| Setting | Current Value | Notes |
|---|---|---|
| **Local folder** | `C:\Users\vedan\Downloads\SAM` *(confirm permanent move if desired under `OQ-01`)* | Completely separate from `C:\Users\vedan\SAM` |
| **GitHub remote (`origin`)** | `https://github.com/vedanshsinghyadav/SAM.git` | User-specified repo; verified empty (0 refs) before initial upload |
| **Visibility** | Verify in GitHub repository settings *(Private recommended)* | GitHub visibility cannot be changed via `git push` |
| **Default branch** | `main` | Clean, standard single source of truth |
| **License** | `OQ-13` (Private / All Rights Reserved until decided) | No license invented without confirmation |
| **Tag & Release Naming** | `v0.1.0` paired with `V1` (see `OQ-16`) | Works cleanly with both 100-version roadmap and Python packaging |
| **GitHub CLI (`gh`)** | Not currently installed | Releases can be managed via GitHub web UI, or install `gh` if preferred |

### Note About `C:\Users\vedan\SAM`
GitHub treats repository URLs case-insensitively (`SAM.git` and `sam.git` point to the same repository). Your older Dec 9 local folder `C:\Users\vedan\SAM` also had `origin` pointing to `sam.git`, though its local commit `f979d05` was **not** present on GitHub during inspection. `C:\Users\vedan\SAM` remains untouched.

---

## 2. The 100-Version Model (`V1` through `V100`)

Every completed version must ship with **all 11 artifacts**:

1. Source code (clean, modular, commented where helpful)
2. Updated documentation
3. Updated [CHANGELOG.md](CHANGELOG.md)
4. Real test results (15-gate summary)
5. Security audit report (static analysis, secret scan, dependency audit, permission review)
6. Performance & resource report (RAM, CPU, VRAM, startup time)
7. Known limitations (honest list)
8. Clean Git commit history
9. Git version tag (e.g., `v0.1.0` / `V1`)
10. GitHub Release (with release notes summarizing the above)
11. Restore / rollback instructions

> **Never mark a version complete merely because the application launches.**

---

## 3. Branching & Commit Style (Simple for Beginners)

Keep Git simple and safe:

- **`main`** — Always holds the latest verified, releasable version.
- **Work branches** — Create a short branch per version or feature, e.g.:
  - `version/v001-foundation`
  - `fix/config-backup-bug`
  - `docs/update-voice-spec`
- Merge to `main` **only** after all applicable testing and security gates pass.
- Use clear, plain commit messages:
  - `feat: add read-only hardware monitor`
  - `fix: handle missing config file without crashing`
  - `docs: add V1 release report`
  - `test: add Hinglish edge-case tests for personality loader`
  - `security: redact secrets from diagnostic logs`

---

## 4. What Must NEVER Enter Git or GitHub

- Passwords, API keys, tokens, `.env` files, or private certificates
- Personal memories or conversation history (`data/memory/`)
- Voice recordings, webcam images, or screenshots
- Personal imported voice/avatar packs with private rights or data
- Local logs (`logs/`) and backups (`backups/`)
- Virtual environments (`.venv/`), caches (`__pycache__/`, `.pytest_cache/`), and large downloaded AI model weights

---

## 5. How to Restore / Roll Back (In Plain Language)

Once V1+ versions exist, every release will include exact rollback commands tailored to that version. The general pattern will be:

1. **Always back up `data/` and `config/` first** (to a separate folder inside `backups/`).
2. **List available versions:** `git tag --sort=-v:refname`
3. **Check out a previous safe version (read-only peek):** `git checkout <tag>`
4. **Or create a clean rollback branch:** `git switch -c rollback/<tag> <tag>`
5. **Restore config/memory snapshot** from `backups/<timestamp>/` if the newer version changed your settings or schema.
6. **Re-verify** by running SAM's health check and test suite before resuming daily use.

*Detailed data-migration rollback steps will be added to each release report starting with the first version that stores user data.*
