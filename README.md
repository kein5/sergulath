<p align="center">
  <img src="docs/images/sergulath.svg" width="112" alt="">
</p>

<h1 align="center">SERGULATH</h1>

<p align="center"><strong>Capture SteamVR overlays and test them from the command line with a real or virtual headset.</strong></p>

<p align="center">
  <a href="https://github.com/kein5/sergulath/actions/workflows/tests.yml?query=branch%3Adevelop"><img src="docs/images/ci.svg" alt="CI · Tests on develop"></a>
  <a href="LICENSE"><img src="docs/images/license.svg" alt="License · MIT"></a>
  <a href="https://github.com/kein5/sergulath/releases/tag/v0.1.0"><img src="docs/images/release.svg" alt="Release · v0.1.0"></a>
  <a href="#linux"><img src="docs/images/platform.svg" alt="CLI · Windows and Linux"></a>
</p>

<div align="center">

[Features](#features) · [Quick start](#quick-start) · [Commands](#commands) · [Documentation](#documentation) · [日本語](docs/README.ja.md)

</div>

![The virtual headset's window, both eyes: ASTAROT's one-line caption (in front of the head) and multi-line caption (on the virtual left hand), with nobody wearing a headset](docs/images/captures/headset-view-virtual-hmd-astarot-captions.png)

*Both eyes of the virtual headset, captured with `sergulath view save --headset`. ASTAROT places a single line in front of the head and multiple lines on the left controller. Nobody wore a headset. Windows 11 · SteamVR 2.19.6 · 2026-12-01.*

## Features

- **Inspect an overlay.** Check visibility, opacity and placement, then save its pixels or crop it from the headset view.
- **Repeat a gesture.** Position two virtual controllers and press a wrist launcher with SteamVR’s virtual headset.
- **Trace a session.** Record tracking and overlay changes as JSON Lines, then find gaps in tracking offline.
- **Run end-to-end checks.** Feed scripted captions and tones to an app with stand-in speech servers, without downloading models.

Development is at **stage 2**. The [command list](#commands) marks prototypes. The first physical headset tested was Steam Frame. See [Linux](#linux) for the limits of live SteamVR testing.

## Measured highlights

| Result | What was measured | Record |
|---|---|---|
| **12/12** | Each press of ASTAROT’s log button toggled the panel across two virtual-headset runs. | [Launcher · Nov 23](docs/reference-comparison.md#sergulath-の現状-2) |
| **480×42 px** | The one-line caption was fully visible in the left eye at a window size of 1920 × 1080. | [Headset view · Nov 23](docs/checks/headset-view.md#measured-2026-11-23-this-windows-pc-steamvr-2194-astarot-060-beta2-with-its-own-settings) |
| **21 passed** | Of 26 ASTAROT cases without `--slow`, 1 was unsupported, 1 manual and 3 skipped. No failures or errors. | [E2E · Nov 27](docs/checks/e2e-suite.md#the-settings-window-2026-11-27) |

These are individual Windows runs from 2026. The caption measurement comes from an earlier run than the image above.

## Quick start

Use Python 3.11 or later on Windows or Linux. You can list profiles and preview cases without SteamVR. For live checks, see [Requirements](#requirements) and [Ground rules](#ground-rules).

The first release, [v0.1.0](https://github.com/kein5/sergulath/releases/tag/v0.1.0) (2026-12-01), is source-only: install from its source archive, or from a clone of this repository, which follows `develop` (`git checkout v0.1.0` for the release). The virtual controller driver is built from source (`sergulath driver build`), and there is no PyPI package yet.

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .
```

For Windows audio capture, use `pip install ".[audio]"` instead (PyAudioWPatch). Linux audio uses [system tools](#linux).

```sh
sergulath profiles
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
```

Look for `planned     virtual    E16`. The plan lists setup and cleanup steps without running them. These examples follow `develop`.

### Record a session

Check SteamVR’s status first. Start SteamVR through Steam before sampling devices. For `--frame`, complete the [SSH setup](docs/frame-setup.md) first.

```sh
sergulath steamvr status                   # SteamVR running? status window? version, headset and controllers

# Headset and controllers once a minute for 20 minutes (21 samples): connection, pose, tracking result, headset activity
sergulath watch --csv records/watch.csv

# The same, plus whether a Steam Frame is showing its own screens (over SSH; e.g. the outside-the-play-space camera view)
sergulath watch --frame

# Save one session, then summarize it offline. Omit --frame for a PC-only recording.
sergulath watch --frame --format json > watch.jsonl
sergulath watch summary --input watch.jsonl

# An app's overlays: found, shown, alpha, width; --save also writes their pixels as PNG
sergulath overlay --profile astarot --save records/overlays
# --placement: what each overlay follows (headset, which hand, the room) and where that puts it
sergulath overlay --placement
# A wrist launcher over time: does it attach to the hand and fade in while the headset is worn?
sergulath watch --count 120 --interval 1 --overlay ASTAROT3

# Composing: is the multi-line caption overlay shown right now?
sergulath overlay --format json | jq -e 'select(.key == "ASTAROT1") | .visible'
```

![ASTAROT's multi-line caption overlay as raw pixels](docs/images/captures/overlay-save-astarot1-multiline-caption.png)

*One overlay's own pixels, saved with `sergulath overlay --save` (ASTAROT1, the multi-line caption).*

### Interpret a watch summary

Listing overlays with `overlay` is read-only. `overlay press` can send controller input. `watch`, `profiles` and `caption check` only read; `caption sample` presses the app's own sample button. Live `watch` and `overlay` connect to a running SteamVR as background OpenVR clients. `watch summary` reads only the saved JSON Lines file. It accepts UTF-8 and BOM-marked UTF-16, including redirected output from Windows PowerShell 5.1. CSV lacks the extra Frame and overlay rows.

The summary lists consecutive HMD `pose_valid=false` samples with inclusive sample numbers and times. A missing HMD breaks a run. Missing samples count from 0 through the last number seen in any source. A completely absent tail cannot be inferred. When no devices are present, live `watch` labels auxiliary rows with sample 0 and an empty time, so repeated such rounds share one number. Standby and Frame probe failures (SSH, initialization or interface errors) count independently, once per sample number. A missing individual overlay does not count as a probe failure. Coincidence does not establish cause.

With `--format json`, each `invalid_pose` row gives one run, followed by a single `summary` row. Exit codes are 0 for success, 1 for no HMD samples, 2 for malformed input (including a truncated JSON line) and 4 for a file error.

Records can show a room, a desktop or file names; `records/` is ignored by git.

### Checking a caption without anyone at the PC

The app must run and SteamVR must run. Nothing needs to be opened by hand, even when the app sits in the tray: then `caption sample start` brings the main window up by starting the executable in `SERGULATH_APP_EXE` (the app under check, installed or not). Without that variable it starts nothing and exits 2, because the profile's install path may be another build than the one running.

```sh
sergulath caption sample start              # bring up the main window, open the captions page, start the app's sample
sergulath caption check --view records/caption.png   # exit 0 when the one-line caption overlay is shown and drawn
sergulath caption sample start --line multi # the same for the multi-line caption (it hangs on the left hand)
sergulath caption check --line multi
sergulath caption sample stop               # stop the sample and close the settings window
```

How it works: a second start of the app's executable hands over to the running app, which shows its main window (the app stays single). The buttons are then pressed through Windows UI Automation (on Linux, AT-SPI) by their accessible names, which the profile lists per UI language (`[ui.ja]` for ASTAROT). Each name is looked for in the main window first, then in the app's other windows (`[app.other_windows]`): from ASTAROT 0.7.0-beta.3 the settings open in a window of their own, "ASTAROTの設定", which `caption sample stop` and `app home` close with its "設定を閉じる" button. The sample is the app's own: it sends a caption once a second while the settings page stays open, and changes no setting. `caption check` reads the caption overlay: shown, not transparent (a caption fades out a few seconds after the last line) and drawn. The VR View shows the caption only while the headset tracks; a Steam Frame left on a desk loses tracking and the view turns one flat colour, which `--view` records as blank. To see a caption with nobody wearing a headset, cut it out of the virtual headset's image (see [Checks nobody wears](#checks-nobody-wears)).

## The command line comes first

SERGULATH is a command-line tool. Every capability is a subcommand of `sergulath`, usable by hand and from scripts, CI or other agents, and commands combine through pipes and files. The Python package underneath (`sergulath.core`) prints nothing and serves the commands; it is not a separate interface.

Every command keeps these conventions:

- Data goes to stdout, messages go to stderr.
- `--format text` (the default) is for people; `--format json` prints JSON Lines, one object per record, for `jq` and other commands.
- No command prompts or waits for input.
- Exit codes are `0` for success, `1` for an unmet check or unavailable feature, `2` for usage errors, `3` when SteamVR is unavailable and `4` for failure. `driver run` and `hmd run` pass through the child command’s exit code.
  - `frame overlays` returns `1` if none of the requested overlays were found, `3` if OpenVR initialization failed on the headset (`init_error`) and `4` if the overlay interface could not be obtained (`interface_error`).
  - For `suite run`, a failed or errored case gives `1`. With `--strict-cleanup`, a failed reset or teardown gives `4` even if a case also failed. Without the flag, cleanup problems are reported but do not change the exit code.
- Read-only commands never start SteamVR. Operations that can start it through Steam include `steamvr start`, `--restart`, `hmd on/off/run`, `view open/close`, `chaperone restore` and suite steps that call them.
- Use `--csv` or `--save` to choose where to save results. `settings set`, `hmd on` and `view open` automatically save snapshots under `records/settings/` before applying new settings. `settings restore` marks the snapshot as restored without taking a new one.

When a run gets stuck, see [docs/troubleshooting.md](docs/troubleshooting.md).

### Environment variables

A few settings can be given as environment variables instead of (or as a fallback for) options:

| Variable | What it does |
|---|---|
| `SERGULATH_APP_EXE` | The app's executable, instead of the profile's `exe` (an AppImage or an unpacked build, for example). `--exe` wins over it. `caption sample start` starts only this one (never the profile's) when it has to bring a hidden main window up. |
| `SERGULATH_ATSPI_PYTHON` | On Linux, the Python that has the AT-SPI bindings, used to press the app's buttons. |
| `SERGULATH_STATE_DIR` | The folder for the per-PC lock and its state (default: the local app-data folder). |
| `SERGULATH_OWNER` | The identity this working folder holds the PC lock under (default: the folder's path). |
| `SERGULATH_UPGRADE_FROM` / `SERGULATH_UPGRADE_TO` | Local package paths used by `sergulath upgrade check` when `--from` / `--to` are not given. |
| `SERGULATH_OPENVR_LIB` | On Linux, path of `libopenvr_api.so` for local OpenVR fallback loading (and for the `frame` probe when set in the headset's own environment; default `/opt/steamvr/bin/linuxarm64/libopenvr_api.so`). |
| `SERGULATH_FRAME_OPENVR_LIB` | On the PC, explicit path of `libopenvr_api.so` on the headset, forwarded by `sergulath frame` over SSH as `SERGULATH_OPENVR_LIB` without affecting PC-local OpenVR loading. |

Three more names exist but are set by SERGULATH itself when it talks to its helpers, and are not for users to set: `SERGULATH_UIA` (the request handed to the button-pressing helper), and `SERGULATH_KEYS` / `SERGULATH_SAVE_DIR` (handed to the probe that runs on the headset over SSH).

## Pressing an overlay

The virtual controller driver (`driver/`, a SteamVR driver written in Rust: a DLL on Windows, a shared library on Linux) gives SteamVR a left and a right controller that SERGULATH moves and presses over UDP on 127.0.0.1. It adds a device when it receives a UDP `connect` command. Besides `controller connect`, `overlay press` (even with `--dry-run`) and `controller dashboard close` can send it.

```sh
sergulath driver build --toolchain 1.100.0-x86_64-pc-windows-gnu   # once; stages build/driver/sergulath
# (Linux: `sergulath driver build`, which stages bin/linux64/driver_sergulath.so on x86-64 or bin/linuxarm64/driver_sergulath.so on ARM64)
sergulath driver register --restart       # SteamVR loads drivers at start: quit it through its status window, start it through Steam
sergulath controller connect --hand left
sergulath controller pose --hand left --position -0.2 1.1 -0.4   # the launcher follows the left hand
sergulath overlay press --overlay ASTAROT3 --button log --dry-run # aim and report SteamVR's own hit test
sergulath overlay press --overlay ASTAROT3 --button log           # and click the trigger
sergulath driver unregister --restart     # back to an ordinary session
# or, registered only around one command, also when it fails:
sergulath driver run --restart -- sergulath overlay press --overlay ASTAROT3 --button log
```

Apps that read buttons with `GetControllerState` (ASTAROT does) get them through the driver's legacy binding: trigger (`k_EButton_SteamVR_Trigger`), grip and application menu. SteamVR keeps the system button for itself.

Measured on 2026-11-23 (Steam Frame on a desk, in standby; SteamVR 2.19.4): the driver loads beside the Frame's, both controllers get valid poses and the left/right roles, and ASTAROT's launcher follows the virtual left hand. But SteamVR's `ComputeOverlayIntersection` answered no hit for every overlay, even an opaque one SERGULATH made itself and an app run as an overlay app. ASTAROT's laser uses the same call, so with the headset in standby nothing can be pressed; the check needs the headset awake. The VR View goes black in the same state. Blocking standby from the driver (via `ShouldBlockStandbyMode`, controlled by the internal UDP command `standby block`, which has no public CLI equivalent) did not change it; the headset reported `idle` either way. ASTAROT received the virtual grip (its log: `overlay grab: hand 2 grip true hit none`) but its laser hit nothing. The headset's missing pose was the remaining difference.

With the virtual headset (`sergulath hmd`, 2026-11-23, same PC) the launcher is pressed with nobody at the headset:

```sh
sergulath hmd run --with-driver -- python examples/astarot_launcher_e2e.py 6
```

`hmd run` snapshots `steamvr.forcedDriver` and `driver_null.*`, registers the virtual controllers and restarts SteamVR through Steam; the null headset reports a fixed head pose at the standing origin. The script closes SteamVR's dashboard (SteamVR opens it when no game runs, and apps get no buttons while it is open), holds the left hand so the launcher faces the head, and presses the launcher's log button six times: 12 of 12 presses in two runs toggled the VR panel, and 10 of 10 more by hand. Afterwards `hmd run` restores the settings, removes the driver and restarts SteamVR, and the Steam Frame came back as the headset by itself. While the virtual headset is on, the Frame is not SteamVR's headset and shows nothing from the PC. A press holds the trigger 0.3 s: ASTAROT missed 0.15 s, and 0.6 s is its long press (the log button then recalls the log instead).

## Checks nobody wears

A Steam Frame on a desk loses tracking, sleeps, and takes its controllers with it. The virtual headset and controllers stand in for a person, and stand-in servers stand in for the models:

| What | How | Details |
|---|---|---|
| A headset with a fixed head pose | `sergulath hmd on --with-driver --window 0 0 1920 1080` (snapshot, restart through Steam), `hmd off` | [Pressing an overlay](#pressing-an-overlay) |
| What the headset shows | `sergulath view save --headset`: the virtual headset's window, both eyes, scene and overlays | [What the PC can see](#what-the-pc-can-see) |
| One overlay as the wearer sees it | `sergulath view save --headset --overlay ASTAROT0`: the overlay's box, found from its pose and a calibration probe. It reads overlays whose pixels SteamVR does not hand out (GPU textures, a headset in standby) | [docs/checks/headset-view.md](docs/checks/headset-view.md) |
| Captions with speaker names, without a model | `sergulath asr serve`: a stand-in speech.cpp server that sends scripted, speaker-labelled captions | [docs/checks/speaker-names.md](docs/checks/speaker-names.md) |
| Speech reaching the virtual microphone, without a model | `sergulath tts serve` answers with a tone; `sergulath audio check` listens to the virtual cable's loopback | [docs/checks/tts-virtual-mic.md](docs/checks/tts-virtual-mic.md) |
| The VR View and the play area | `sergulath view open` / `close`, `sergulath chaperone show` / `apply` / `restore` | [docs/checks/view-and-chaperone.md](docs/checks/view-and-chaperone.md) |
| An app's end-to-end cases in one run | `sergulath suite run --cases suites/astarot-e2e.toml` (ASTAROT's 26 cases; the app runs with its own settings folder) | [docs/checks/e2e-suite.md](docs/checks/e2e-suite.md) |

Preview E16 offline before running it. `plan` reads only the case file. The matching `run` stops and restarts ASTAROT and switches SteamVR to the virtual headset.

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run  --cases suites/astarot-e2e.toml --only E16
```

What still needs a person: a worn, tracking headset (captions in the VR View, the headset waking from standby), lifting the headset (tracking coming back), and anything the standalone headset draws itself.

## Temporary SteamVR power settings

These trials aim to delay SteamVR turning off the screens or keep the compositor drawing in standby. They can increase power use. They cannot reliably relight a sleeping Frame from the PC. They leave Frame and OS settings alone. A moving mirror, valid tracking and a lit headset are three separate observations.

Start with SteamVR running and the real headset selected. Finish other sessions and undo pending changes first. Measure a baseline, then try each option separately. Both options can also be used together.

```sh
sergulath sleep status --format json
sergulath sleep run --duration 900 --screen-timeout 1800 --restart --format json
sergulath sleep run --duration 900 --keep-rendering --restart --format json
sergulath sleep wait --timeout 30 --format json
```

- `status` reads the two file values and lists pending snapshots. An absent key (`{"__absent__": true}`) leaves the effective default unknown.
- `run` requires positive finite seconds and explicit permission to restart. It takes the SteamVR lease exclusively, refuses virtual HMD settings, stops SteamVR, snapshots only the selected keys and restarts through Steam. `--screen-timeout` sets `power.turnOffScreensTimeout` in seconds. `--keep-rendering` sets `power.pauseCompositorOnStandby=false`. The duration starts after restart and file readback. Allow extra time for both restarts. On completion or Ctrl+C it stops SteamVR, restores the same keys (removing originally absent ones), restarts and checks the file again. Exit 0 confirms the trial and restoration, with no claim about the display.
- `wait` observes without sending input. It exits 0 when the HMD is connected with a valid pose, `running_ok` tracking and `user_interaction` activity, or 1 on timeout. It can succeed on the first sample. Physical wake stays `unknown`. Usage errors exit 2, missing required SteamVR exits 3 and conflicts, interruptions or restoration failures exit 4.

After a forced stop or failed restoration, check `sergulath lock status`, `sergulath sleep status` and `sergulath settings pending` in the original folder. If `lock status` lists `unverified_pids`, the process identity could not be confirmed. The lease stays in place. Check the process and the original session before considering a forced release. If the process died during the first shutdown before saving a snapshot, the trial has changed no keys. If nothing is pending and SteamVR is stopped, use `sergulath steamvr start`.

Use the current CLI for all sessions. If a legacy lease marker error names an old `.guard` file, close all SERGULATH clients and confirm the file is abandoned before removing just that file. Retry with the current CLI. Any verified running command rejects `lock release --force`. Current commands hold an OS file lock for their lifetime so PID reuse alone cannot block recovery. For older leases without a command marker, this command can clear unverified PIDs after you confirm the original process is gone. It keeps the reservation for recovery and exits 4 if no PIDs remain to clear. Use the original owner (`SERGULATH_OWNER` if set) for the restore.

While a sleep snapshot is pending, the lease blocks other changes, including a second recovery from the same folder. Once the trial process has ended, use **the exact sleep snapshot path** printed on stderr with `sergulath settings restore --snapshot "FILE" --restart`. If startup takes longer than 90 seconds, append `--timeout 240` to that restore command to allow four minutes per attempt. Check status again. Keep the snapshot at its original path. Recovery checks the owner, snapshot path, SteamVR settings path and power keys. Early development snapshots lack owner metadata. If their reservation is gone, only use a trusted original in the original records/settings folder and specify its exact path with `--snapshot` and `--restart`. If SteamVR is already running immediately after the write, retry the same restore command. The snapshot stays pending until restart and readback succeed. Finish a virtual headset session with `hmd off` before testing. Never override virtual-headset protection for a trial.

Save JSON Lines for host, time with UTC offset, OS, SERGULATH and SteamVR versions (when available), target HMD, changes and restore result. Record the Frame and app versions separately. During the trial use `watch` and a recording of a changing display to compare device samples and the last visible update. Log hand identity, `hit_uv` and the independent app result if testing input. These commands perform no presses and cannot see inside the headset.

## Commands

Use `sergulath --help` to list commands and `sergulath overlay --help` for options. The stage column tracks the [development plan](#plan).

| Command | What it does | Stage |
|---|---|---|
| `sergulath watch` | Samples headset and controller connection, pose validity, tracking result and the headset's activity level at a fixed interval | 0, done |
| `sergulath watch summary` | Finds intervals of invalid headset poses in a saved JSON Lines session, offline | 0, done |
| `sergulath overlay` | Lists an app's overlays and saves their pixels (`IVROverlay::GetOverlayImageData`); `--placement` reads what each follows and where it sits; `watch --overlay` samples them over time | 0, done |
| `sergulath profiles` / `check` | Lists the bundled app profiles (per-app, per-version facts, starting with ASTAROT's) and checks a profile offline for a given command | 0, done |
| `sergulath logs` | Builds one timeline from `vrserver.txt`, `vrcompositor.txt` and the app's log (local time with its offset) | 0, done |
| `sergulath steamvr status` | Reports SteamVR: running or not, whether `vrmonitor` runs, its version, the headset's and controllers' state | 0, done |
| `sergulath steamvr start` / `wait` / `stop` | Starts SteamVR through Steam, waits for the headset (connected or tracking), quits SteamVR | 0, done |
| `sergulath sleep status` / `run` / `wait` | [Temporary SteamVR power settings](#temporary-steamvr-power-settings) and read-only tracking observation | prototype |
| `sergulath settings show` / `set` / `restore` / `pending` | SteamVR settings (`section.name=value`), changed only after a snapshot of the keys, restored key by key. A snapshot taken while a virtual headset was already on (its "before" holds `forcedDriver` `null`) is marked and not restored unless `--allow-virtual-before` | 0, done |
| `sergulath view save` / `screenshot` | Saves what the headset shows: the VR View window (scene and overlays), the virtual headset's window (`--headset`), or a SteamVR screenshot (scene only). `--headset --overlay KEY` cuts one overlay out of the virtual headset's image, for overlays whose pixels SteamVR does not hand out. See [What the PC can see](#what-the-pc-can-see) and [docs/checks/headset-view.md](docs/checks/headset-view.md) | 0, done |
| `sergulath caption sample start` / `stop`, `sergulath caption check` | Sends the app's sample caption from the session side, and checks that the caption overlay renders | 0, done |
| `sergulath frame overlays` | Reads a standalone headset's own system overlays over SSH (state, and images where readable). Setup: [docs/frame-setup.md](docs/frame-setup.md) | 1, prototype |
| `sergulath view open` / `close` | Opens the VR View unattended (a snapshot of `steamvr.showMirrorView` and a SteamVR restart) and undoes it. See [docs/checks/view-and-chaperone.md](docs/checks/view-and-chaperone.md) | 1, done |
| `sergulath chaperone show` / `apply` / `restore` | The play area: read it; set a size (and walls) through the chaperone setup API after a snapshot of `chaperone_info.vrchap`; write the file back. SteamVR 2.19.4 keeps even a "temporary" commit on disk, so the change lasts until `restore`, not for the session only | 1, done |
| `sergulath driver build` / `register` / `unregister` / `run` / `status` | A virtual controller driver (an OpenVR driver with a left and a right hand). `driver register` leaves the driver registered after exit. Use `driver unregister` to remove the registration. `driver run` attempts cleanup on exit. See [Pressing an overlay](#pressing-an-overlay) | 2, prototype (brought forward) |
| `sergulath controller connect` / `pose` / `button` / `dashboard` | Moves the virtual controllers and presses their buttons; `pose --show KEY` holds a hand so its wrist overlay faces the headset; `dashboard close` closes SteamVR's dashboard, which takes the buttons from apps | 2, prototype |
| `sergulath overlay press` | Points a virtual controller's laser at a spot on an overlay (from its real pose and size) and clicks the trigger | 2, prototype |
| `sergulath hmd on` / `off` / `run` / `status` | A virtual headset (SteamVR's bundled null driver) for checks nobody wears, with a snapshot of the settings it changes and a restore, also after a failure. A standing play area for the null headset's universe keeps SteamVR from opening Room Setup, and is taken out again by `hmd off` | 2, prototype |
| `sergulath asr serve` | A stand-in speech.cpp server (model list and Realtime WebSocket) that sends scripted, speaker-labelled captions, for checking an app's caption path with no model or sound. See [docs/checks/speaker-names.md](docs/checks/speaker-names.md) | 2, prototype |
| `sergulath audio devices` / `check` | Listens to an audio device for a few seconds: level (RMS and peak, dBFS) and how long it was above a threshold; a playback device is read through its loopback (no microphone permission), a recording device only with `--allow-input`. See [docs/checks/tts-virtual-mic.md](docs/checks/tts-virtual-mic.md) | 2, done |
| `sergulath tts serve` | A stand-in speech.cpp server that answers text to speech with a tone (or a WAV), for checking an app's speech path with no model | 2, done |
| `sergulath suite list` / `plan` / `run` | Runs end-to-end cases from a case file (TOML) and sums up pass, fail, error, unsupported, manual and skipped; ASTAROT's 26 cases are in `suites/astarot-e2e.toml`. See [docs/checks/e2e-suite.md](docs/checks/e2e-suite.md) | 2, done |
| `sergulath lock status` / `release --force --lease-id ID` | Who is using SteamVR on this PC. Commands that start, quit or restart SteamVR or change its headset, drivers or settings share one lease per PC; another working folder is refused (exit 4) until its command ends or its change (`hmd on`, `view open`, `chaperone apply`, `settings set`) is undone | 2, prototype |
| `sergulath soak` | Watches a running app over time (default 30 min): process stays alive, process-tree memory stays bounded after warmup, and named overlays stay shown (read-only). See [docs/checks/soak-and-upgrade.md](docs/checks/soak-and-upgrade.md) | 2, done |
| `sergulath upgrade channel` / `check` | **ASTAROT only, for now** (it assumes ASTAROT's packaging: the NSIS installer, `build-manifest.json`, and the profile's `[upgrade]` section). Checks the update channel manifest (read-only), or tests upgrading from an older version (0.6.0) to the beta channel or a local package in an isolated folder: settings and models survive and the updated app launches cleanly. See [docs/checks/soak-and-upgrade.md](docs/checks/soak-and-upgrade.md) | 2, done |
| `sergulath app status` / `start` / `stop` / `press` / `type` / `home` | The app under check: start it with a settings folder of its own (`--settings-dir`, `--fresh`), stop it, press its buttons by accessible name, type text into a control, or return to the home view | 2, done |

## Plan

Stage 0 turned the scripts that already existed into commands. Stage 1 measured how far a real headset can be checked without a person: SteamVR answers no overlay hit and hands out no overlay pixels while a Steam Frame is in standby, and the VR View is empty while it does not track. Stage 2 follows from that: virtual devices for what needs a pose, the headset's image for what needs pixels, stand-in servers for what needs a model, and a suite runner that puts them together.

## What the PC can see

Measured on 2026-11-22 with a Steam Frame over Steam Link, SteamVR 2.19.4 and VRChat, by showing a checkerboard test overlay in front of the headset:

| Route | Scene app | Overlays (captions, test overlay) | The headset's own screens (Steam Frame "outside the play area" camera screen) |
|---|---|---|---|
| VR View window (`sergulath view save`) | yes | yes | no: the view went black while the headset showed that screen |
| SteamVR screenshot API (`sergulath view screenshot`) | yes | no | no |
| Overlay pixels (`sergulath overlay --save`) | no | one overlay at a time, only raw-pixel overlays and not while the headset is in standby | no |
| The virtual headset's window (`sergulath view save --headset`, `--overlay KEY` for one overlay; measured 2026-11-23) | yes | yes, as drawn by the compositor | not applicable |

A standalone headset draws its system screens on its own side; they do not pass through the PC's compositor, so no PC-side route includes them.

On the headset (Steam Frame, over SSH with a registered key; `sergulath frame overlays`): the Frame runs its own SteamVR (vrserver, vrcompositor, vrdashboard, XRService for tracking and cameras, vrlink receiving the PC's frames, gamescope for Steam's 2D UI). The "outside the play space" screen is the on-device overlays `system.systemui` (its button, "プレイスペース外でカメラを有効にする") and `XRService-CameraOverlay` (the camera view). From an on-device background client:

| On-device route | Result |
|---|---|
| Overlay state (shown, alpha) | yes, for every system overlay: tells whether that screen is up |
| Overlay pixels (`GetOverlayImageData`) | only raw-pixel overlays: `system.systemui` (a UI atlas with the button). The camera view, the headset view and Steam's UI are GPU textures and answer error 24 |
| The composited headset image | not found yet. The compositor's debug command `screenshot_all_request` was accepted but wrote nothing; a Vulkan capture layer would need the compositor restarted with changed settings, which these read-only tools do not do |

The VR View shows the scene only while the headset tracks. When a Frame on a desk loses tracking (tracking result `calibrating_out_of_range`), the view below its toolbar turns one flat colour (black or grey); `view save` then reports the image as blank and exits with 1. Under the virtual headset the VR View stayed black on SteamVR 2.19.4 (2026-11-23): the null driver gave it no mirror. On SteamVR 2.19.6 (2026-12-01, the same Windows PC) it showed the scene and SteamVR's dashboard, and `view save` exited with 0. `view save --headset` works under the virtual headset on both versions and also shows what the null headset gets.

## Ground rules

1. Read-only by default. A change needs an explicit action word or flag.
2. Take snapshots before applying new SteamVR settings or play area changes. `hmd run` attempts restoration on exit, even after failure. Manual changes persist until the matching command (`hmd off`, `settings restore`, `view close` or `chaperone restore`).
3. `driver register` leaves the virtual controller driver registered after it exits. Pair it with `driver unregister`, and pair `hmd on` with `hmd off`. Check registration with `sergulath driver status`.
   - `driver run` attempts to unregister after successful registration, even if the driver was already registered or the subsequent SteamVR restart fails.
   - `hmd run` uses the same cleanup as `hmd off`. This cleanup can remove a pre-existing registration even without `--with-driver`. If an earlier cleanup step such as restoring settings or the play area fails, HMD cleanup stops before attempting to unregister.
4. Stop ASTAROT before running `app start --settings-dir DIR --require-isolation` for checks. Verify that ASTAROT uses `DIR` before sending input. Only ASTAROT has been tested. Without `--settings-dir`, a normal launch can use the usual settings. See [declarations and limits](docs/profiles.md).
5. No model downloads and no microphone use without the person's consent in the app's own dialog.
6. Records state the machine, the time (with the UTC offset) and the versions they were taken with. A result from one PC is not a general guarantee.

## Requirements

- Windows 10 or 11, or Linux (x86-64), with SteamVR (CI runs the unit tests on Windows and Linux)
- Python 3.11 or later and [pyopenvr](https://github.com/cmbruns/pyopenvr) for the client tools
- For `sergulath audio`: on Windows PyAudioWPatch (`pip install .[audio]`) and, for the speech check, a virtual audio cable (VB-CABLE was used); on Linux `pactl` and `parec` (libpulse) with PulseAudio or PipeWire
- On Linux, for pressing an app's buttons: AT-SPI's Python bindings for the system's Python (python-gobject and at-spi2-core; python3-gi and gir1.2-atspi-2.0 on Debian); for window capture: an X display (XWayland on a Wayland desktop) and libX11
- For the virtual controller driver: a Rust toolchain (no C++ compiler; the driver builds its vtables itself). CI builds, tests and stages it on Windows and Linux; only Windows has been tried with SteamVR

### Linux

`pip install .` and every command run on Linux too. What each part uses:

| Part | Windows | Linux |
|---|---|---|
| Processes and Steam | `tasklist`, `taskkill`, the registry | `/proc` and signals; Steam in `~/.steam/steam`, `~/.local/share/Steam` or the Flatpak folder, started with `steam` on `PATH`. SteamVR is quit with SIGTERM to vrmonitor |
| Starting SteamVR | through Steam | through Steam, which has to be running and signed in: SteamVR for Linux runs in the Steam Linux Runtime (sniper) and starts its compositor through Steam's launcher service. Process names inside it are read as on the host (`vrmonitor.exe`, see `core/host.py`) |
| Pressing the app's buttons (`app press`/`type`/`home`, `caption sample`) | UI Automation (Windows PowerShell) | AT-SPI, through the system's Python with `gi` (`SERGULATH_ATSPI_PYTHON` to choose another). The app must not run with `NO_AT_BRIDGE=1`; `app start` takes it out. WebKitGTK shows a `<details>` fold's `<summary>` with no role; it is pressed like WebView2's button |
| Window capture (`view open`/`close`/`save`, `caption check --view`) | PrintWindow | Xlib (`libX11`, `XGetImage`): the VR View (SteamVR's Qt has only xcb) and the null driver's window (vrcompositor-launcher.sh sets `SDL_VIDEODRIVER=x11`) are X11 windows, through XWayland on a Wayland desktop. Without `DISPLAY` these say they are not available |
| `audio` | WASAPI loopback (PyAudioWPatch) | `pactl` lists, `parec` records (PulseAudio, or PipeWire with pipewire-pulse): a playback device is a sink, read through its monitor. ASTAROT's virtual microphone route is a sink too ("VRCT Managed TTS Input", `vrct.managed.tts`, from 0.6.x) |
| Virtual controller driver | `bin/win64/driver_sergulath.dll` | `bin/linux64/driver_sergulath.so` (x86-64) or `bin/linuxarm64/driver_sergulath.so` (ARM64). Build it on the PC that runs SteamVR (the runtime uses the host's C library when it is newer); keep the checkout under the home folder, which the runtime shares |
| App profile | `%LOCALAPPDATA%\ASTAROT` | `[app.linux]`: the deb/rpm install `/opt/astarot/astarot`, logs in `$XDG_CONFIG_HOME/astarot/logs`. An AppImage or an unpacked tar.gz is given with `--exe` or `SERGULATH_APP_EXE`. A check's settings folder also holds the Linux data folder (`ASTAROT_DATA_DIR`) |
| `upgrade check` | setup.exe or ZIP; HKCU snapshot | the release's tar.gz unpacked over the older version (`[upgrade.linux]`), its version from build-manifest.json, the main window found through AT-SPI |

On a system that is neither, these parts say they are not available and exit with 1 (in JSON: `"status": "unsupported"` with `unsupported_on`, which `suite` counts as unsupported rather than failed).

Tried on 2026-11-29 (CachyOS, KDE Plasma 6.8.3 on Wayland, SteamVR 2.19.1 beta, Python 3.14.10): the unit tests (also on Python 3.11.18); building and staging the driver (it exports `HmdDriverFactory`) and registering it with `vrpathreg`, which left the rest of `openvrpaths.vrpath` unchanged; `steamvr status` reading vrmonitor inside the runtime and the version from its log, and SteamVR's processes ending after SIGTERM to vrmonitor; `audio devices` and `audio check` through PipeWire (a 2-second tone into a temporary null sink: 2020 ms of sound); `app start`/`stop`/`status`, `app press`, `caption sample start`/`stop` and `app home` through AT-SPI on a Linux build of ASTAROT 0.7.0-beta.2; `upgrade check` with tar.gz packages; Xlib window listing and capture on an XWayland. Not tried: anything with SteamVR running. Steam on that PC was not signed in, and SteamVR started on its own (`bin/vrstartup.sh`) stopped because its compositor could not start without Steam. So the OpenVR commands (`watch`, `overlay`, `view screenshot`, `chaperone`, `hmd`), the driver loaded by vrserver with `controller` and `overlay press`, and capturing SteamVR's own windows are not yet measured on Linux.

Tried on 2026-12-01 with Steam running and signed in (same PC, SteamVR 2.19.6, KDE Plasma 6.8.3 on Wayland, NVIDIA GeForce RTX 4080 SUPER with driver 620.73.04, Python 3.14.10). No headset is attached to that PC, and SteamVR on its own stops at start (`vrstartup.txt`: `VR_Init error, exiting: Hmd Not Found (108)`), so the run with SteamVR used the virtual headset. `sergulath hmd on` set `steamvr.forcedDriver` and `driver_null.*` after its snapshot and added the null headset's play area, and vrserver loaded the null driver as the headset (`vrserver.txt`: `Active HMD set to null.Null Serial Number`, `Found universe 2 in chaperone file`). But vrcompositor did not start, with the same error at every try, and `hmd on` failed with `SteamVR did not start within 90 s (2 attempts)`. Its log (`vrcompositor.txt`) has `CHmdWindowSDL: Using Wayland`, `Tried to find direct display through Wayland: (nil)`, `CHmdWindowSDL: VR requires direct mode.` and `Failed to start compositor: VRInitError_Compositor_CannotDRMLeaseDisplay`, although vrcompositor-launcher.sh exports `SDL_VIDEODRIVER=x11`. `hmd off` put the settings and `chaperone_info.vrchap` back as they were before `hmd on` (the same keys and values; the same file); its restart of SteamVR then stopped at Hmd Not Found (108) and it exited with 4, and `steamvr stop` quit SteamVR with no process left. So nothing that needs a running compositor is measured on Linux yet: `watch`, `overlay` (the list and `--save`), `view save` and `view screenshot`, `chaperone show`, `apply` and `restore`, the driver loaded by vrserver with `controller` and `overlay press`, and capturing SteamVR's own windows (the status window, the VR View, the virtual headset's window).

## Documentation

- [Write an app profile](docs/profiles.md) · [Starter TOML](examples/myapp-profile.toml)
- [Set up Steam Frame over SSH](docs/frame-setup.md) · [Troubleshooting](docs/troubleshooting.md)
- [Choose a capture method](#what-the-pc-can-see) · [Read the headset image](docs/checks/headset-view.md)
- [Run the ASTAROT suite](docs/checks/e2e-suite.md) · [Check cleanup and recovery](#ground-rules)
- [Environment variables](#environment-variables) · [Release notes](CHANGELOG.md)

## Why

Checking an overlay app in VR needs someone in the headset. A Steam Frame on a desk loses its tracking, goes to standby after a few minutes and takes its controllers with it, and the VR view mirror turns one flat colour (black or grey). SERGULATH gathers the steps that make such checks repeatable and, where possible, unattended, so they do not live as one-off scripts in each app's repository.

The first app it serves is [ASTAROT](https://github.com/kein5/astarot). App information (overlay keys, log paths, log lines to look for) lives in a profile, with ASTAROT-specific limits on settings isolation and upgrade. Write a profile for your own app with [docs/profiles.md](docs/profiles.md) and the starter template [examples/myapp-profile.toml](examples/myapp-profile.toml), and pass its file path as `--profile`.

**Sergulath's Emulation, Recording, Gauging & Unattended-Launch Automation Testing Harness**

## Contributing

Branches follow ASTAROT's: work on a feature branch and open a pull request into `develop` (the default branch), merged with a merge commit; `main` is updated from `develop` only for releases. Commit messages follow Conventional Commits.

Development setup and checks (no SteamVR or headset needed for the unit tests):

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .                                   # the package under test
python -m unittest discover -s tests -t .       # Python unit tests
cargo test --manifest-path driver/Cargo.toml    # the virtual controller driver (Rust)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the ground rules that apply to changes.

## License

MIT, see [LICENSE](LICENSE). pyopenvr and the OpenVR SDK keep their own license (BSD-3-Clause); see [NOTICE.md](NOTICE.md).

The name follows ASTAROT's internal code names, taken from demons said to serve Astarot ([kein5/astarot#689](https://github.com/kein5/astarot/issues/689)). Sergulath is listed in the *Grimorium Verum* under Nebiros. The name is a label only and implies nothing supernatural.
