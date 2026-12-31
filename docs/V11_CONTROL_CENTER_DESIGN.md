# SAM V11: Performance, Control Center, and Windows App — Design

SAM opens with a double-click and is set up in a window. Daily use needs no terminal, editor, or
browser. Downloading models, backups of notes, and workflows of your own still need the terminal. The window is a new face for what V1 to V10 can do; it replaces nothing.

![Four pages of the Control Center](images/control-center.png)

## 1. Completion gate

Checked on 2026-12-27 by running the code, not by reading documents. V1 to V10 are tagged and
released (`v0.1.0` to `v1.0.0`). All tests of v1.0.0 passed, Ruff and Bandit were clean, and
`sam health` reported 8 healthy modules. No critical fault of an earlier version was found.

What the check found, and V11 changed:

- `sam version` loaded all of SAM. Commands loaded parts that they did not use.
- The library behind the voice (OpenBLAS in numpy) reserved about 740 MB for threads it never needed.
- After "free the speech models", more than 850 MB stayed reserved.
- Settings had no single place that knows their names, limits, and defaults.

## 2. Technology

### The window

Measured on the target computer with an empty window each, or judged from the size of the download.

| Choice | Memory | Until it shows | Verdict |
|---|---|---|---|
| **tkinter/ttk** (part of Python) | 30 MB | 0.3 s | **Chosen.** No download, no new package, no extra process |
| WPF through PowerShell | 121 MB | 1.1 s | Slower, a second process, two languages |
| PySide6 | not measured | not measured | Best looks and accessibility, but an 82 MB package to download and update |
| pywebview, Tauri | not measured | not measured | Needs WebView2, a browser engine with several processes |
| CustomTkinter | not measured | not measured | A package for what 300 lines of our own do |

**The price:** Tk 8.6 tells screen readers little about its controls. All controls work with the
keyboard and show where the focus is, and text has a contrast of at least 4.5 to 1. People who need
a screen reader are better served by the commands in the terminal.

### The program

| Choice | Verdict |
|---|---|
| **A small starter (`app/launch.pyw`) and normal shortcuts** | **Chosen.** Runs with the Python that is there. Starts in 0.4 s |
| PyInstaller | Needs a download, makes a large file, starts slower in the one-file form, and unsigned files of this kind are often reported by virus scanners |
| MSIX or an installer program | Needs a certificate, which costs money each year |

So there is no `SAM.exe`. The shortcuts belong to the user, need no administrator, and hold no
secrets. A computer without Python 3.12 needs that first.

## 3. Architecture

```
SAM.lnk ──> app/launch.pyw ──> desktop/main.py ──> window.py ──> pages/*
            (chooses the        (one window,       (Tk, main      │ only shows and asks
             version)            crash guard)       thread)       v
                                                              service.py ──> SamApp (V1 to V10)
                                                              (threads)  ──> settings/ (SettingsEngine)
                                                                         ──> monitoring/models.py
```

- **One process.** Only the main thread touches the window. Work runs in a few named threads, and
  results come back through one queue.
- **The window has no rules of its own.** Settings go through the settings engine, notes through the
  memory of V3, and everything on the PC through the permission gate of V9.
- **Settings are live.** `SamApp.apply_config` changes only what a setting touches. A new voice does
  not unload the AI model. Changes made in a terminal are noticed, too.

## 4. Performance

- **Lazy loading:** Each command loads its own part. numpy starts with one thread.
- **Models** are loaded when they are needed and freed after a while (`keep_loaded_minutes`), at
  once in `gaming_focus`, and early in `low_resource`. Two AI models are never loaded together.
- **Little memory:** While the window is open, SAM looks every half minute whether Windows runs out
  of memory, and then frees her own models that are not in use. **She never touches other programs.**
- **The graphics card** is asked only before a model is loaded. There is no permanent watching.
- **An idle window paints nothing.** Tests make sure of it.

### Before and after

v1.0.0 and V11 took turns on the same computer (Core Ultra 9 275HX, RTX 5060 Laptop 8 GB, 16 GB,
Windows 11, 2 to 3 GB of free memory). Medians of 12 starts, or of 4 runs.

| What | v1.0.0 | V11 |
|---|---|---|
| `sam version` | 319 ms | 203 ms |
| `sam health` (start, check, end) | 327 ms | 219 ms |
| Start inside the program | 11 ms | 6 ms |
| Memory after the start | 34.5 MB | 31.5 MB |
| Idle, without window | 0 % | 0 % |
| End | 13 ms | 12 ms |

With the real models, one run each:

| What | v1.0.0 | V11 |
|---|---|---|
| Memory reserved with speech recognition | 3,923 MB | 3,185 MB |
| Reserved after the speech models are freed | 867 MB | 120 MB |
| Threads with speech recognition | 35 | 12 |
| Load speech recognition | 2.5 s | 2.3 s |
| Load the voice | 1.5 s | 0.9 s |
| First words of the AI model, with loading it | 9.0 s | 7.8 s |
| First words after that | 0.12 s | 0.11 s |
| Memory on the graphics card with the AI model | 2,856 MB | 2,856 MB |
| Free everything | 0.35 s | 0.42 s |

Differences of a few tenths of a second in this table can be chance. The memory is a clear gain:
"reserved" is what Windows sets aside, not all of it is filled.

The window is new, so there is nothing to compare it with:

| The window | |
|---|---|
| From the double-click until it shows | 0.38 to 0.41 s, once 1.0 s for the first start |
| Memory | 54 to 56 MB, 91 MB after some minutes of use |
| Idle, avatar hidden | about 1 % of one core |
| Idle, avatar moving | 5 to 7 % of one core |
| Until it is gone, until SAM has ended | 0.05 s, 0.16 s at most |

"Cold", right after Windows has started, was not measured.

## 5. Settings

`sam/settings/catalog.py` names every setting once: its label, help, kind, limits, and page. The
window is built from it, and a test makes sure that each setting exists and is shown.

- **Checked** by the same rules as the config file. One wrong value stops the whole change.
- **Safe on disk:** A lock, a backup of the file before, and an atomic write. A damaged file is
  never overwritten by a change.
- **Several programs at once:** Before saving, SAM reads the newest file and adds only what this
  program changed. So a window and a terminal do not undo each other, and a permission that was
  taken back stays taken back.
- **More access needs a yes** to exactly that: a permission, a folder, the microphone, less asking,
  or the end of incognito. Less access never asks.
- **Files:** An export has no notes and no keys. An import changes style, but **never permissions**.
- **Reset** for one part or everything, always with a backup.

## 6. The window

| Page | What it does |
|---|---|
| Home | State, quick controls, what SAM uses |
| Chat | Conversation by typing. Follows what is said by voice |
| Personality | Seven modes, modes of your own, warmth, playfulness, length, language |
| Voice | Voice, speed, volume, test, devices, recognition, wake words |
| Avatar | Size, place, always on top, movement, expressions |
| AI models | What is there, what it needs, why not, load, free, choose |
| Features | Each part on or off, what needs it, why it does not work |
| Memory | Read, add, change, delete, and save notes; incognito |
| Permissions | Microphone, camera, areas, folders, apps, websites, devices, log, take all back |
| System | Colors, icons, updates, settings files, report |

**Not possible:** The pitch of the voice cannot be changed, because the engine has no such control.
The core of the personality and its safety rules are not settings.

The microphone stays closed until you press "Start listening" or choose that SAM listens as soon as
she opens. A yellow line shows whenever she hears or sees something. The icon by the clock gets a
yellow dot at the same time, because the window can be closed. Notes leave the screen and the
memory of the window when you leave the page.

## 7. Install, update, go back

```
SAM/
├── app/                 made by "sam app install", not in Git
│   ├── launch.pyw       the starter
│   ├── current.json     which version runs, and which one was before
│   └── versions/1.2.0/  installed versions
├── config/ data/        yours; an update never writes here
└── backups/before_update/
```

- **Install:** `Install SAM.cmd` on a new computer, or `.\sam app install`. It makes the icons on the
  desktop and in the Start menu and an entry under Installed apps. Nothing starts with Windows
  unless you turn it on.
- **Uninstall** removes these. Your settings, notes, and models stay.
- **Uninstall never deletes by guessing:** It removes only the files that SAM made, by their names,
  and only shortcuts that lead to this folder. A file that is in use stays, and SAM names it.
- **Two SAMs on one computer:** The second one does not take over the shortcuts of the first.
- **One window:** Opening SAM again brings the open window to the front.
- **The terminal** uses the same starter, so `.\sam` runs the version that the window runs. If a new
  version does not even start, `.\sam app rollback` is done by the version before.
- **Updates** happen only when you press the buttons. SAM asks GitHub for the newest release,
  downloads one file from this project over HTTPS, compares its SHA-256 with the one GitHub names,
  checks every file in it, and refuses anything that does not belong to SAM.
- **Trial:** The new version starts once in an empty folder with a copy of your settings. Only then
  it is used, and your settings and notes are copied before. The last three copies are kept, and
  `sam memory wipe` removes the notes in them. The access key of the smart home is not copied.
- **Going back:** With a button. If a new version does not get its window open twice, the starter
  goes back by itself.
- **After two crashes in a row** SAM opens without turning anything on by herself.

**The limit:** The files are not signed. Whoever controls the GitHub account of the project controls
the updates. If you work with the source code, its version counts as long as it is newer than the
installed one.

A release needs the file for updates: `python tools/build_package.py`. The same source always gives
the same file.

## 8. Use

```powershell
.\sam app install
```

| Command | What it does |
|---|---|
| `.\sam app` | Open the window |
| `.\sam app status` | How SAM is installed |
| `.\sam app check`, `.\sam app update` | Look for a new version, use it |
| `.\sam app rollback` | Go back to the version before |
| `.\sam app report FILE` | Write a report without private contents |
| `.\sam app uninstall` | Remove the icons |

## 9. Limits

- The window talks only in English. SAM herself talks in all three languages.
- Screen readers: see section 2.
- Updating from GitHub was tested with stand-ins and with real packages from this computer, because
  no release has a file for updates yet.
- `Install SAM.cmd` was not tried on a computer without Python packages.
