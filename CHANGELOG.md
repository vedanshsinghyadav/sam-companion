# Changelog

All notable changes to **SAM — Personal AI Companion** will be documented in this file.

Format inspired by [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions pair the sequential roadmap (`V1`–`V100`) with semantic version tags once confirmed (`OQ-16`).

> **Honest Status Notice:** No application code, tests, security scans, or GitHub releases exist yet. Only Prompt 01 foundation documentation has been created.

---

## [Unreleased] — Prompt 01 (Foundation Blueprint)

### Inspected
- Verified active workspace path `C:\Users\vedan\Downloads\SAM` (empty prior to documentation).
- Detected and avoided conflict at original intended location `C:\Users\vedan\SAM` (contains 15 items linked to existing repo `https://github.com/vedanshsinghyadav/sam.git`; left completely untouched).
- Inspected hardware and toolchain: Windows 11 Home (`10.0.26300`), Intel Core Ultra 9 275HX, NVIDIA RTX 5060 Laptop GPU (`8151 MiB` VRAM, driver `591.91`), `15.38 GB` visible RAM (`2.62 GB` free at inspection), `367.33 GB` free on `C:`, Python `3.12.10` (approved baseline) and `3.14.8`, Git `2.56.1.windows.2`.

### Added
- `.gitignore` — Strict privacy-first rules blocking `data/`, `logs/`, `backups/`, `updates/`, `.venv/`, secrets, keys, databases, media, and model weights.
- [README.md](README.md) — Project overview, verified environment snapshot, and documentation map.
- [SAM_MASTER_BLUEPRINT.md](SAM_MASTER_BLUEPRINT.md) — Vision, absolute rules, customization goals, hardware reality, V1 proposal, and 16 open questions (`OQ-01`–`OQ-16`).
- [ARCHITECTURE.md](ARCHITECTURE.md) — Modular architecture for all 17 required areas, extension interfaces, resource modes, and planned directory structure.
- [PERSONALITY_CONSTITUTION.md](PERSONALITY_CONSTITUTION.md) — Non-negotiable core identity, traits, situational modes, boundaries, AI honesty disclosure, and version anti-regression rules.
- [SECURITY_POLICY.md](SECURITY_POLICY.md) — Least-privilege policy, mandatory `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` PC Control pipeline, encryption, plugin safety, and release-blocking severities.
- [PRIVACY_POLICY.md](PRIVACY_POLICY.md) — Local-first data contract, memory user rights, camera/mic rules, cloud transparency, and log/GitHub hygiene.
- [TESTING_STRATEGY.md](TESTING_STRATEGY.md) — All 15 mandatory testing & security gates, fuzzing/risk-based policy, failure handling, and per-version evidence template.
- [GITHUB_WORKFLOW.md](GITHUB_WORKFLOW.md) — Proposed fresh repository details (for confirmation), 11 required release artifacts per version, branching/commit rules, and rollback guide.
- [VERSION_ROADMAP.md](VERSION_ROADMAP.md) — Living `V1`–`V100` roadmap across 11 eras plus Era 1 breakdown.
- [CHANGELOG.md](CHANGELOG.md) — Initial release history file.

### Changed
- Connected local fresh workspace (`C:\Users\vedan\Downloads\SAM`) to user-specified empty GitHub remote `https://github.com/vedanshsinghyadav/SAM.git` (`main` branch). Older local folder `C:\Users\vedan\SAM` remains untouched.

### Not Yet Started (By Design)
- Application source code (`V1`).
- Virtual environment (`.venv`) and dependency installation.
- Automated test runs and dedicated security-scanner runs (e.g., `gitleaks`, `pip-audit`, `ruff`, `bandit`).
