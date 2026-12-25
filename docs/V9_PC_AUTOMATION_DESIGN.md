# SAM V9 — PC Intelligence & Automation: Design

V9 lets SAM look at this PC and act on it, only with your permission and a yes to exactly what
will happen. It is off by default and adds no package.

## Turn it on

```powershell
.\.venv\Scripts\python.exe -m sam pc on
.\.venv\Scripts\python.exe -m sam pc allow files
.\.venv\Scripts\python.exe -m sam pc folder add downloads --access write
.\.venv\Scripts\python.exe -m sam pc do files.organize folder=downloads
```

| Setting | Meaning | Default |
|---|---|---|
| `sam pc on` / `off` | Everything or nothing | off |
| `allow` / `forbid AREA` | `system`, `apps`, `files`, `documents`, `browser`, `development`, `terminal`, `settings` | only `system` (looking) |
| `folder add PATH --access read\|write\|run` | Folders SAM may use. The innermost rule counts | none |
| `app add`, `site add` | Apps and websites SAM may open | none |
| `confirm changes\|everything` | Ask before changes, or also before looking | changes |
| `open-apps listed\|any` | `any`: open every installed app without a question | listed |
| `revoke` | Takes back every permission and empties all lists | |

Only these commands change permissions. Nothing said in a conversation, and no workflow, can.
A permission you take back counts at once, even for an action that was already approved.

## How an action runs

1. **Scan.** The action looks at its target and changes nothing.
2. **Report.** You see the action, target, risk, each change, whether it can be undone, and warnings.
3. **Approve.** A yes creates a one-time code. It is tied to the SHA-256 hash of the whole plan,
   including the state of the target, and expires after 120 seconds.
4. **Execute.** SAM reads your settings again and repeats the scan. If anything differs, she stops.
5. **Verify.** She checks the result. Without proof she says "unchecked" or "uncertain", never "done".

| Risk | Examples | Approval |
|---|---|---|
| read-only | list files, `git status`, PC health | permission only |
| low | open an app, new folder, sort files with undo | yes, typed or spoken; none for opening apps with `open-apps any` |
| sensitive | Recycle Bin, edit a file, run project code, send a form, end a program | typed yes only |
| prohibited | shells, `git push`, disk tools, passwords, payments, security software | always refused |

`open-apps any` is a standing permission that you give by typing it. It covers opening installed apps
only. SAM cannot tell voices apart, so anybody she hears can then open an app. The log still names each
one. One sentence can open up to six apps. `confirm everything` is stronger and brings the question back.

One change runs at a time. An action with an unclear result is never repeated by itself. If SAM
runs with administrator rights, she only looks.

## What she can do

`sam pc actions` lists all 48 actions.

- **System:** processor, memory, graphics, drives, processes, startup apps, network adapters, and
  advice from fixed rules. She can open a Windows settings page and switch a startup app of your
  account off or on. Startup entries of security software are refused.
- **Apps:** list, open, switch, and close allowed apps. Closing asks the app nicely, so it can ask
  about unsaved work. Force is a separate, sensitive action. Windows, security programs, and SAM
  herself are protected.
- **Files:** list, find, read, find duplicates, create folders, move, rename, copy, sort, replace
  text, Recycle Bin, undo. She never overwrites and never deletes permanently.
- **Documents:** create and extend `.docx`, `.xlsx`, `.pptx`, `.md`, `.txt`, and `.csv`; reports;
  PDF. No Office is needed. PDF needs Microsoft Edge and holds the text only.
- **Browser:** open an allowed site in your own browser, or in SAM's own Edge window with an empty
  profile that is deleted afterwards. There she can read pages, fill and send forms, and download.
- **Development:** find tools, open VS Code, inspect a project, run its tests, find errors in a log,
  change one place in a file with a shown difference. `sam pc explain FILE` asks the local AI model.
- **Commands:** a fixed list such as `git status`, `python -m pytest`, or `npm test`. There is no shell.
- **Workflows:** `project check`, `tidy folder`, `document report`, `performance`, and your own.

```powershell
.\.venv\Scripts\python.exe -m sam pc workflow-add study "apps.open name=notepad" "apps.open name=spotify"
.\.venv\Scripts\python.exe -m sam pc workflow study
```

A workflow shows all steps first. The first step that does not clearly work ends it, and SAM says
what was not done.

## In a conversation

Say "open Notepad", "notepad band karo", "mera laptop slow kyun hai", "organize my downloads",
"start study", or "undo that". Fixed rules read this from your own words. The AI model takes no
part, so nothing that a model, file, or website says can start an action. `/pc ACTION` in
`sam chat` reaches every action. By voice, only small actions work.

A question that you did not hear to the end cannot be approved, and any answer except yes means no.

## Protection

- **Paths:** full paths only. `..`, network and device paths, hidden streams, and reserved names are
  refused. Links cannot lead out of an allowed folder.
- **Closed places:** Windows, program folders, AppData, SAM's data and settings, and files that may
  hold keys, such as `.env`, `.ssh`, and browser logins. Whole drives and your home folder cannot be allowed.
- **Programs** get a short list of environment variables, no keys. Time limits stop everything they started.
- **Git:** settings inside a project can name programs. If a project has such settings, even
  `git status` needs a typed yes.
- **Browser:** no debugging port; the link is a private pipe. Password, card, and payment forms are
  refused. Every new page address is checked before it is requested. Programs are not downloaded.
- **Log:** `data/pc/audit.jsonl` holds each request, approval, result, and check, but no contents.
  Entries are chained by hashes, so `sam pc history` notices changes. If the log cannot be written, nothing runs.

## Technology

| Choice | Instead of | Reason |
|---|---|---|
| Win32 through `ctypes` | pywin32, pywinauto | No new package |
| Edge over a private pipe | Selenium, Playwright | Edge is on every Windows 11 PC; no driver or open port |
| Office files written directly | Office automation, python-docx | Works without a licence; no new package |
| Fixed command list | A shell with a filter | A filter for a shell always has gaps |

The browser moved into `src/sam/pc_control/`, so that one gate serves everything.

## Speed

Measured on 2026-12-25 on a Core Ultra 9 275HX, plugged in.

| | Result |
|---|---|
| Start of SAM | 16.3 ms, V8: 16.5 ms |
| First use | 63 ms, 4 MB RAM |
| Added to each message | 1 ms |
| Idle | no processor time in 5 s, no thread, no graphics use |
| PC health / full overview | 0.5 s / 2.6 s |
| Sort 300 files | 0.35 s |

## Limits

- `run` access lets a project's code run with your own Windows rights. SAM cannot limit what that
  code does. Give it only to projects you trust.
- Allowed websites can load pictures and scripts from other sites, as in any browser.
- The log shows changes made by accident or by simple editing. A program with your Windows rights
  could write a completely new log.
- A workflow step that changes what a later step looks at makes the later step stop.
- The PC health check reads one moment. It gives hints, not a diagnosis.
- Plain requests understand common wordings only, and only the actions named above.
- `sam pc explain` uses the AI model, so its answer can be wrong.
- Screenshots, email, messages, and control of other programs' buttons are not part of V9.
