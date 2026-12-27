# The ASTAROT end-to-end suite (26 cases)

> **About this document:** an ASTAROT check recipe. The suite file, the case list and the expected results are ASTAROT's; the `suite` command itself is generic and runs any case file. For your own app, start from the starter profile and the starter suite ([docs/profiles.md](../profiles.md#write-a-suite-for-your-app)).

`suites/astarot-e2e.toml` holds the 24 cases of the list made on 2026-11-23 (E01..E24), plus E25
(30-minute soak) and E26 (0.6.0 to beta / local package upgrade), and `sergulath suite run` runs
them in order and sums them up.

```sh
sergulath suite list --cases suites/astarot-e2e.toml                   # what runs, what cannot, why
sergulath suite run  --cases suites/astarot-e2e.toml --record records/suite/run
sergulath suite run  --cases suites/astarot-e2e.toml --slow            # also E18, E21 and E25 (about 60 min)
sergulath suite run  --cases suites/astarot-e2e.toml --only E16        # one case (its phase's setup runs too)
```

Run it from the repository's root (the case file's paths are relative to it).

## Preview a run offline

`suite list` shows case attributes. `suite plan` reads the case file and available overlay press profiles. It shows what
`suite run` would do if setup succeeds and the run finishes without interruption.
Repeat `--only` to select several IDs in file order. Only planned cases switch phases.
Both refuse the file (exit 2) when a `sergulath` command to be run has an action or option that
it does not have, or presses an overlay button that its profile does not have.
For a direct press, both coordinates after `--at` must be in [0, 1] and the overlay key must
not be blank. The suite checks these even if setup will create the profile. If the profile
already exists, it also checks the laser angle and the holder for that overlay.

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E25 --format json
sergulath suite plan --cases suites/astarot-e2e.toml --only E25 --slow
sergulath suite run  --cases suites/astarot-e2e.toml --only E25 --slow
```

The first plan skips E25 and says on stderr that no case will run. A matching run would leave out
suite setup and teardown too, so ASTAROT stays as it is, and would exit 1, because it tests
nothing. Adding `--slow` includes the `soak` phase. Only the last command actually starts the
30-minute test.

With no filters, 20 of 26 cases are planned, three are skipped as slow, one is manual and
two are unsupported. E26 is planned because its availability is decided at run time.
JSON Lines identify each row by `source`. The `setup` and `teardown` rows show suite or phase
scope and operation names without argument values. Each `case` has an ID, phase, state and
reason. A separate `reset` row describes recovery after a case fails. The final `summary`
counts selected, planned, skipped, manual and unsupported cases. A plan exits 0 on success
(including zero planned), 2 for bad input or unknown IDs and 4 for internal failures.
Only `run` accepts `--record` and `--strict-cleanup`.

With `--record DIR`, the runner saves the exit code, stdout and stderr of each command in
`DIR/<n>-<command>.log`, including nonzero exits. The log of a command that times out says
`timed out` and holds what it printed until then, on Linux also while it undid what it did. On
Windows that is not known while a program that the command started keeps the output open, and
the log says so. A command that cannot start creates no log.
Use a fresh directory for each run, including when repeating the example above. Numbering
restarts at 001. The runner overwrites matching filenames and leaves other old logs in place.

## What it needs

- SteamVR with the headset connected. A Steam Frame lying on a desk is fine: the cases that need
  a worn headset or a hand run on the virtual headset (`hmd`) with the virtual controllers.
- The installed ASTAROT 0.7.0-beta.3 or later. The settings open in a window of their own from
  beta.3 (ASTAROT #1236), and E11, E14 and E15 close it with its "設定を閉じる" button; on an
  earlier version, whose settings page has "戻る" instead, those three fail at their last press.
  `caption sample` and `app home` work on both.
- The virtual controller driver built once (`sergulath driver build`).
- E20 and E23: SSH to the Frame (`sergulath frame`); they only read.

## What it changes, and puts back

- The installed ASTAROT is stopped for the run. The cases run their own ASTAROT
  (`app start --settings-dir records/suite/app --fresh`), so pressing its settings never touches
  the user's (ground rule 4). The installed app is started again at the end.
- E01 stops SteamVR and starts it again through Steam.
- The `virtual` phase (E08, E09, E12, E14, E16) switches SteamVR to the virtual headset with
  the virtual controllers (`hmd on --with-driver`: a settings snapshot) and back (`hmd off`). Its
  window is 1920 x 1080, at the top left of the desktop, while the phase runs.
- The `vrview` phase (E22) opens the VR View (`view open`: a settings snapshot and a SteamVR
  restart) and closes it (`view close`).
- The `soak` phase (E25) starts the caption sample before the 30-minute soak and stops it on exit.
- The `upgrade` phase (E26) stops the suite's ASTAROT while E26 runs an isolated copy in
  `records/suite/E26` (never touching the user's installed ASTAROT or settings; HKCU installer
  registry keys are snapshotted and restored around installer runs), then starts the suite's app
  again. See [soak-and-upgrade.md](soak-and-upgrade.md).

Teardowns run also after a failure or an interruption. If a run dies before them anyway:
`sergulath hmd off`, `sergulath view close`, `sergulath app stop`, `sergulath app start`.

E09 alone on the virtual headset, 2026-11-23: passed; the caption cut out of the headset's image
read "サンプルテキスト ...", and the cleanup left the Frame as the headset, the driver
unregistered, no snapshot pending and the installed app running.

E22 alone, 2026-11-23 (same PC, Frame on the desk): passed; the VR View was closed again,
`showMirrorView` back to false, no snapshot pending, and the installed app running.

## The case file

The format is described at the top of `sergulath/core/suite.py`. In short: each case has steps
(`run` = a command; `exit` = the exit codes that pass, default 0; `json` = values some JSON line of
the output must have, with `{gt = 0}`, `{lt = 0.3}`, `{present = true}` for comparisons; `wait` =
seconds before the step), or `unsupported` / `manual` with the reason it is not run. `phase` puts a
case inside a phase's setup and teardown; `slow = true` runs it only with `--slow`. `note` holds free
text. Any other key is an error (exit 2) before anything runs.

When no line meets `json`, the case's reason gives the values that differ in the closest line. Put
the keys that say which record is meant, such as `source` or `key`, first: they decide which line is
the closest.

Statuses: pass, fail, error (a setup failed), unsupported, manual, skipped (slow).

## Run exit codes and cleanup

```sh
sergulath suite run --cases suites/astarot-e2e.toml --strict-cleanup
```

Bad input such as an unknown case ID exits 2 before the run starts. For a completed run,
the first matching rule wins:

1. With `--strict-cleanup`, any failed reset, phase teardown or suite teardown gives **4**,
   even if every case passed or a case failed.
2. Any case marked `fail` or `error` gives **1**. So does a run without a case to run, where each
   selected one is slow without `--slow`, manual or marked `unsupported` in the case file.
3. Otherwise the run exits **0**.

Without the flag, cleanup failures are still reported and do not affect the exit code.
A child command's exit code (including 3) stays in the case step's `exit_code` and is checked
against the step's allowed codes. Each reset or teardown list stops at its first
failed command. The runner does not retry it.

In either mode, the JSON summary's `cleanup_errors` array is empty on successful cleanup.
Each failure has a `problem` and a `kind` of `reset` (with `case_id`), `phase_teardown`
(with `phase`) or `suite_teardown`. The summary's `problem` includes setup and cleanup
failures in execution order.

## Cases that do not run as the list wrote them

| Case | Status | Why |
|---|---|---|
| E12 (launcher alpha when worn) | runs on the virtual headset | the list marks it as needing a person; the virtual headset looks at the virtual wrist instead |
| E16 (the panel opens) | runs on the virtual headset | the list says opening it needs a person; the virtual controllers press the launcher now |
| E08 (multi-line caption on the hand) | runs on the virtual headset | a Frame's controllers sleep on a desk, and the hand-held overlay then has no hand to follow |
| E17 (popup) | unsupported | the list says a notification shows ASTAROT4 and it goes away with time; in 0.6 ASTAROT4 is the VR UI's popup window (language, inputs and outputs, VR settings), opened from the launcher, with no time-out. The launcher of 0.9.0 has only the log and recall buttons, so the language button that the case pressed is gone (see [astarot-090.md](astarot-090.md)) |
| E18 (20-minute watch) | slow; standby throughout | unattended, the headset is not worn at the start, so the record cannot show the change from active |
| E19 (tracking back after lifting) | manual | someone has to lift the headset; the virtual headset never loses tracking |
| E22 (VR View captions, blank when lost) | runs the blank half | `view open` opens the VR View (phase `vrview`, closed again by `view close`) and the Frame on the desk gives a blank view, exit 1. The suite leaves captions in the VR View to a worn headset: under the virtual headset the VR View stayed black on SteamVR 2.19.4, and on 2.19.6 (2026-12-01) it showed the scene and SteamVR's dashboard, but captions in it are not checked there (see [view-and-chaperone.md](view-and-chaperone.md)) |
| E24 (0.5.x keys) | unsupported | needs a 0.5.x install (optional in the list) |
| E09 (pixels read) | runs on the virtual headset, from its image | develop builds hand the caption overlays to SteamVR as GPU textures, whose pixels another process cannot read (`OverlayError_InvalidTexture`). The case cuts the caption out of the virtual headset's image (`view save --headset --overlay ASTAROT0`), which works for every build; `overlay --save` stays as a record where it works. See [headset-view.md](headset-view.md) |
| E25 (30-minute soak) | slow (`--slow`) | runs `sergulath soak` for 30 min with the caption sample active; checks PID liveness, post-warmup process-tree private memory bounds, and `ASTAROT0` visibility/alpha (without reading pixels, so standby and GPU-texture builds work). See [soak-and-upgrade.md](soak-and-upgrade.md) |
| E26 (0.6.0 -> beta upgrade) | beta channel, or local fallback; `unsupported` while unpublished | updates an isolated 0.6.0 sandbox in `records/suite/E26` via `beta/latest.json`, or `SERGULATH_UPGRADE_TO` (local ZIP, folder or `setup.exe`) while no beta > 0.6.0 is published; reports `unsupported` otherwise. See [soak-and-upgrade.md](soak-and-upgrade.md) |

## The settings window, 2026-11-27

ASTAROT 0.7.0-beta.3 opens its settings in a window of their own, "ASTAROTの設定". The suite run
on it before SERGULATH followed: 13 passed, 8 failed (E05, E06, E07, E09, E11, E13, E14, E15).
`app press` and `caption sample` looked for "字幕とVR" and "実験的機能" in the main window only,
and E13 failed because E11 had not turned the VR UI on.

`app press`, `app type`, `app home` and `caption sample` now look in the main window first and
then in the windows of the profile's `[app.other_windows]`; each step's JSON says which window
it used (`"window": "main"` or `"settings"`). `caption sample stop` and `app home` close the
settings window with "設定を閉じる". After that, on this Windows PC (SteamVR 2.19.5, a Steam Frame
on the desk, ASTAROT 0.7.0-beta.3 installed): the eight cases passed, and the run without `--slow`
gave 21 passed, 0 failed, 0 errors, 1 unsupported, 1 manual, 3 skipped (of 26). The cleanup left
the installed app running, the driver unregistered and the lock free.

## First run, 2026-11-23

This Windows PC, SteamVR 2.19.4, a Steam Frame on the desk in standby, ASTAROT 0.6.0-beta.2
installed: 19 passed, 0 failed, 0 errors, 2 unsupported, 1 manual, 2 skipped (of 24), in 6 minutes.
The cleanup left the installed app running with its own settings, the Frame as the headset, no
settings snapshot pending and the driver unregistered.

The long cases, run after it (`--only E18 --only E21 --slow`):

- E18 passed. The headset stayed in standby throughout, as expected unattended.
- **E21 failed.** After 7 minutes idle the one-line caption was shown (visible, alpha 1.0) but SteamVR answered `OverlayError_InvalidTexture` when its pixels were read, so `caption check` could not see it drawn. The same build read fine before and read fine again right after SteamVR restarted, and under the virtual headset. It fails once the real headset has gone to standby (activity `standby`, after `power.turnOffScreensTimeout`): SteamVR does not hand out an overlay's pixels then. Whether the caption is still drawn when the headset wakes is not something this case can see; it needs the headset worn after a standby, or the headset image route (stage 4 of the gap plan).
