# V11 Performance, Control Center & Windows App — Status Report

Built on `v1.0.0` and released as `v1.1.0`. State on 2026-12-31, at the release
([notes](V011_RELEASE_NOTES.md)). "Stand-in" means a program made for the tests that answers like
the real thing.

## 1. Result per milestone

| Milestone | Status | Basis | Not tested |
|---|---|---|---|
| V11.1 Audit and baseline | PASS | V1 to V10 are tagged and released; all their tests passed; no critical fault | — |
| V11.2 Performance | PASS | Measured in turns with v1.0.0 | Start right after Windows has started |
| V11.3 Resource and model manager | PASS | Stand-ins and the real models | Real shortage of memory with other large programs |
| V11.4 Settings engine | PASS | Wrong values, damaged files, two windows at once, files of V1 to V10 | — |
| V11.5 Control Center | PASS | The real window in tests; pictures of the pages in light and dark | Screen readers, more than one screen |
| V11.6 Customization | PASS | Real settings files, a running SAM | Pitch: **not possible** with this voice |
| V11.7 Memory, privacy, permissions | PASS | Real encryption, every button with "no" and the main ones with "yes" | Phone and smart home with real devices |
| V11.8 Launcher | PASS | Real icons on this computer, opened from both, three starts give one window | Icon by the clock judged by a person |
| V11.9 Install, update, recovery | PASS with stand-ins for GitHub | Real packages, tampered packages, failed trials, going back | **A real update from GitHub,** `Install SAM.cmd` without packages |
| V11.10 Integration | PASS, except the parts above | Full suite, scans, measurements | **Listening from the window by a person** |

## 2. Performance

See the [design](../V11_CONTROL_CENTER_DESIGN.md#before-and-after). In short: commands start in 0.2
instead of 0.3 s, speech reserves 740 MB less, and 120 instead of 867 MB stay reserved afterwards.
The answers of the AI model are as fast as before.

## 3. Window and settings

Pictures and pages are in the [design](../V11_CONTROL_CENTER_DESIGN.md#6-the-window).

## 4. Starter, icons, installation

On this computer: icons on the desktop and in the Start menu, and an entry under Installed apps. The
window shows 0.38 to 0.41 s after opening the icon (1.0 s once), and the program ends within 0.16 s.
There is no `SAM.exe`; the reasons are in the [design](../V11_CONTROL_CENTER_DESIGN.md#the-program).

## 5. Found and repaired while testing

- The idle window used 39 % of a processor core, because it painted buttons again and again from tiny
  pieces. Now about 1 % (5 to 7 % with the moving avatar). A test watches this.
- Python could free parts of the window in the wrong thread, which can crash Tk.
- The Memory page accepted passwords, although it said that it refuses them.
- Some messages in the window told the user to type a command.

Before the release, reviewers who had not written the code searched it for faults. They were AI
agents, not people. The first round found 52 faults, one of them serious enough to stop the release.
The second round checked the repairs and found 28 that were new or left over. The most important:

- **Permissions could come back.** A window with old settings could undo a permission that was taken
  back in the terminal. Changes are now added to the newest file, entry by entry.
- **Update and uninstall could delete a folder called `app`** that belonged to another project. Now
  SAM touches only what she made, by name.
- **The key of the smart home** could be sent to another address after settings were changed. It is
  now bound to its server and is not copied before updates.
- **A new version that does not start** could not be left from the terminal.
- **`Install SAM.cmd`** stopped for ever at a half-unpacked `pip`.
- **`.\sam` ignored updates** in folders with Hindi letters in their names.
- **A message was lost** if it was sent while the answer of the last conversation was still ending.
- Two programs that saved at the very same moment could get a wrong "busy" message.

Accepted: Start can say "Voice is
busy" while settings are being applied; a terminal command that takes away an inner folder does not
ask, even if the folder around it is allowed more.

## 6. Security and privacy

- Bandit reports nothing in SAM herself. `pip-audit`, `pip check`, and a search for secrets found
  nothing real.
- More access needs a yes that names it. Imported settings never change permissions.
- Packages with changed files, extra files, paths that lead outside, links, a wrong checksum, or a
  redirect away from GitHub are refused.
- The report about problems was tested to hold no folder names and no name of the user.
- The updates are **not signed**. No person other than the owner has reviewed this version.

## 7. Tests

2,769 passed, 0 failed, 13 skipped, over 63 files. V10 had 2,525 passed. No earlier test was
weakened. Some were adapted where a function got a new form, a text moved, or a rule became stricter. All of SAM is covered to 91 %. Least covered is `desktop/main.py` (51 %), which was tried with
the real program instead.

## 8. Changed files

New: `src/sam/desktop/`, `src/sam/settings/`, `src/sam/monitoring/models.py`,
`src/sam/cli/app_cli.py`, `Install SAM.cmd`, `tools/build_icon.py`, `tools/build_package.py`, and
four test files. Extended: core, voice, conversation, and avatar, so that settings count at once.

| Content | Commit |
|---|---|
| V11.2, V11.3 | c8acb37 |
| V11.4 | 5ad7678 |
| Spoken and typed conversation for the window | c0b29d3 |
| V11.5 to V11.9 | 8090337 |

| V11.10: documents, version | 46a231f |
| Repairs after the first review | 592e9c3, 3259d5d, 366b8c1, b4cee32 |

The repairs after the second review and this report follow in a later commit.

## 9. Ready for a release?

Yes, with the limits above. The release needs the file for updates from
`python tools/build_package.py`. Without it, SAM can only point to the page.
