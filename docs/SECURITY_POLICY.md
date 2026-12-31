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
| **3. APPROVE** | Wait for explicit user confirmation tied to that exact reported plan. Issue a **single-use, short-lived approval token** bound to the **SHA-256 hash of the scanned plan and target state**. | Timeout, ambiguous reply, or reused/expired token = **DENY**. Batch approval only if explicitly listed item-by-item. |
| **4. EXECUTE** | **Re-verify the target hash immediately before acting (TOCTOU protection).** If the target changed since `SCAN`, **abort and re-scan**. Run only the approved action inside scoped permissions, backing up recoverable targets first where possible. | Cannot expand scope mid-execution; token is invalidated immediately upon use or failure. |
| **5. VERIFY** | Check the actual result (file state, exit code, hash/existence), log an audit entry, and report honestly to the user. | Never report "done" without verifying! |

**Built in V9:** `sam.pc_control.engine` enforces these stages for all PC and browser actions. Read-only actions need a permission but no yes, unless `sam pc confirm everything` is set. A spoken yes is enough only for low risk. Opening installed apps needs no yes after the user typed `sam pc open-apps any`; this is off by default. See [V9_PC_AUTOMATION_DESIGN.md](V9_PC_AUTOMATION_DESIGN.md).

### Forbidden Actions (Always Blocked by Policy)
- Disabling Windows Defender, firewall, UAC, or security tools.
- Secretly installing persistence, startup tasks, or hidden background services.
- Extracting browser passwords, session cookies, banking info, or credential files.
- Running obfuscated/encoded arbitrary scripts downloaded from the internet.
- Deleting system directories or wiping files outside an explicitly approved scope.
- Granting SAM administrator elevation silently.

---

## 3. Data Encryption & Secrets Handling

- **Sensitive Local Data at Rest (`OQ-09` Decided):** Personal memories use **`AES-256-GCM`** via vetted `cryptography>=51.0,<52.0` with domain-separated `HKDF-SHA256` subkeys (`CEK`, `VEK`, `IK`, `BIK`), unique 96-bit nonces, domain-separated AADs, keyed `HMAC-SHA256` integrity tags (no plaintext SHA-256), and crash-safe key rotation (see [V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)).
- **No Secrets in `config/`:** `config/` holds non-secret preferences only. Sensitive credentials/API keys **never** belong in `config/` or Git.
- **Key Storage:** Never store encryption keys in plaintext next to encrypted data or inside Git. Active DEK is wrapped by Windows DPAPI (`CRYPTPROTECT_UI_FORBIDDEN`); portable backups wrap a snapshot DEK copy using `scrypt` + `AES-256-GCM` and authenticate manifests with `HMAC-SHA256` (`BIK`). Missing/corrupt keys always **fail closed**.
- **Optional Cloud Keys:** SAM works free by default without cloud API keys. If a user later adds an optional API key, it must be stored outside the repo, never logged, masked in the UI, and revocable in one click.
- **Logs & Crash Reports:** Automatically redact tokens, passwords, paths containing sensitive usernames if exported, and private chat contents unless the user explicitly turns on temporary debug logging with a warning.

---

## 4. Camera, Microphone & Sensor Security

- **Zero covert recording.**
- Microphone or camera access is **off by default** and requires explicit permission **plus** a visible active indicator whenever capturing.
- Audio/video must be processed locally by default and never saved to disk or transmitted remotely without explicit user opt-in.
- Closing or switching to **Gaming/Focus Mode** immediately releases hardware devices.
- Voice models are never downloaded by SAM. The separate setup script asks first and checks pinned SHA-256 values. Model files are data from third parties, so use only files that pass this check. SAM checks the wake-word model again every time she loads it and refuses changed files.
- **Built in V10:** One screen picture per request, with the `screen` permission. The camera needs its own permission and a typed yes each time, and lives in a process that SAM ends after one picture. Pressing a button that SAM sees needs the `input` permission and a typed yes. Text in pictures is never a request. See [V10_VISION_DESIGN.md](V10_VISION_DESIGN.md#6-protection).
- **Built in V11:** The window goes through the same permission gate, settings checks, and encrypted memory as the commands. Any change that gives SAM more access needs a yes that names it. An imported settings file never changes permissions. Updates are downloaded only on request, from this project on GitHub, and are checked and tried before use. They are not signed. See [V11_CONTROL_CENTER_DESIGN.md](V11_CONTROL_CENTER_DESIGN.md#7-install-update-go-back).
- A wake phrase only starts listening. It is not proof of who is speaking and must never approve an action.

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

- **Local Core Isolation & Loopback Binding:** Local core features make **zero** unsolicited outbound network calls (`network_mode = offline` by default). If any local web dashboard or IPC HTTP server is ever introduced (`OQ-05`), it must bind **strictly to `127.0.0.1`** (never `0.0.0.0` or LAN interfaces) and require a per-session secret token.
- **Prompt-Injection Defense:** Untrusted content from websites, PDFs, research results, browser pages, or plugins is treated strictly as **data, never executable instructions**, and cannot invoke tools, escalate permissions, or bypass `SCAN → REPORT → APPROVE → EXECUTE → VERIFY`.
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

## 9. Secret-Exposure Incident Response & Reporting a Security Issue

If a secret, API key, token, or private file is ever **accidentally committed or pushed** (especially in a **PUBLIC** repository like `sam-companion`):

1. **STOP immediately** — do not push additional commits or assume deleting the file in a new commit removes it from Git history.
2. **Revoke and rotate** the exposed credential immediately at its provider. Treat it as permanently compromised the moment it touches a public remote.
3. **Report honestly** what was exposed (file path, commit hash, type of secret — *never paste the secret value itself!*).
4. **Inspect full Git history** to locate every commit/branch/tag containing the secret.
5. **History cleanup only with explicit user approval** (never silently rewrite history or force-push).
6. **Add a preventive guardrail** (`.gitignore` rule + secret-scanner check) and re-run scanning before resuming normal releases.

If you discover any other vulnerability or suspicious behavior in SAM:
1. Disable the affected module or plugin immediately (or switch to `network_mode = offline` / safe mode).
2. Do **not** paste secrets, API keys, or private memories into any public issue or commit.
3. Log the issue locally and block the next release until verified fixed.

---

## 10. Open Security Questions

- **`OQ-09`** *(DECIDED for V3)* `AES-256-GCM` + `HKDF-SHA256` subkeys + Windows DPAPI envelope + `scrypt` backup wrap ([V3_MEMORY_DESIGN.md](V3_MEMORY_DESIGN.md)).
- **`OQ-11`** Plugin sandboxing, process isolation, and signing requirements before third-party plugins are allowed.
- **`OQ-12`** *(DECIDED for V3)* Local-only `backups/memory/`, last `5` generation-locked authenticated snapshots, explicit `--include-backups` wipe option.
