# SAM — Security Policy

> **Status:** Foundation Policy (Enforced from V1 Onward)
> **Core Principle:** **Security over convenience. User control over autonomy.**
> **Release Gate Rule:** Any unresolved **Critical** or **High-risk** security issue **blocks release**.

---

## 1. Security Principles

1. **Least Privilege:** Every module and plugin gets only the minimum permissions it explicitly needs — nothing by default.
2. **No Self-Escalation:** SAM can **never** grant herself, a module, or a plugin additional permissions, admin rights, or network access.
3. **Local-First Attack Surface:** Fewer open ports, fewer cloud dependencies, fewer background services = fewer ways to be attacked.
4. **Zero Hardcoded Secrets:** API keys, tokens, passwords, and encryption keys must never appear in source code, configs committed to Git, logs, or error messages.
5. **Fail Closed:** If a permission check, signature check, or safety validation fails or crashes, the action is **blocked**, never silently allowed.
6. **Defense in Depth:** Combine clear code boundaries, input validation, encryption, static analysis, dependency checks, secret scanning, and human approval.

---

## 2. Mandatory PC Control Safety Protocol

For **every** action that reads sensitive files, modifies files, changes system settings, runs commands, launches apps, or touches the OS, SAM must follow this strict 5-stage pipeline:

```mermaid
flowchart LR
    S["1. SCAN"] --> R["2. REPORT"]
    R --> A["3. APPROVE (User)"]
    A --> E["4. EXECUTE"]
    E --> V["5. VERIFY"]
```

| Stage | What Must Happen | Safety Rule |
|---|---|---|
| **1. SCAN** | Inspect the target path, command, app, or setting in read-only mode. | Zero side effects allowed. |
| **2. REPORT** | Show the user in plain language: *exact action, target paths/commands, risk level, reversibility, and expected changes.* | No hidden flags, shortened mysteries, or vague summaries. |
| **3. APPROVE** | Wait for explicit user confirmation tied to that exact reported plan. | Timeout or ambiguous reply = **DENY**. Batch approval only if explicitly listed item-by-item. |
| **4. EXECUTE** | Run only the approved action inside scoped permissions, backing up recoverable targets first where possible. | Cannot expand scope mid-execution. |
| **5. VERIFY** | Check the actual result (file state, exit code, hash/existence), log an audit entry, and report honestly to the user. | Never report "done" without verifying! |

### Forbidden Actions (Always Blocked by Policy)
- Disabling Windows Defender, firewall, UAC, or security tools.
- Secretly installing persistence, startup tasks, or hidden background services.
- Extracting browser passwords, session cookies, banking info, or credential files.
- Running obfuscated/encoded arbitrary scripts downloaded from the internet.
- Deleting system directories or wiping files outside an explicitly approved scope.
- Granting SAM administrator elevation silently.

---

## 3. Data Encryption & Secrets Handling

- **Sensitive Local Data at Rest:** Personal memories, conversation history, notes, and sensitive config values must be encrypted on disk (exact library & key-derivation UX tracked under `OQ-09`).
- **Key Storage:** Never store encryption keys in plaintext next to encrypted data or inside Git. Prefer OS-protected storage (e.g., Windows Credential Manager / DPAPI) combined with optional user passphrase recovery design.
- **Optional Cloud Keys:** SAM works free by default without cloud API keys. If a user later adds an optional API key, it must be stored outside the repo, never logged, masked in the UI, and revocable in one click.
- **Logs & Crash Reports:** Automatically redact tokens, passwords, paths containing sensitive usernames if exported, and private chat contents unless the user explicitly turns on temporary debug logging with a warning.

---

## 4. Camera, Microphone & Sensor Security

- **Zero covert recording.**
- Microphone or camera access is **off by default** and requires explicit permission **plus** a visible active indicator whenever capturing.
- Audio/video must be processed locally by default and never saved to disk or transmitted remotely without explicit user opt-in.
- Closing or switching to **Gaming/Focus Mode** immediately releases hardware devices.

---

## 5. Plugin & Extension Security

Because plugins run code on the user's PC, they are a high-risk boundary:

- **Default Deny:** No plugin is installed or enabled automatically.
- **Manifest Verification:** Every plugin must declare its ID, version, compatible SAM API version, author, and exact requested permissions (`read_memory`, `network`, `ui_panel`, etc.).
- **Explicit Consent on Install:** Show requested permissions in plain language before enabling.
- **Update Re-Check:** If a plugin update requests *new* permissions, pause and require fresh user approval.
- **Isolation Target:** Exact sandboxing model (process isolation, restricted IPC, code signing) is tracked as **`OQ-11`** and must be settled before enabling third-party plugins.
- **Kill Switch:** Users can disable or uninstall any plugin immediately from the dashboard/config without editing core code.

---

## 6. Network & Cloud Transparency

- Local core features make **zero** unsolicited outbound network calls.
- Any network-capable module (Research, Browser, Update checker, optional Cloud AI) must clearly disclose destination domain, purpose, and data leaving the machine.
- Verify TLS/HTTPS certificates properly — never disable SSL verification.
- Never download and execute unverified remote code.

---

## 7. Supply Chain & Code Security Checks

Before every version release (`V1`–`V100`), run and archive results for:

1. **Dependency Vulnerability Scanning** (e.g., `pip-audit` or equivalent inside `.venv`).
2. **Secret Scanning** (e.g., `gitleaks` / `detect-secrets` across repo and Git history).
3. **Static Code Analysis** (e.g., `ruff` + `bandit` for Python security anti-patterns).
4. **Permission & Access-Control Audit** (verify no module gained undeclared permissions or bypassed the `SCAN → REPORT → APPROVE → EXECUTE → VERIFY` gate).
5. **Plugin Security Testing** (when plugins exist).
6. **Pinned Dependencies** (reproducible lock/versions so updates do not sneak in silently).

---

## 8. Vulnerability Severity & Release Blocking Policy

| Severity | Example | Release Rule |
|---|---|---|
| **Critical** | Remote code execution, leaked real secret, covert mic capture, PC control bypass | **BLOCK RELEASE** — fix & re-verify immediately |
| **High** | Unencrypted sensitive memory, broken permission gate, known high-CVE dependency | **BLOCK RELEASE** — fix or remove affected feature |
| **Medium** | Missing rate limit, overly broad local error detail, non-critical dep warning | Document with mitigation plan & target fix version |
| **Low / Info** | Minor hardening suggestion, style/lint notice | Track in backlog & changelog notes |

---

## 9. Reporting a Security Issue

If you discover a vulnerability or suspicious behavior in SAM:
1. Disable the affected module or plugin immediately (or switch to Offline/Safe Mode).
2. Do **not** paste secrets, API keys, or private memories into any public issue or commit.
3. Rotate any potentially exposed credentials immediately.
4. Log the issue locally and block the next release until verified fixed.

---

## 10. Open Security Questions

- **`OQ-09`** Encryption library, key storage, and forgotten-passphrase recovery flow.
- **`OQ-11`** Plugin sandboxing, process isolation, and signing requirements before third-party plugins are allowed.
- **`OQ-12`** Backup encryption and off-device backup options.
