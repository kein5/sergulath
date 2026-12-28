# Changelog

All notable changes to SERGULATH are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the version in `pyproject.toml`.

## [Unreleased]

### Added

- `watch summary --overlay-key KEY --require-transition visible|hidden` checks for a recorded visibility change.

- `watch summary --overlay-key KEY --require-final visible|hidden` checks the last recorded sample.
- `watch summary --overlay-key KEY --require-hidden` requires a sample that found the overlay hidden.
- `watch summary --overlay-key KEY --require-visible` exits 1 if no sample shows the overlay.

- `watch summary --overlay-key KEY` counts visible, hidden, not found and missing samples from a saved recording.

- A bundled `trimasel` profile for observing six OpenVR overlays on Windows. Hardware verification is pending.

- `suite plan` and `suite run` accept `--require-profile` to catch commands that would silently default to ASTAROT before setup runs.
- `profiles check --for logs` checks the app log path and optional fallback paths without opening any log files.
- `profiles check --for app-window` checks the fields for `app press` and `app type` without requiring caption labels.
- `profiles check --for app-home` checks the window and labels needed to return to the main page.
- `profiles check --for app-process` checks process names without requiring an executable path.
- A starter suite for your own app, `examples/myapp-suite.toml`, to go with the starter profile. Its cases only read, and [docs/profiles.md](docs/profiles.md#write-a-suite-for-your-app) says how to use it.

### Changed

- `suite plan` and `suite run` check the target and aiming settings of `overlay press --at` before setup. Invalid coordinates used to fail only after setup ran.
- `audio check` refuses to listen for less time than `--min-active` (exit 2) unless a command follows `--`. It answered silence whatever was playing, so `--expect silence` passed.
- `suite run --record` also keeps a log of a command whose time is up, with what it printed until then. It kept none, so the record had nothing on the steps that hang.
- `suite run` and `suite plan` refuse a case file (exit 2) in which a `sergulath` command to be run has an action or option that it does not have, or presses an overlay button missing or invalid in its profile, and name the case and step. The mistake was found in the middle of a run, after setup had restarted SteamVR, and `suite plan` said nothing. A step whose `exit` has 2 is let through, as is a profile path that does not exist yet.
- `suite run` leaves out setup and teardown when no case will run, as with a long case and no `--slow`, and says so on stderr. It stopped the app and started it again, twice, and tested nothing. `suite plan` shows the same. Such a run now exits 1 instead of 0, because it tested nothing.
- `--help` names every action, every option that a command needs, and what each option and argument is for. `watch summary`, `profiles check` and `controller pose --show` were missing from the notes of their commands, and 14 options and arguments had no explanation.
- `soak` ended by Ctrl+C prints a summary of the samples taken so far, marked `interrupted`. It still exits 4 and never passes. A run of 30 minutes stopped after 25 said nothing about its memory or its overlays.
- `audio check ... -- COMMAND` refuses a command that cannot start (exit 2) before it looks for the device, as `hmd run`, `driver run` and `frame worn run` do. It found out while it was already listening, and exited 4. On Windows all four also refuse a folder given as the command.

### Fixed

- Without a profile, `watch` now records one row per distinct `--overlay` key per sample, in first-seen order. Repeating a key could previously produce conflicting observations for the same sample.

- `profiles check --for overlay` now checks legacy entries too. Neither overlay table accepts a NUL in a key, which would truncate the key sent to OpenVR.
- `overlay press` keeps `--profile` and `--format` given before `press`. It used to fall back to ASTAROT and text output.
- `overlay --save`, `caption check --save` and `frame overlays --save` save an image in the folder asked for whatever the overlay's key: characters that a file name cannot hold (including DEL) and the first letter of Windows reserved device names (`CON`, `NUL`, `AUX`, `PRN`, `COM1`–`COM9`, `LPT1`–`LPT9`) are written as `%XX`. A key with `/` could not be saved, `../` was written outside the folder, and `CON`/`NUL` hit Windows device names instead of creating a file.
- `png.encode_rgba` refuses non-positive or above-PNG-limit (`> 2^31 - 1`) image dimensions with `ValueError` instead of writing a 0-pixel PNG or failing in `struct.pack` with `struct.error`.
- `overlay` and `caption check` verify that `GetOverlayImageData` fits inside the readback buffer, retrying cleanly when an overlay grows between the size probe and pixel read instead of slicing truncated pixel data and failing later during PNG encoding.
- `logs` also reads the log that SteamVR moves aside when it starts (`vrserver.previous.txt`, `vrcompositor.previous.txt`). After a crash and a restart, the lines from before the crash were missing without a word, also with `--minutes 0`.
- `caption check --save` saves the caption in the colours of the headset for an app that draws it as a texture (the profile's `[overlay_pixels]`), as `overlay --save` does. Red and blue were swapped.
- `overlay` and `caption check --save` name a value in the profile that they cannot use and exit 2 before they connect to SteamVR. With `bgra = "KEY"` in place of a list, `overlay --save` swapped red and blue and exited 0. Other mistakes ended in an internal error. A profile without any `[overlays]` now also exits 2, unless `--key` names the overlays.
- On Linux, a command that is told to end by `kill`, `timeout` or a closed terminal undoes what it changed, as after Ctrl+C, and exits 4. It ended on the spot: `frame worn run` left the headset awake, `suite run` skipped its teardown, and after `kill` the command they ran went on alone. Read-only commands still end on the spot. A command under `nohup` still outlives its terminal.
- `logs` takes seconds, not minutes, when a log has very many lines in a row without a time, such as a dump. 100,000 of them took 9 s, and 300,000 (22 MiB) were not done after 45 s.
- `logs` puts lines from before a daylight saving change at the time they were written. It gave every line today's offset from UTC, so older SteamVR lines were an hour off, out of order with the app's lines and wrongly kept or dropped by `--minutes`.
- `logs` reads an app's log whose lines start with any ISO 8601 time that names its zone, such as `2026-12-25T10:00:00.123Z`, and says so on stderr when it can read the time of no line. It knew only ASTAROT's `2026-12-25 10:00:00,123 UTC` and left out the log of another app without a word.
- `app press`, `app type`, `app home` and `caption sample` end on Windows too when the app never answers: they exit 1 a minute after the waits for the controls have passed. They used to wait for ever. On Linux, a `--timeout` of more than about 24 days no longer makes `app press` fail.
- `app press`, `app type`, `app home`, `caption sample` and AT-SPI window inspection return a structured error (or no windows for `top_windows`) instead of raising `JSONDecodeError` or `AttributeError` when the PowerShell UI Automation or AT-SPI helper exits 0 with non-JSON or non-object output.
- `suite run` on Linux interrupts a step whose time is up as Ctrl+C would, with what it started, and gives it 3 minutes to undo what it did. It killed the step alone: the command of `frame worn run -- CMD` went on, and the headset stayed awake with its displays lit.
- Linux `/proc/<pid>/stat` parsing (`linux_process_state`, `parent_map`, and process-group liveness checks during timeout cleanup) ignores empty, truncated or malformed entries without misparsing fields or raising `ValueError`.
- `suite run` on Windows goes on to the next step when a step's time is up, also when a program that the step started keeps its output open. It waited for that program to end, however long that took, so `timeout` had no effect on such a step. That program still goes on, as before.
- The bundled ASTAROT suite counts E17 (the popup) as unsupported. The case pressed the launcher's language button, which ASTAROT 0.9.0 and its bundled profile no longer have, so a run of the whole suite always failed (exit 1).
- `asr serve` and `tts serve` print every caption sent and every request answered when Ctrl+C ends them. The ones from the last 0.2 seconds were left out, so a check that counted them came up short.
- `asr serve` refuses blank `--text` and `--speaker` values (exit 2) before starting the server, matching `--model`. Previously empty or whitespace-only values were accepted and sent as blank captions or speaker labels.
- `tts serve` refuses a port that another server uses on Windows too (exit 4), as `asr serve` does. It said "serving" while the requests still went to the other server, so its record stayed empty as if the app had asked for no speech.
- `tts serve` refuses a `--seconds` longer than 300 (exit 2) and answers 400 to a POST whose `Content-Length` is over 1 MiB without reading the body. Very large values tried to allocate gigabytes of audio or request data in memory.
- `tts serve` answers 400 to a request whose body or length it cannot read, and says on stderr why it refused a request. It closed the connection and printed a traceback, and a request for another format than `pcm` got its 400 without a word in the output. An app that closes the connection before the end of the audio, as on a stop or a mute, no longer causes a traceback either.
- `audio check --save`, `tts serve --wav` and `view save --out` refuse space-only paths on Windows (exit 2), matching the other path options. Windows resolves a space-only path to the current folder.
- `audio check --save` refuses a place that cannot take the file before it runs the command after `--` and listens (exit 4). It found out at the end, so the command had sent its message to the app and the answer was lost. When the disk is full at the end, the answer is printed before the exit code 4.
- `audio check` on Windows stops and closes the WASAPI loopback stream in `finally` before `PyAudio.terminate()` even when the command after `--`, `start_stream`, or listening raises or is interrupted. Previously an error skipped `stop_stream()` and `close()`.
- `asr serve` goes on with a session after a message that it cannot use, and says on stderr what was wrong with it. A `session.update` with a null in it, or a message that is no JSON object, ended the session with a traceback. After broken JSON or a misspelled type, no caption came and nothing said why.
- `asr serve` refuses HTTP handshake headers over 64 KiB with 431 and closes a WebSocket session with status 1009 (Message Too Big) when a frame or reassembled message exceeds 4 MiB, without reading the oversized payload.
- `asr serve` reads a message that an app sends in several WebSocket frames, as Chromium does with a large one (Edge: at 128 KiB or less). It took the first part for a broken message: a `session.update` sent like that brought no captions, and stderr blamed the app.
- `overlay press` aims right on an overlay whose size SteamVR gives only when asked again, and on one whose pixels are not square. It took such an overlay for square and missed any spot away from its centre.
- `headset_view.overlay_size` retries when SteamVR initially reports a zero or non-positive texture size and falls back to `1.0` for non-positive or non-finite texture bounds or texel aspects, preventing negative or `NaN` overlay heights.
- `overlay press --expect-visible` and `--expect-hidden` verify that the expected overlay exists before connecting or moving the virtual controller, returning a structured error instead of raising an uncaught `OverlayError`, and handle a target overlay disappearing during hover cleanly without clicking.
- `frame` and `watch --frame` refuse blank, leading-`-`, `@`, whitespace or control-character values for `--host`, `--user` and `--frame-host`, plus an empty `--identity` (exit 2), and pass `--` to `ssh` and `scp` before `user@host`. Previously `--user=-o...` passed an option straight to `ssh`, and `--identity=""` passed `-i .`.
- `frame worn on` and `frame worn run` refuse a `--timeout` below 10 seconds (exit 2). The headset has to stay awake for 10 seconds, so a shorter one changed its setting and then failed, also on a headset that woke at once.
- `frame overlays --key` preserves commas inside overlay keys by sending `SERGULATH_KEYS_JSON` to the headset probe. Previously a key like `a,b` was split into two nonexistent keys `a` and `b`.
- `overlay` and `frame overlays` refuse a blank `--key` (exit 2), as `watch` and `soak` do. `frame overlays` left it out without a word, so `--key A --key "$UNSET"` exited 0 for A alone.
- `placement.read()` and `placement.world_matrix()` reject negative tracked-device indices (such as `-1`) as absent instead of wrapping around `poses[-1]` to the last device slot.
- `logs` refuses a blank `--grep`, `view save` a blank `--title`, and `view screenshot` a blank or unsafe `--name` (exit 2). `logs --grep "$UNSET"` printed every line and exited 0, `view save --title "$UNSET"` saved any window of SteamVR's monitor that has no title, and `view screenshot --name ../escape` asked SteamVR to write outside `--dir`.
- `view screenshot --name` also refuses Windows reserved device names (`CON`, `NUL.`, `COM1.` etc.) on every OS (exit 2) before connecting to SteamVR, preventing `NUL._preview.png` from targeting a Windows device name.
- Windows window capture (`window_capture.capture_client`) checks the handles returned by `GetDC`, `CreateCompatibleDC`, `CreateCompatibleBitmap` and `SelectObject`, raising `OSError` immediately and releasing only acquired GDI handles instead of proceeding with null handles or leaking DCs.
- `caption sample stop` checks that the app is back on its main page, as `app home` does, and exits 1 when it is not. With the app's UI in another language than `--lang` it found no button, said "sample stopped" and exited 0 while the sample went on. It now also says when no sample was being sent (`was_sending` in JSON).
- `steamvr start` ends only when SteamVR stays up and takes clients, and exits 4 when it does not. It used to report a start after 8 seconds without looking again. Every command that restarts SteamVR now also tries once more when SteamVR quits in those seconds.
- `steamvr status` ignores non-file `vrserver.txt` entries, reads the startup version backwards from the tail in bounded chunks, and reports `version: null` instead of failing if `vrserver.txt` is locked or rotated mid-read.
- A damaged `openvrpaths.vrpath`, SteamVR's list of its folders and drivers, is named with what is wrong and what to do. `settings`, `hmd`, `driver` and others said only `JSONDecodeError: Expecting value`, and `hmd off` left SteamVR stopped. It now refuses before it stops SteamVR. A file that begins with a byte order mark is read, as `vrpathreg` does. It was refused too.
- `chaperone` snapshots and virtual-headset universe backups now include nanoseconds, a per-tick sequence number and a UUID in their file names, matching `settings` snapshots. Two snapshots taken in the same second previously shared a file name and overwrote the earlier backup.
- On Windows, an app is found by its process name whatever letters the name has. `app status` said that an app called `日本語.exe` was not running on a Windows in a Western language, because `tasklist` lists it as `???.exe`. The commands now read the processes from Windows itself.
- On Windows, a running program with a letter such as "ü" in its name no longer makes the commands that look at SteamVR's or the app's processes fail (`app status`, `steamvr status`, `lock diagnose` and others, exit 4). They read the list from `tasklist` in Python's default encoding, not in the one it is written in.
- `soak` no longer calls every overlay a caption when it says why a run failed.
- `soak` fails when the app has ended and its process id was given to another program. It went on with that program and could pass (exit 0) after the app had crashed.
- `soak --csv` refuses the file of the selected profile (exit 2), as `watch --csv` does. It replaced the profile with its samples. Both also keep an earlier record until the first new sample: when SteamVR was not running, they had already emptied the file.
- `soak` and `soak.planned_samples()` reject overflowing `--duration` / `--interval` ratios (such as `1e308` / `1e-308`) with exit code 2 (`ValueError`) before loading a profile or creating `--csv`, instead of failing with an unhandled `OverflowError` (exit 4).
- `watch --profile` names the keys given with `--overlay` that the profile lacks. It left them out of the record without a word, so a misspelled key showed only afterwards.
- `settings` handles non-object top-level entries in `steamvr.vrsettings` safely: `get` treats them as absent, removing a key leaves them alone, and `put`/`apply` refuse to write into a non-object section with a clear error before creating any snapshot or lease hold. Previously they failed with `AttributeError` or `TypeError`.
- `hmd run`, `driver run` and `frame worn run` check the command after `--` before they change anything, and exit 2 when it cannot start: no such program, or a `sergulath` command with a mistake in it. A misspelled command restarted SteamVR twice, or changed the headset's settings and back, before it failed.
- `frame worn off` (`frame_worn.restore`) validates the `host` and `user` recorded in a snapshot with `frame.validate_ssh_name` before invoking SSH, rejecting non-string or unsafe values as a damaged snapshot instead of passing them to `ssh`.
- The scripts in `examples/` check their arguments and answer with SERGULATH's exit codes. `astarot_launcher_e2e.py 0` pressed nothing and exited 0 as if every press had worked, and a failed command or a missing SteamVR looked like a panel that did not open (exit 1). `list_overlays.py` ended in a traceback for a wrong profile or without SteamVR.
- On a PC without Rust, OpenSSH or SteamVR, `driver build`, `frame` and the commands that read SteamVR's settings (`settings`, `sleep`, `hmd on`) say what is missing and what to do. They said only `FileNotFoundError`, on Windows without the name of the program, or that a folder "is not in openvrpaths.vrpath".
- `fake_asr.messages()` resets its frame reassembly buffer after yielding a final WebSocket frame and ignores stray continuation frames instead of re-concatenating or retaining the previous message's bytes.
- `driver build` and the other commands that use the virtual controller driver work after `pip install .`, as the README describes. In the folder of the cloned repository they said "run from a checkout of the repository", because they looked for the driver's sources beside the installed package.
- `driver build` refuses a blank `--cargo` or `--toolchain` (exit 2) before checking or running cargo. Previously `--toolchain ""` silently fell back to the default toolchain and blank values failed late with exit 4.
- The virtual controller driver normalises large finite rotation quaternions without overflowing their squared length to infinity (which used to produce a zero quaternion `[0, 0, 0, 0]`).
- `controller pose --show` refuses a `--distance` of 0 or less (exit 2). It held the overlay at the head or behind it and reported success.
- `settings show`, `set` and `restore` reach the settings of one app, which SteamVR keeps in a section with dots in its name, such as `steam.app.438100`. `show` called them absent, and `set` wrote them into a section `steam`, which SteamVR does not read, and reported success.
- `settings show` refuses malformed key names (not `section.name`) with exit code 2 before reading SteamVR's settings file, matching `settings set`. Previously it read the file and exited 4 with `ValueError`.
- Commands that change SteamVR's settings at the same time in one folder, as scripts and agents do, wait for each other. Of four `settings set` at once, about half of the changes were lost although each command exited 0, and `settings restore` could leave a file that is no JSON, which SteamVR cannot read.
- `settings set --restart` and `view open` start SteamVR again when they stopped it and then could not change anything, as `hmd on` does: in a folder where `records/` cannot be written, on a full disk or after Ctrl+C. They left SteamVR stopped. When SteamVR does not come back either, all three also say what went wrong first.
- A command that cannot write SteamVR's settings, as on a full disk or while another program has the file open, leaves nothing to undo, starts SteamVR again when it stopped it, and names the file. It kept a snapshot of a change that was never made and left SteamVR stopped until that was undone. `settings`, `sleep`, `hmd`, `view` and `chaperone restore` also keep SteamVR's file a link when it is one, and keep its permissions on Linux.
- Atomic file writes (`driver.replace_file`) use a unique per-write temporary file name (`.<name>.<pid>.<random>.sergulath-tmp`) instead of sharing `<stem>.sergulath-tmp`, so concurrent writes to sibling files with the same stem never clobber or unlink each other's temporary file.
- `suite.load()` validates each entry in `case.steps` (requiring a table, rejecting unknown or internal keys with known-key hints, and requiring `run`) and raises `CaseFileError` instead of leaking raw `TypeError` messages from `Step.__init__`.
- `settings restore --restart`, `view close`, `hmd off` and `chaperone restore` start SteamVR again when they stopped it and then could not put anything back, and can be run again. They left it stopped without a word. When `hmd off` puts back the settings but not the play area, it says that SteamVR remains stopped and what to run.
- `upgrade.check_channel()` validates that the fetched manifest, `platforms` table and platform entry are JSON objects and treats `null`/non-string optional fields as empty strings instead of raising `AttributeError` or turning `null` into `"None"`.
- `upgrade check` rejects ZIP entries with Windows backslash traversal (`..\`), drive-relative paths (`C:...`), NUL bytes or Unix symlinks on every OS, not only POSIX `../` traversal.
- `upgrade check` deletes nothing when `<work-dir>/install` holds files that it did not put there: it exits 1 and says to move them or pass another `--work-dir`. It cleared that folder whatever it held, so `--work-dir .` in a folder with an `install` of your own deleted that and passed.
- `upgrade check` no longer passes on a release whose package is damaged or cannot be downloaded. It went on with the package's older name (`VRCT-VOX...`) after any failure, so a bad `ASTAROT...` package went unnoticed, or the reason named only the older one. It now uses that name only when the release has no package under the current one.
- `upgrade` names a value in the profile that it cannot use and exits 2 before it downloads, clears or runs anything, and `profiles check --for upgrade` checks a profile for it. With a `models_dir` outside the app's folder, `upgrade check` wrote its test model there and passed. With `registry_keys` written as one string or with `HKCU\` in front, it did not put back what the Windows installer had changed there. Other mistakes ended in an internal error such as `KeyError: 'process'`.
- Profile loading (`profiles.load`) treats names containing NUL bytes or rejected by the OS as invalid/overlong paths (`ENAMETOOLONG`, `EINVAL`) as `UnknownProfile` (exit 2) instead of failing with `ValueError` or `OSError` (exit 4), while preserving real I/O errors such as `PermissionError`.
- `upgrade check` on Windows bounds `taskkill /F /T` to 15 seconds when stopping a spawned process tree and falls back to killing the main process if `taskkill` times out or cannot run. It used to wait without a timeout.
- `upgrade check` on Windows keeps the registry snapshot of a check that was killed while an installer ran, and exits 1 until the new `upgrade restore --work-dir DIR` has put the registry back. It took a new snapshot of the changed registry over it, so the real app's install path was lost, and the app's own updater would have used the check's folder.
- `driver register --restart` and `driver run --restart` wait until the restarted SteamVR has loaded the driver, as `hmd on --with-driver` does, and exit 4 when it never answers. `driver register` used to exit 0, and `driver run` ran the command without the virtual controllers.
- `upgrade` refuses a `--from-version` that is not a version and a blank `--expect-version` (exit 2). `upgrade check --to PATH --expect-version "$UNSET"` passed without comparing the version. `--expect-version` now also takes the `v` of a release tag (`v0.7.1`), as `--from-version` does.
- `profiles check --for upgrade` and `upgrade` reject `models_dir` paths with backslash traversal (`..\`), Windows drive prefixes (`C:...`) or NUL bytes on every OS, so a profile checked on Linux cannot escape the install folder on Windows.
- A command whose output nobody takes any more, as with `sergulath logs | head`, ends with exit code 4 and one line on stderr that says so, also when the disk is full. It printed Python's own errors and exited with 120, which is not one of the exit codes. With `2>&1 | head`, a usage error or a missing SteamVR became 120 too. `suite run` still does its teardown first, and `settings set` and `settings restore` with `--restart` still start SteamVR, which they left stopped.
- Ctrl+C lets the command that `hmd run`, `driver run`, `frame worn run`, `audio check` or a suite step runs undo what it did, for up to 90 s. It was killed after a quarter of a second: with `frame worn run -- sergulath suite run`, the rest of the suite's teardown never ran. Another Ctrl+C ends the wait.
- With stderr closed (`2>&-`, or `pythonw` on Windows) a command keeps its exit code. Anything it had to say there ended it with exit 1, which means that something was not found. With stdout closed it says so in one line and exits 4, in place of an internal error.
- Messages written to stderr (`output.note`) escape only characters the stream's encoding cannot represent (`backslashreplace`), matching `output.emit`. Previously a non-ASCII profile name, path or error message crashed commands with `UnicodeEncodeError` on narrow stderr encodings such as `cp1252`.

## [0.2.0] - 2026-12-24

This release contains source only. It passed the ASTAROT 0.9.0 wrist checks (I1, 6/6) and the Steam Frame recordings (S1, three conditions of 930 s, unattended with the headset held awake by software). See the [Windows checks](docs/checks/astarot-090.md) for how each was measured.

### Added

- `suite plan` previews selected cases and phase operations offline (#51). `suite run --strict-cleanup` returns 4 if reset or teardown fails, even when a case fails too (#53).
- `profiles check` validates the parts of a profile needed by a command without starting SteamVR (#52).
- `watch --profile` samples an app's current overlays in profile order (#59). `watch summary` finds intervals of invalid headset poses in saved JSON Lines without connecting to SteamVR (#57).
- The ASTAROT virtual suite checks that controller input reaches apps and that a wrist press opens the VR panel and a second press closes it (E16, #55). `overlay press` can check the ray against button bounds and verify a visibility transition after release. Bundled `ASTAROT3` coordinates and bounds now target ASTAROT 0.9.0 (two-button launcher, [0.9.0 check record](docs/checks/astarot-090.md)).
- App profiles can declare how to isolate settings (#58). `app start --require-isolation` rejects missing support. The virtual suite also verifies fresh ASTAROT startup and core logs before switching headsets.
- Linux ARM64 driver builds use `bin/linuxarm64` and look for the matching `vrpathreg`. Linux can fall back to the system OpenVR library if the bundled library fails to load (#47, #49).
- `controller dashboard close --require-input` checks that the dashboard closes and apps regain input within three seconds (#66).
- `sleep status`, `sleep run` and `sleep wait` for timed SteamVR power trials, verified restoration and read-only HMD tracking observations (#54).
- `frame worn` keeps a Steam Frame that lies on a desk awake, as if someone wore it (`status`, `on`, `off` and `run -- CMD`). It changes one setting of the headset's own SteamVR over SSH (the standby timeout), saves the earlier value on the PC first and reads it back after restoring. See [the setup guide](docs/frame-setup.md#keeping-the-headset-awake-frame-worn) (#337).
- `driver worn on` tells SteamVR on this PC that someone wears the headset, through the virtual controller driver, so that it stays out of standby during a check nobody wears. `driver worn off` or quitting SteamVR ends it (#277).

### Changed

- `driver run`, `hmd on` and `hmd run` check for an existing registration of the staged driver before stopping SteamVR (#67). Cleanup removes only a registration the session confirmed it added.

- `profiles check --for overlay-press` checks button points, rectangles, the laser angle and holders offline. It also reports a rectangle whose name matches no button, which `overlay press` would ignore.

- `profiles check` now reports keys that are not part of the profile format as `unknown` and exits 1. Commands ignore such keys, so a misspelled optional key, such as `[overlay_pixels]`, went unnoticed. The JSON `summary` has a new `unknown` count. `installer_asset` in `[upgrade]` is now one of these keys. No command ever read it, so it is gone from the format and the bundled profile.

- `settings set` now exits 2 before stopping SteamVR or writing settings if a key is invalid or lacks `=`. Use `section.name=` to set an empty string.

- `hmd on` and `hmd run` now exit 2 before stopping SteamVR if the `--window` width or height is zero or negative. X and Y can still be negative.

- `app press` now exits 2 before opening the window if `--timeout` is negative or non-finite. Use `--timeout 0` to look for each control once.

- `overlay press --distance` now requires a finite, positive distance in metres. Invalid values exit 2 before connecting to SteamVR.

- `steamvr wait` now exits 2 for a negative or non-finite `--timeout`. A timeout of zero looks once, without waiting.

- `frame overlays` now exits 3 for headset OpenVR initialization errors and 4 for interface errors. Exit 1 still means no overlay was found. Custom suite steps that matched these errors with `unsupported_when` now fail by default. See [troubleshooting](docs/troubleshooting.md#frame-overlays-cannot-reach-the-headset).

- `lock diagnose` explains why a lease stays and names the folder and command that undo the held change. It also lists pending changes that are no longer in the lease, such as after a forced release, in the current folder and the folders the lease names, and tells whether each changed setting still has the value it was given and whether the play area is the one from before. A driver that an interrupted `driver run` or `hmd` command left registered is reported from any folder, and so is SteamVR if it is not running. If `hmd off` stopped halfway, with the settings back but not the virtual headset's play area, it says to run `hmd off` again. If a command stopped before it changed anything, it says so instead of asking where the snapshot went. It only reads, withholds the command while a recorded process may still run or when the undo could not read its snapshot, and exits 4 for a damaged lease.

- `suite run` now exits 2 before setup if `--record` receives an empty directory name.

- `suite list`, `plan` and `run` now exit 2 if the case file has an unknown key, and `list` and `run` name it. Previously only the keys of a step were checked: a misspelled `teardown` did not run, a misspelled `manual` started the case, and `[[cases]]` passed with no case. Put free text in a case's `note`.

- `suite run` now says what it found when no JSON line meets a step's `json` condition: the values that differ in the closest line, or that the output has no JSON line. Previously it repeated only the condition, so you had to open the `--record` log, or run the case again to get one, to see the value.

- `steamvr start` now exits 2 before launching SteamVR when `--timeout` is negative or non-finite. Zero remains valid.

- Dropping a pending non-sleep reservation with `lock release --force` now requires `--lease-id ID` from `lock status`. A running command with a verified identity cannot be released. Sleep reservations remain until recovery succeeds.

### Fixed

- SteamVR log timestamps with English month names parse independently of the PC locale, including fractional seconds on Linux (#49).
- Suite validation catches malformed case tables and command arguments before setup. Duplicate JSON fields and nonstandard numeric constants in step output can no longer satisfy assertions (#217, #218, #226).
- `watch summary` rejects duplicate fields and invalid device, overlay and Frame records before counting samples (#227–235).

- `overlay press` now normalizes OpenVR `ComputeOverlayIntersection` `vUVs` through `getOverlayTextureBounds` into overlay-local top-left `(u, v)` coordinates so `button_bounds` guards work on cropped shared-texture overlays.
- `overlay press --button ""` now lists the available buttons and exits 2 when the profile has no empty button name. Previously it reported a `TypeError` and exited 4.

- `controller pose` now exits 2 before connecting to SteamVR if any `--position` coordinate is non-finite.

- `controller pose --rotation` now turns the controller the way a quaternion says whatever its length. Previously one that was not of length 1 could give another orientation without a warning: `0.7 0.7 0 0` was 2 degrees off and `0.5 0.5 0 0` was 53. A rotation of all zeros exits 2, and so do non-finite values for `--rotation`, `--look-at`, `--distance` and `--below`, before connecting to SteamVR.

- `settings set` now exits 2 for `NaN`, `Infinity` and numbers too large to store, before it stops SteamVR. Previously it wrote them to `steamvr.vrsettings` and exited 0, and the whole file was no longer valid JSON. Put such a word in JSON quotes to set it as text.

- `overlay press` now exits 2 before connecting to SteamVR if the profile's holder, laser angle, point or rectangle for that press is invalid. Previously `--dry-run` accepted a bad holder and the press failed only after moving the hand, and a laser angle of `nan` was sent to the virtual controller.

- `view screenshot` now reports the files SteamVR wrote also when they replace those of an earlier shot with the same `--name`. Previously it said that no file was written and exited 1. It exits 1 and names the file if only one of the two was written, and no longer lists files that other tools put in the folder.

- `view save --headset --overlay` no longer calls a short caption blank and exits 1 when it covers few pixels, as in the 480 x 270 window `hmd on` opens by default. It looked at one pixel in 97 of the cut-out, which could all miss the text. It now looks at every pixel.

- On Linux, `view open` no longer restarts SteamVR when the VR View is open but minimized, and `view save` says that the window is minimized. Previously both took a minimized window for a closed one, and `view save` advised running `view open`. `view save --headset` did the same with the virtual headset's window and advised `hmd on`.

- `logs` now reads back to the start of the requested period, and `--minutes 0` reads each log in full. Previously it read only the last 8 MiB of each file and left out older lines without a warning.

- `app start` now recognizes an app started through an AppImage or a script (Linux). It looked only for a process with the file name of `--exe` or `SERGULATH_APP_EXE`, which the app inside does not have. `--verify-isolation` therefore exited 4 with an AppImage while the app ran, and without it the result depended on timing. An app that ends right away is now reported at once instead of after `--wait`.

- `app press`, and the other commands that press the app's buttons, now fail on Linux when a control is disabled, and say `disabled`. GTK 3 answers that the press was done although nothing happens, so `app press` exited 0. A web page's disabled control already failed, with `no usable pattern` as the reason.

- `app type` and `app press` now say on Linux why they cannot use a web page's control (`reason` in the step). WebKitGTK gives a page's text fields no way to set their text, and presses a `<summary>` only if it has a click handler of its own or `role=button`. The README said that both work.

- Commands now work in the folder of an unpacked Linux ASTAROT. Previously `astarot`, the default for `--profile`, meant the executable of that name there, and they failed because it is not TOML. A profile file named `astarot` is still read, and `./astarot` still means the file.

- `controller button` no longer reports a press as done when the virtual controller is not connected. No app got the press, and `--state down` stayed held until the controller was connected later. It now exits 4 and says how to connect; `--state up` still works without a controller. `controller pose` no longer takes a real controller's pose for the virtual one: when a real controller has that hand, it exits 1.

- `tts serve --wav ""` now exits 2 before starting the server. Omit `--wav` to serve a tone.

- `soak` now watches the app for at least `--duration`, rounded up to a whole number of intervals. Previously it dropped the part left over: `--duration 110 --interval 60` ended after 60 s, and a crash or a leak after that passed.

- `soak` no longer passes the memory check without comparing anything. When only one sample was left after `--warmup`, as with `--duration 120` and the defaults, any leak passed. Now all samples are judged then, and the summary says how many were used.

- `soak --overlay` no longer fails an overlay whose alpha is exactly `--min-alpha`. SteamVR keeps alpha as a 32-bit float, so 0.9 came back as 0.89999998 and failed `--min-alpha 0.9` in every sample. An overlay below `--min-alpha` was also shown as `ok` in each sample's line. The line and the summary now say whether an overlay was not found, hidden or below `--min-alpha`, and JSON samples have a new `problem` field per overlay.

- `steamvr wait` now also waits while SteamVR is starting. Previously it exited 4 at once if SteamVR's processes ran but did not take connections yet, with only the name of an OpenVR error. On a timeout it says what was missing (`reason` in JSON). Other commands that connect too early still exit 4, and now say that SteamVR may still be starting.

- `steamvr wait` and `sleep wait` now look once more at the end of `--timeout`. They missed a headset that became ready after their last look, up to 2 s before the end with `steamvr wait` and 1 s with `sleep wait`. `steamvr wait --timeout 0` never looked at all and always exited 1, and `steamvr wait` could run up to 2 s longer than `--timeout`.

- `chaperone apply` now reserves SteamVR before it saves its snapshot, like the other commands that change it. If it was interrupted in between, it left a snapshot that no lease named. The next `chaperone apply` was refused until a `chaperone restore`, although nothing had changed.

- `chaperone restore` no longer brings back the virtual headset's play area if `hmd off` ran first. That area stayed in SteamVR's file for good, because the next `hmd on` took it for the user's own. It is now left out, and the output says so (`left_out` in JSON). A play area left by an earlier version is not removed.

- `frame overlays` now exits 4 when it did not get everything from the headset. If the probe there stops early, such as on a dropped connection, the overlays it did not read are listed (`unread` in JSON). If an image cannot be copied back, the record says why (`copy_error`). `--save` exits 1 when there was no image to save. Previously all of these exited 0. `watch --frame` no longer says that no system screen is shown when it could not read them.

- `frame overlays --save` now says when its temporary images could not be removed from the headset, and names their folder there. Previously they stayed without a word. If the removal or the copy of one image gets no answer for 90 seconds, the command still reports what it read and copied. Previously it ended without printing any of it.

- `caption check` now says in its text output that the overlay was not found or why its pixels could not be read, and that the image saved with `--view` is blank. Previously only the JSON output did, and the text looked like that of a hidden or empty caption.

- `overlay --save` now exits 1 when it saved no image at all, and 4 when a PNG could not be written. `caption check --save` also exits 4 then. Previously both exited 0, and a PNG from an earlier run could be taken for the new one. If at least one image was saved, overlays without readable pixels still only show their error.

- `caption check --view` now exits 4 when it did not save the VR View, and says why: the window is closed or minimized, or the image could not be read or written. Previously it exited 0 if the window was closed or minimized and the caption was shown, and an image from an earlier run could be taken for the new one. The result for the caption is now printed in every case.

- `audio check ... -- COMMAND` now counts `--seconds` from the end of COMMAND, and its `seconds` output is how long it listened in all. Previously they counted from the start, so when COMMAND took most of the time, or more than all of it, a sound that followed it went unheard and `--expect silence` passed.

- `audio check` now exits 2 before listening if `--threshold` is below -120 or is 0 or more. No sound exceeds 0 dBFS, so `--threshold 50` (a forgotten minus sign) with `--expect silence` passed whatever was playing. Below -120, silence counted as sound.

- `audio check` on Linux now exits 4 if the recording stopped before `--seconds` were heard, such as when the device was removed or the sound server restarted, and says how much was heard. Previously the missing time counted as silence, so `--expect silence` passed.

- `upgrade check` now refuses a `--to` package inside `<work-dir>/install`, as it did for `--from`, and a package folder that holds `<work-dir>`. Previously it deleted the first with the previous install and, with `--allow-same-version`, passed after comparing the old version with itself. It copied the second into itself until Python gave up.

- `upgrade check` no longer passes without reading the updated version. It took the expected version (from `--expect-version` or the update channel) for the one it could not read, and reported it as `to_version`. It now fails and leaves `to_version` empty. For a local package without version information, use `--allow-same-version` without `--expect-version`.

- `audio check ... -- COMMAND` now exits 4 and says why when COMMAND fails. Previously the failure was dropped, so `--expect silence` passed although nothing had been sent to the app.

- When another folder holds SteamVR, the refusal now names the command that undoes each change it holds, newest first, including `settings restore --snapshot FILE` for `settings set`. Previously it always listed `hmd off`, `view close` and `chaperone restore`, none of which undoes `settings set`.

- A command that changed SteamVR and then failed or was interrupted now says that its change is not undone, and names the command that undoes it or points to `lock diagnose`. This covers `hmd on`, `view open` and `settings set --restart`. Previously they printed only the error.

- A lease file that exists but cannot be read now stops `lock status`, `sleep status` and every command that needs the lease, with exit 4 and what to do next. Previously it counted as free, so another folder could overwrite it and lose the record of whose change was pending. `lock release --force` no longer deletes such a file. See [troubleshooting](docs/troubleshooting.md#another-command-refuses-to-run-the-pc-lock-exit-4).

- `watch` now records a round in which SteamVR lists no headset and no controller, with its number and time: a `no_devices` row in JSON, a row with only `time` and `sample` in CSV, and a line that starts with the time in text. Previously the JSON and CSV had no row for it, so `watch summary` reported `missing=0` when the devices were gone at the end of a recording, and counted repeated Frame probe failures as one.

- `audio check` now exits 2 before looking up the device if `--save` has an empty path. Omit `--save` to check audio without writing a WAV file.

- `overlay press` now exits 2 before connecting to SteamVR if `--hold` or `--hover` is invalid. Both durations must be finite. Use a positive hold time and a hover time of zero or more.
- `overlay press --at U V` now exits 2 before connecting to SteamVR if either coordinate falls outside 0 to 1 inclusive or is not finite.

- `controller pose --show` now exits 2 if you supply `--look-at` or `--rotation`. Use `--position` to set the orientation yourself.
- `controller pose --show ""` now exits 2 before connecting to SteamVR and asks for a non-empty overlay key.

- `settings restore`, `view close` and `hmd off` now check the snapshot before they stop SteamVR, and name the file if it is not a settings snapshot. Previously `settings restore --restart --snapshot FILE` with another file, such as a play area snapshot, stopped SteamVR, failed with `KeyError` and left it stopped.

- `settings set`, `settings restore`, `view open`, `view close` and `hmd off` now read SteamVR's settings before they stop SteamVR, and name the file if it is damaged. Previously they stopped SteamVR, failed and left it stopped.

- `hmd on`, `hmd run` and `hmd off` now read SteamVR's play areas, and `hmd off` and `chaperone restore` their snapshots, before they stop SteamVR. They exit 4 and name a damaged file. Previously they stopped SteamVR first, and `hmd on`, `hmd off` and sometimes `chaperone restore` left it stopped. `chaperone restore` also finishes when the play area file was already damaged before the change; it used to stay pending.

- `app press --prefix` now exits 2 before opening the window if any name is empty. An empty prefix could match the first control.

- `app stop`, `app press`, `app type`, `app home`, `soak` and `caption sample` now exit 2 and name the field when the profile lacks something they read, before they end, start or press anything. Previously `legacy_process = "old.exe"`, written as text instead of a list, made `app stop` force-quit programs named after its single letters, and a missing button label failed only after starting the app.

- Every command that takes `--profile` now names a profile file with a typo, says where the typo is and exits 2, as `watch` and `profiles check` did. So does a file that is not UTF-8 and a name that matches no profile. Previously the other commands exited 4 with only `TOMLDecodeError` and the position, and `app start` exited 2 without saying which profile or why.

- `watch summary --input ""` now exits 2 and asks for a non-empty path. Previously it tried to open the current directory and exited 4.

- `controller button --state click` now exits 2 when `--hold` is negative or not finite, and sends nothing to the driver. Before, it pressed and released the button, then exited 4.

- `audio check --device ""` now exits 2 before looking up devices. Previously the empty name matched every device, so the command could listen to one you did not name.

- `audio check --allow-input` no longer records the first microphone listed when `--device` fits several. Which one was read, and so the result, depended on their order. It now exits 2 and lists them, as it already did for playback devices. On Linux the list has each device's own name, which tells apart two devices of the same description.

- On Windows, `app start --settings-dir` now exits 2 before launching the app if the name contains only spaces. Windows resolved that name to the current folder, so `--fresh` could overwrite its `config.json`. Use `.` to choose the current folder.

## [0.1.0] - 2026-12-01

First tagged release: the tools as they stand at the end of stage 2, plus the public-readiness pass that followed the 2026-12-01 audit. Install from the release's source archive or a clone (see the README's "Use" section). The virtual controller driver is built from source (`sergulath driver build`); no prebuilt driver binary is attached to this release, and there is no PyPI package yet.

### Added

- Read-only core commands: `watch`, `overlay` (with `--placement` and pixel saving), `profiles`, `logs`, `steamvr status`, `settings`, `view save` / `screenshot`, `caption sample` / `caption check`, and `frame overlays` for a standalone headset's own system overlays over SSH.
- SteamVR control through Steam: `steamvr start` / `wait` / `stop`, `view open` / `close`, and `chaperone show` / `apply` / `restore`, each with a snapshot and a restore.
- A virtual controller driver (Rust, Windows DLL and Linux shared library) with `driver`, `controller`, `overlay press`, and a virtual headset (`hmd`) for checks nobody wears.
- Stand-in servers and audio checks: `asr serve`, `tts serve`, `audio devices` / `check`.
- An end-to-end suite runner (`suite list` / `run`), a long-running `soak` check, an ASTAROT-only `upgrade` check, `app` control, and a per-PC `lock` for commands that change SteamVR.
- Linux support for the command line (AT-SPI for app buttons, Xlib window capture, PipeWire/PulseAudio for audio), measured on CachyOS on 2026-11-29; running against a live SteamVR on Linux is not yet measured.

### Added in the public-readiness pass (2026-12-01)

- App profiles can be loaded from a TOML file (`--profile path/to/app.toml`), not only from the bundled set; the profile schema is documented in `docs/profiles.md`, with a starter template (`examples/myapp-profile.toml`) and a generic example (`examples/list_overlays.py`).
- Documentation for first-time users: the clone-and-install steps in the README, the `frame` SSH setup (`docs/frame-setup.md`), a troubleshooting guide (`docs/troubleshooting.md`), the full `SERGULATH_*` environment variable list, and a note in the README, the help text and the check docs that `upgrade` is ASTAROT-only for now.
- `CHANGELOG.md`, `CONTRIBUTING.md` and GitHub issue templates.

### Removed

- The cargo build output under `driver/target/` (255 files, about 13.6 MB) is no longer tracked in git.
