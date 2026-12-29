<h1 align="center">
  <a name="sergulath"></a>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-horizontal-dark.png">
    <img src="docs/brand/logo-horizontal-light.png" width="600" alt="SERGULATH">
  </picture>
</h1>

<p align="center"><strong>Capture and test SteamVR overlays from the command line with a real or virtual headset.</strong></p>

<p align="center"><strong><a href="#quick-start">Quick start</a></strong> &nbsp; · &nbsp; <a href="#features">Features</a> &nbsp; · &nbsp; <a href="#commands">Commands</a> &nbsp; · &nbsp; <a href="#documentation">Documentation</a> &nbsp; · &nbsp; <a href="docs/README.ja.md">日本語</a></p>

<p align="center"><a href="https://github.com/kein5/sergulath/actions/workflows/tests.yml?query=branch%3Adevelop"><img src="docs/images/ci.svg" alt="CI · Tests on develop"></a> <a href="LICENSE"><img src="docs/images/license.svg" alt="License · MIT"></a> <a href="https://github.com/kein5/sergulath/releases/tag/v0.2.0"><img src="docs/images/release.svg" alt="Release · v0.2.0"></a> <a href="#linux"><img src="docs/images/platform.svg" alt="CLI · Windows and Linux"></a></p>

| Both eyes · Virtual headset | Raw pixels · ASTAROT1 |
|:---:|:---:|
| ![ASTAROT captions in front of the head and on the left controller](docs/images/captures/headset-view-virtual-hmd-astarot-captions.png) | ![ASTAROT multi-line caption without the surrounding scene](docs/images/captures/overlay-save-astarot1-multiline-caption.png) |
| [Capture the scene and overlays](#capture-examples) | [Save an overlay](#record-a-session) |

The virtual headset shows one line of text in front of the head and several lines on the left controller. Nobody wore a headset for this capture. We used Windows 11 and SteamVR 2.19.6 on December 1, 2026.

## Features

| Task | Where to start |
|---|---|
| Check visibility, opacity and placement. Save the raw pixels or crop an overlay from one eye. | [Capture examples](#capture-examples) |
| Position two virtual controllers and press a wrist launcher with the same gesture each time. | [Pressing an overlay](#pressing-an-overlay) |
| Record tracking and overlay changes as JSON Lines, then find gaps offline. | [Read a watch summary](#interpret-a-watch-summary) |
| Run end-to-end checks with scripted captions and tones. The stand-in speech servers need no model downloads. | [Unattended checks](#checks-nobody-wears) |

SERGULATH is at **stage 2** of development. The [command list](#commands) identifies prototypes. Steam Frame was the first physical headset we tested. See [Linux](#linux) for the limits of live SteamVR testing.

## Measured highlights

| Result | What was measured | Record |
|---|---|---|
| **12/12** | Each press of ASTAROT’s log button toggled the panel across two virtual-headset runs. | [Launcher · Nov 23](docs/checks/measurements-2026-11-23.md#launcher-presses) |
| **480×42 px** | The one-line caption was fully visible in the left eye at a window size of 1920 × 1080. | [Headset view · Nov 23](docs/checks/headset-view.md#measured-2026-11-23-this-windows-pc-steamvr-2194-astarot-060-beta2-with-its-own-settings) |
| **6/6 on 0.9.0** | On ASTAROT 0.9.0, the remeasured wrist `log` button toggled `ASTAROT2` six times in a guarded virtual-headset run (`--strict-cleanup`). Three unattended 930 s recordings on a Steam Frame held awake by software (S1) had no gap or freeze of 3 s or more; the Nov 27 run passed 21 of 26 cases on 0.7.0-beta.3 without `--slow`. | [0.9.0](docs/checks/astarot-090.md) · [0.7.0-beta.3](docs/checks/e2e-suite.md#the-settings-window-2026-11-27) |

Each result comes from a separate Windows run in 2026. We measured the caption in an earlier run than the one shown above.

## Quick start

With Python 3.13, 3.14 or 3.15 on Windows or Linux, you can preview an ASTAROT test without SteamVR or a headset.

### Install from source

These examples use the default branch, `develop`. To install the latest release instead, run `git checkout v0.2.0` before `pip install .`. You can also download the [v0.2.0 source archive](https://github.com/kein5/sergulath/releases/tag/v0.2.0) (December 24, 2026). The release contains source only. There is no PyPI package yet.

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .
```

For audio capture on Windows, replace the last command with `pip install ".[audio]"` to include PyAudioWPatch. Linux uses [system tools](#linux).

### Preview a test offline

List the app profiles, then preview E16. This case opens and closes ASTAROT's VR panel from the wrist launcher.

```sh
sergulath profiles
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
```

Look for `planned     virtual    E16` between setup and cleanup. The plan lists the steps without running them.

> **Before you run E16** · Read the [requirements](#requirements) and [ground rules](#ground-rules). Running E16 restarts ASTAROT and switches SteamVR to the virtual headset. Build the virtual controller driver from source with `sergulath driver build`. See [Linux](#linux) for the limits of live testing.

### Record a session

Check whether SteamVR is running. Start it through Steam before sampling devices. If you plan to use `--frame`, complete the [SSH setup](docs/frame-setup.md) first.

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

### Capture examples

With ASTAROT showing captions in the [virtual headset](#checks-nobody-wears), save both eyes or crop the one-line caption from one eye. For the raw multi-line caption shown above, look for `ASTAROT1.png` in the overlay output folder.

```sh
sergulath view save --headset --out records/headset.png
sergulath view save --headset --overlay ASTAROT0 --out records/caption-one.png
sergulath overlay --profile astarot --save records/overlays
```

[Compare capture methods](#what-the-pc-can-see) · [Headset measurements](docs/checks/headset-view.md)

### Interpret a watch summary

Listing overlays with `overlay` is read-only. `overlay press` can send controller input. `watch`, `profiles` and `caption check` are read-only. Running `caption sample` presses the app's own sample button. During a live check, `watch` and `overlay` connect to a running SteamVR instance as background OpenVR clients.

`watch summary` reads only the saved JSON Lines file. UTF-8 works with or without a byte order mark (BOM). UTF-16 requires a BOM, which Windows PowerShell 5.1 adds when you redirect output. CSV omits the extra Frame and overlay rows, and a round without devices is a row with only `time` and `sample`.

The summary sorts HMD samples by sample number before it identifies runs, even when timestamps go backward. For each run of consecutive HMD samples with `pose_valid=false`, the summary shows the first and last sample numbers and times. It checks every number from 0 through the highest number recorded by any source. A number with no HMD row counts as a missing sample and ends the run. Rounds that `watch` never reached, such as when it was stopped early, have no rows, so the summary cannot count them.

All sources in a single round share one timestamp. If two nonempty times differ for the same sample number, both headset and overlay summaries report the conflicting line and exit 2.

If HMD rows share a sample number, the summary counts them once when `time`, `pose_valid`, and `activity` match. If any of these fields differ, `watch summary` reports the conflicting line and exits with code 2.

When SteamVR lists no headset and no controller, `watch` still records the round, as a `no_devices` row with its number and time, and the summary counts it as missing. Older recordings lack this row. Their Frame and overlay rows from such rounds have sample number 0 and an empty time, so repeated rounds share the same number.

The summary counts standby and Frame probe failures (SSH, initialization or interface errors, or a probe that stopped early) separately, each at most once per sample number. A missing individual overlay doesn't count as a probe failure. The summary draws no conclusions about cause when events coincide.

With `--format json`, each run gets one `invalid_pose` row. A single `summary` row comes last, even when the exit code is 1. By default, exit 1 means `hmd_samples` is 0, but `missing_hmd` and `frame_errors` can still be nonzero. Default exit codes are 0 for success, 1 for no HMD samples, 2 for malformed input (including a truncated JSON line) and 4 for a file error.

Add `--require-all-poses-valid` to `watch summary --input FILE` to require a valid headset pose at every sample number from zero through the last. An invalid pose, a gap or an empty recording gives exit 1 without changing the summary. This option cannot be combined with `--overlay-key`.

To check the TRIMASEL keyboard, start SteamVR and TRIMASEL on Windows. Create the `records` folder if needed. Choose an unused file name in both commands because `>` overwrites an existing file.

The first command samples the keyboard three times, one second apart. The second reads that file offline. For another app, use its profile and the same exact key in both commands.

```sh
sergulath watch --profile trimasel --overlay trimasel.keyboard --count 3 --interval 1 --format json > records/keyboard.jsonl
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --format json
```

The single `overlay_summary` row counts distinct sample numbers for that key (`samples`). Each is either `visible`, `hidden` (found but not visible) or `not_found`. Lookup errors also count as `not_found`. Visibility uses the OpenVR flag alone. `missing` counts numbers from zero through the last recorded sample with no row for this key. Frame rows do not supply OpenVR observations. Repeated rows must agree on time, found and visible. Exit 0 means at least one observation, even if the overlay was never found. Exit 1 means none. No headset row is needed.

If the keyboard was visible once and hidden twice, the result looks like this. Check `visible` to tell whether it appeared. Exit 0 alone cannot tell you.

```json
{"source":"overlay_summary","key":"trimasel.keyboard","samples":3,"visible":1,"hidden":2,"not_found":0,"missing":0}
```

For an automated check, add `--require-visible` to the summary command. It still prints the counts and exits 1 if no sample has the OpenVR visibility flag set for this key. This does not check pixels.

```sh
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --require-visible --format json
```

Use `--require-found` with `--overlay-key` to check whether OpenVR found the overlay at least once. Both visible and hidden overlays count. If every lookup failed or the key is absent, the command exits with 1. The JSON fields stay the same.

Use `--require-all found` to require a successful lookup at every sample, even if visibility changes. `--require-final found` checks only the last sample and reports the actual visibility in `final_state`.

Use `--require-hidden` to check that OpenVR found the key but reported it hidden at least once. A missing sample or failed lookup does not qualify. Exit 1 means no such sample.

Use `--require-all visible` or `--require-all hidden` to check every sample number from zero through the last. An empty recording, a gap, a failed lookup or a different state gives exit 1. This checks sampled states only. Changes between samples can go undetected.

Use `--require-final visible` or `--require-final hidden` to check the highest sample number in the recording, regardless of line order. The summary adds `final_state`. A different state, a failed lookup (`not_found`) or no row for the key (`missing`) gives exit 1. This checks the recording only.

Use `--require-all not-found` to require an explicit failed lookup at every sample from zero through the last. An empty recording, a gap or even one successful lookup (including a hidden overlay) gives exit 1.

Use `--require-final not-found` to check for an explicit failed lookup in the last sample (`final_state=not_found`). A missing row or an empty recording gives exit 1. A failed lookup alone cannot confirm that the app exited.

To check for a change, use `--require-transition visible` or `--require-transition hidden` instead of `--require-visible`. The summary adds `became_visible` and `became_hidden`. A switch counts only between consecutive sample numbers that both found the key. An initially visible overlay alone does not count as appearing. Exit 1 means no matching switch. A switch alone does not prove what caused it.

```sh
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --require-transition visible --format json
```

Records can show a room, a desktop or file names. Git ignores `records/`.

### Checking a caption without anyone at the PC

Both the app and SteamVR must be running. Even if the app is in the tray, you don't need to open a window by hand. In that case, `caption sample start` opens the main window by launching the executable named in `SERGULATH_APP_EXE`. Point it to the build you're checking, whether installed or not. The profile's install path may point to a different build, so the command starts nothing and exits with code 2 if the variable is missing.

```sh
sergulath caption sample start              # bring up the main window, open the captions page, start the app's sample
sergulath caption check --view records/caption.png   # exit 0 when the one-line caption overlay is shown and drawn
sergulath caption sample start --line multi # the same for the multi-line caption (it hangs on the left hand)
sergulath caption check --line multi
sergulath caption sample stop               # stop the sample and close the settings window
```

Launching the executable again hands control to the running app, which opens its main window. Only one instance stays open.

SERGULATH presses buttons by their accessible names through Windows UI Automation or AT-SPI on Linux. The profile lists the names for each UI language (`[ui.ja]` for ASTAROT). SERGULATH looks for each name in the main window first, then in the app's other windows (`[app.other_windows]`).

Starting with ASTAROT 0.7.0-beta.3, settings open in a separate window called "ASTAROTの設定". Both `caption sample stop` and `app home` press "設定を閉じる" to close it.

The app's own sample sends a caption once a second while the settings page is open. It leaves all settings unchanged. `caption check` checks whether the caption overlay is visible, has opacity greater than 0 and at most 1, and contains drawn content. For invalid opacity readings outside [0, 1] or NaN, `caption check`, `overlay` and `watch --overlay` report `null` in JSON and `invalid` in text. Captions fade out a few seconds after the last line.

The VR View shows captions only while the headset tracks. A Steam Frame left on a desk loses tracking and the view turns a single solid colour. The `--view` option records that image as blank. It needs the VR View window open (`sergulath view open`); if the window is closed or minimized, nothing is saved and `caption check` exits with 4. To see a caption without anyone wearing a headset, crop it from the virtual headset's image (see [Checks nobody wears](#checks-nobody-wears)).

## The command line comes first

Every SERGULATH feature is a subcommand of `sergulath`. You can run commands by hand or call them from scripts, CI or other agents. Use pipes and files to pass results between commands. The underlying Python package (`sergulath.core`) serves the commands and prints nothing. It isn't intended as a separate interface.

All commands follow the same conventions.

- Commands write data to stdout and messages to stderr.
- The default, `--format text`, produces human-readable output. Use `--format json` to send JSON Lines to `jq` or other commands. Each record contains one object.
- No command prompts or waits for input.
- Read-only commands never start SteamVR. Operations that can start it through Steam include `steamvr start`, `--restart`, `hmd on/off/run`, `view open/close`, `chaperone restore` and suite steps that call them.
- Use `--csv` or `--save` to choose where to save results. `settings set`, `hmd on` and `view open` automatically save snapshots under `records/settings/` before applying new settings. `settings restore` marks the snapshot as restored without taking a new one.

| Exit codes | When they apply |
|---|---|
| Default | Exit codes are `0` for success, `1` for an unmet check or unavailable feature, `2` for usage errors, `3` when SteamVR is unavailable and `4` for failure. `driver run` and `hmd run` pass through the child command’s exit code by default. If that command cannot start, they change nothing and return `2`. If recovery fails, stderr reports the reason and the child’s code (`child_exit`). Add `--strict-restore` before `--` to return `4` on recovery failure. |
| `frame overlays` | `frame overlays` returns `1` if none of the requested overlays were found or `--save` had no image to save, `3` if OpenVR initialization failed on the headset (`init_error`) and `4` if the overlay interface could not be obtained (`interface_error`), the probe stopped before it read every overlay (`unread`) or an image could not be copied back (`copy_error`). |
| `suite run` | `suite run` returns `1` if a case fails or encounters an error, or if it runs no case, as with a long case and no `--slow`. With `--strict-cleanup`, a failed reset or teardown takes precedence and returns `4`. Without the flag, the command reports cleanup problems without changing the exit code. |

When a run gets stuck, see [docs/troubleshooting.md](docs/troubleshooting.md).

### Environment variables

For the settings below, you can use environment variables in place of command-line options or as defaults when you omit the options.

| Variable | What it does |
|---|---|
| `SERGULATH_APP_EXE` | The app's executable, instead of the profile's `exe` (an AppImage or an unpacked build, for example). `--exe` wins over it. `caption sample start` starts only this one (never the profile's) when it has to bring a hidden main window up. |
| `SERGULATH_ATSPI_PYTHON` | On Linux, the Python that has the AT-SPI bindings, used to press the app's buttons. |
| `SERGULATH_STATE_DIR` | The folder for the per-PC lock and its state (default: the local app-data folder). |
| `SERGULATH_OWNER` | The identity this working folder holds the PC lock under (default: the folder's path). |
| `SERGULATH_UPGRADE_FROM` / `SERGULATH_UPGRADE_TO` | Local package paths used by `sergulath upgrade check` when `--from` / `--to` are not given. |
| `SERGULATH_OPENVR_LIB` | On Linux, path of `libopenvr_api.so` for local OpenVR fallback loading (and for the `frame` probe when set in the headset's own environment; default `/opt/steamvr/bin/linuxarm64/libopenvr_api.so`). |
| `SERGULATH_FRAME_OPENVR_LIB` | On the PC, explicit path of `libopenvr_api.so` on the headset, forwarded by `sergulath frame` over SSH as `SERGULATH_OPENVR_LIB` without affecting PC-local OpenVR loading. |

SERGULATH sets three more variables for its helpers. Leave these to SERGULATH. The button helper receives its request in `SERGULATH_UIA`. The probe that runs on the headset over SSH receives `SERGULATH_KEYS` and `SERGULATH_SAVE_DIR`.

## Pressing an overlay

The virtual controller driver (`driver/`) is a SteamVR driver written in Rust. It runs as a DLL on Windows and a shared library on Linux. It gives SteamVR a left and a right controller. SERGULATH moves the controllers and presses their buttons over UDP on 127.0.0.1.

`sergulath driver status` exits 0 if the driver is registered, even before SteamVR loads it. Use `sergulath driver status --require-loaded` before sending input. It exits 1 if the driver is unregistered or does not answer the state request. Neither check starts SteamVR.

The driver adds a device when it receives a UDP `connect` command. In addition to `controller connect`, both `overlay press` (even with `--dry-run`) and `controller dashboard close` can send this command.

Run `sergulath driver` in the folder of the cloned repository. The driver's sources are there, and the built driver goes there too.

Before sending input, run `sergulath controller state --require-connected left`. Add `--require-connected right` to check both hands. The command reports both hands and exits 1 if the driver does not report every requested hand connected. This checks the driver state only. Apps may still lack a valid pose.

If the reply omits a hand, `--require-connected` checks only the requested hands. A missing requested hand gives exit 1. Text shows `unknown` for the missing hand and JSON preserves the original reply. Without the option, an incomplete pair still gives exit 4.

`controller button` presses only a connected virtual controller; otherwise it exits 4. `--state up` works without one.

To bring a wrist overlay into view, use its SteamVR key and the hand it follows. For example, if ASTAROT1 follows the left virtual controller, run `sergulath controller pose --hand left --show ASTAROT1`.

- Before moving, `--show` checks the headset pose and the device the overlay follows. If the headset has no valid pose or the overlay does not follow the selected connected virtual controller, the command exits 4 without moving the hand.
- After sending a pose, both `--show` and `--position` exit 1 if apps cannot see a valid pose for that virtual controller. Check whether a real controller has the same hand role.

By default, `sergulath controller dashboard close` succeeds once the dashboard closes, even if apps still cannot receive buttons. Before sending a button press, run `sergulath controller dashboard close --require-input` and check for exit 0. It returns 1 if no single poll within three seconds finds the dashboard closed and input available, even if the dashboard was already closed at the start.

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

ASTAROT and other apps that read buttons with `GetControllerState` receive trigger (`k_EButton_SteamVR_Trigger`), grip and application menu input through the driver's legacy binding. SteamVR reserves the system button for itself.

On 2026-11-23 we tested SteamVR 2.19.4 with a Steam Frame in standby on a desk. The virtual controller driver loaded alongside the Frame driver. Both controllers had valid poses and the correct left and right roles. ASTAROT's launcher followed the virtual left hand.

SteamVR's `ComputeOverlayIntersection` returned no hit for any overlay. We got the same result with an opaque overlay created by SERGULATH and when calling from an overlay app. ASTAROT's laser uses the same call, so it can't press anything while the headset is in standby. The headset must be awake for this check. The VR View also goes black in standby.

We tried blocking standby through the driver's `ShouldBlockStandbyMode`. The internal UDP command `standby block` controls this setting and has no public CLI equivalent. Blocking standby made no difference. The headset reported `idle` either way. ASTAROT logged the virtual grip (`overlay grab: hand 2 grip true hit none`), but its laser hit nothing. The remaining difference was the missing headset pose.

We also tried the virtual headset (`sergulath hmd`) on the same PC on 2026-11-23. We could press the launcher without anyone wearing a headset.

```sh
sergulath hmd run --with-driver -- python examples/astarot_launcher_e2e.py 6
```

`hmd run` takes a snapshot of `steamvr.forcedDriver` and `driver_null.*`, registers the virtual controllers only with `--with-driver` and restarts SteamVR through Steam. The null headset reports a fixed head pose at the standing origin.

SteamVR opens its dashboard when no game is running. Apps receive no button input while it's open, so the script closes it and checks that apps can receive input before moving the hand. The script then positions the left hand so the launcher faces the head and presses the launcher's log button six times. The VR panel toggled on 12 of 12 presses across two runs and on 10 of 10 additional manual presses.

Afterwards, `hmd run` restores the settings, removes any registration it added and restarts SteamVR. The Steam Frame automatically became the active headset again. While the virtual headset is active, SteamVR stops using the Frame as its headset and the Frame shows nothing from the PC.

Each press holds the trigger for 0.3 s. ASTAROT missed a 0.15 s press and treats 0.6 s as a long press. A long press on the log button recalls the log.

## Checks nobody wears

A Steam Frame left on a desk loses tracking and goes to sleep. Its controllers disconnect too. For unattended checks, virtual devices take the place of a person wearing a headset and holding controllers. Stand-in servers replace the models.

| What | How | Details |
|---|---|---|
| A headset with a fixed head pose | `sergulath hmd on --with-driver --window 0 0 1920 1080` (snapshot, restart through Steam), `hmd off` | [Pressing an overlay](#pressing-an-overlay) |
| What the headset shows | `sergulath view save --headset --out records/headset.png`: the virtual headset's window, both eyes, scene and overlays | [What the PC can see](#what-the-pc-can-see) |
| One overlay as the wearer sees it | `sergulath view save --headset --overlay ASTAROT0 --out records/caption-one.png`: the overlay's box, found from its pose and a calibration probe. It reads overlays whose pixels SteamVR does not hand out (GPU textures, a headset in standby) | [docs/checks/headset-view.md](docs/checks/headset-view.md) |
| Captions with speaker names, without a model | `sergulath asr serve`: a stand-in speech.cpp server that sends scripted, speaker-labelled captions | [docs/checks/speaker-names.md](docs/checks/speaker-names.md) |
| Speech reaching the virtual microphone, without a model | `sergulath tts serve` answers with a tone; `sergulath audio check` listens to the virtual cable's loopback | [docs/checks/tts-virtual-mic.md](docs/checks/tts-virtual-mic.md) |
| The VR View and the play area | `sergulath view open` / `close`, `sergulath chaperone show` / `apply` / `restore` | [docs/checks/view-and-chaperone.md](docs/checks/view-and-chaperone.md) |
| An app's end-to-end cases in one run | `sergulath suite run --cases suites/astarot-e2e.toml` (ASTAROT's 26 cases; the app runs with its own settings folder) | [docs/checks/e2e-suite.md](docs/checks/e2e-suite.md) |

To preview E16 offline, use `plan`. It reads the case file and checks the launcher's button against the available app profile. The matching `run` stops and restarts ASTAROT and switches SteamVR to the virtual headset.

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run  --cases suites/astarot-e2e.toml --only E16
```

Someone still needs to wear a headset with active tracking to check captions in the VR View or wake-up from standby. To check whether tracking returns, someone has to lift the headset. Anything the standalone headset draws itself also needs a person to check it.

## Check TRIMASEL overlay registration

From the repository root, check the bundled process name and overlay keys, then preview the six cases. These commands work without SteamVR or a headset.

```sh
sergulath profiles check --profile trimasel --for app-process
sergulath profiles check --profile trimasel --for overlay
sergulath suite plan --cases suites/trimasel-overlays.toml --require-profile
```

For a live check on Windows, use a PC available for testing with SteamVR and TRIMASEL already running. Check for an existing lease or pending recovery first.

```sh
sergulath lock status
sergulath lock diagnose
```

Continue only if both return 0. Use a fresh recording folder for each run to keep previous logs.

```sh
sergulath suite run --cases suites/trimasel-overlays.toml --require-profile --record records/trimasel-01 --format json
```

Each case looks for one exact key. All six must be found: the keyboard, launcher, two pointers and two lasers. A hidden overlay still counts. The suite sends no input and leaves the app running. A pass establishes registration only. Visibility and typing still need separate checks.

## Temporary SteamVR power settings

Use these trials to see whether SteamVR can delay screen shutoff or keep the compositor drawing in standby. The trials can increase power use and can't reliably wake a sleeping Frame's screens from the PC. They leave Frame and OS settings unchanged. Check mirror updates, tracking validity and the headset's screens separately.

Start SteamVR with the physical headset selected. Finish other sessions and undo any pending changes. Measure a baseline before trying each option separately. You can also use both options together.

```sh
sergulath sleep status --format json
sergulath sleep run --duration 900 --screen-timeout 1800 --restart --format json
sergulath sleep run --duration 900 --keep-rendering --restart --format json
sergulath sleep wait --timeout 30 --format json
```

- `status` reads both values from the file and lists pending snapshots. If a key is absent (`{"__absent__": true}`), the effective default is unknown.
- `run` requires a positive, finite time in seconds and explicit permission to restart. It takes an exclusive SteamVR lease and refuses to run with virtual HMD settings. It stops SteamVR, snapshots only the selected keys and restarts through Steam. `--screen-timeout` sets `power.turnOffScreensTimeout` in seconds. `--keep-rendering` sets `power.pauseCompositorOnStandby=false`. Timing starts after the restart and file readback. Allow extra time for both restarts. On completion or Ctrl+C, the command stops SteamVR and restores the same keys, removing any that were originally absent. It then restarts SteamVR and checks the file again. Exit 0 confirms that the trial and restoration completed. The display state remains unverified.
- `wait` sends no input. It exits with code 0 as soon as the HMD is connected with a valid pose, `running_ok` tracking and `user_interaction` activity. This can happen on the first sample. A timeout returns 1. Physical wake remains `unknown`. Usage errors return 2, missing required SteamVR returns 3 and conflicts, interruptions or restoration failures return 4.

After a forced stop or failed restoration, check `sergulath lock status`, `sergulath sleep status` and `sergulath settings pending` in the original folder. If `lock status` lists `unverified_pids`, SERGULATH couldn't confirm the identity of those processes. The lease remains in place. Check the process and the original session before considering a forced release.

If the process died during the first shutdown before it saved a snapshot, the trial changed no keys. If nothing is pending and SteamVR has stopped, use `sergulath steamvr start`.

Use the current CLI for every session. If a legacy lease marker error names an old `.guard` file, close all SERGULATH clients. Confirm that the file is no longer in use, remove only that file and retry with the current CLI.

You can't use `lock release --force` to release a command's lease while SERGULATH can verify that the command is running. Current commands hold an OS file lock for their lifetime, so PID reuse alone can't block recovery.

Older leases may lack a command marker. Once you've confirmed that the original process has ended, the same command can clear unverified PIDs from those leases. It keeps the recovery reservation and exits with code 4 if there are no PIDs to clear. Restore as the original owner, using the same `SERGULATH_OWNER` if set.

While a sleep snapshot is pending, the lease blocks other changes, including a second recovery from the same folder. Wait until the trial process has ended. Then use **the exact sleep snapshot path** printed on stderr with `sergulath settings restore --snapshot "FILE" --restart`. If startup takes longer than 90 seconds, append `--timeout 240` to allow four minutes per attempt. Check status again.

Keep the snapshot at its original path. Recovery checks the owner, snapshot path, SteamVR settings path and power keys. Early development snapshots lack owner metadata. If the reservation is also gone, use only a trusted original in the original records/settings folder. Specify its exact path with `--snapshot` and include `--restart`.

If SteamVR is already running immediately after the write, retry the same restore command. The snapshot stays pending until restart and readback both succeed. Finish any virtual headset session with `hmd off` before testing. Never override virtual-headset protection for a trial.

Save the host, time with UTC offset, OS, SERGULATH and SteamVR versions (when available), target HMD, changes and restore result as JSON Lines. Record the Frame and app versions separately. During the trial, run `watch` and record a changing display so you can compare device samples with the last visible update. If you test input, log which hand you used, `hit_uv` and the independent result from the app. These commands perform no presses and cannot see inside the headset.

## Commands

Run `sergulath --help` to list commands. For a command's options, use its own help, such as `sergulath overlay --help`. The stage column follows the [development plan](#plan).

[Tracking and logs](#tracking-and-logs) · [Capture and captions](#capture-and-captions) · [SteamVR and settings](#steamvr-and-settings) · [Virtual devices](#virtual-devices) · [Speech and audio](#speech-and-audio) · [App tests](#app-tests)

### Tracking and logs

| Command | What it does | Stage |
|---|---|---|
| `sergulath watch` | Samples headset and controller connection, pose validity, tracking result and the headset's activity level at a fixed interval | 0, done |
| `sergulath watch summary` | Summarizes invalid headset poses or one overlay's visibility from saved JSON Lines | 0, done |
| `sergulath logs` | Builds one timeline from `vrserver.txt`, `vrcompositor.txt` (with what SteamVR moved to `*.previous.txt`) and the app's log (local time with its offset) | 0, done |

### Capture and captions

| Command | What it does | Stage |
|---|---|---|
| `sergulath overlay` | Lists an app's overlays and saves their pixels (`IVROverlay::GetOverlayImageData`); `--placement` reads what each follows and where it sits; `watch --overlay` samples them over time | 0, done |
| `sergulath view save` / `screenshot` | Saves what the headset shows: the VR View window (scene and overlays), the virtual headset's window (`--headset`), or a SteamVR screenshot (scene only). `--headset --overlay KEY` cuts one overlay out of the virtual headset's image, for overlays whose pixels SteamVR does not hand out. See [What the PC can see](#what-the-pc-can-see) and [docs/checks/headset-view.md](docs/checks/headset-view.md) | 0, done |
| `sergulath view open` / `close` | Opens the VR View unattended (a snapshot of `steamvr.showMirrorView` and a SteamVR restart) and undoes it. See [docs/checks/view-and-chaperone.md](docs/checks/view-and-chaperone.md) | 1, done |
| `sergulath caption sample start` / `stop`, `sergulath caption check` | Sends the app's sample caption from the session side, and checks that the caption overlay renders | 0, done |
| `sergulath frame overlays` | Reads a standalone headset's own system overlays over SSH (state, and images where readable). Setup: [docs/frame-setup.md](docs/frame-setup.md) | 1, prototype |
| `sergulath frame worn status` / `on` / `off` / `run` | Keeps a Steam Frame that lies on a desk awake, as if someone wore it. **Changes a setting on the headset** and puts it back: [docs/frame-setup.md](docs/frame-setup.md#keeping-the-headset-awake-frame-worn) | prototype |

### SteamVR and settings

| Command | What it does | Stage |
|---|---|---|
| `sergulath steamvr status` | Reports SteamVR: running or not, whether `vrmonitor` runs, its version, the headset's and controllers' state | 0, done |
| `sergulath steamvr start` / `wait` / `stop` | Starts SteamVR through Steam, waits for the headset (connected or tracking), quits SteamVR | 0, done |
| `sergulath sleep status` / `run` / `wait` | [Temporary SteamVR power settings](#temporary-steamvr-power-settings) and read-only tracking observation | prototype |
| `sergulath settings show` / `set` / `restore` / `pending` | SteamVR settings (`section.name=value`), changed only after a snapshot of the keys, restored key by key. A snapshot taken while a virtual headset was already on (its "before" holds `forcedDriver` `null`) is marked and not restored unless `--allow-virtual-before` | 0, done |
| `sergulath chaperone show` / `apply` / `restore` | The play area: read it; set a size (and walls) through the chaperone setup API after a snapshot of `chaperone_info.vrchap`; write the file back. SteamVR 2.19.4 keeps even a "temporary" commit on disk, so the change lasts until `restore`, not for the session only | 1, done |
| `sergulath lock status` / `diagnose` / `release --force --lease-id ID` | Who is using SteamVR on this PC. Commands that start, quit or restart SteamVR or change its headset, drivers or settings share one lease per PC; another working folder is refused (exit 4) until its command ends or its change (`hmd on`, `view open`, `chaperone apply`, `settings set`) is undone. `diagnose` explains a lease that stays and names the folder and command that undo it, without changing anything | 2, prototype |

### Virtual devices

| Command | What it does | Stage |
|---|---|---|
| `sergulath hmd on` / `off` / `run` / `status` | A virtual headset (SteamVR's bundled null driver) for checks nobody wears, with a snapshot of the settings it changes and a restore, also after a failure. A standing play area for the null headset's universe keeps SteamVR from opening Room Setup, and is taken out again by `hmd off` | 2, prototype |
| `sergulath driver build` / `register` / `unregister` / `run` / `status` | A virtual controller driver (an OpenVR driver with a left and a right hand). `driver register` leaves the driver registered after exit. Use `driver unregister` to remove the registration. `driver run` attempts cleanup on exit. See [Pressing an overlay](#pressing-an-overlay) | 2, prototype (brought forward) |
| `sergulath driver worn on` / `off` | Tells SteamVR on this PC that someone wears the headset, so it stays out of standby during a check nobody wears. Needs the driver loaded and ends with SteamVR. See [docs/frame-setup.md](docs/frame-setup.md#keeping-the-headset-awake-frame-worn) | prototype |
| `sergulath controller connect` / `disconnect` / `state` / `pose` / `button` / `dashboard` | Moves the virtual controllers and presses their buttons; `pose --show KEY` holds a hand so its wrist overlay faces the headset; `dashboard close` closes SteamVR's dashboard, which takes the buttons from apps | 2, prototype |
| `sergulath overlay press` | Points a virtual controller's laser at a spot on an overlay (from its real pose and size) and clicks the trigger | 2, prototype |

### Speech and audio

| Command | What it does | Stage |
|---|---|---|
| `sergulath asr serve` | A stand-in speech.cpp server (model list and Realtime WebSocket) that sends scripted, speaker-labelled captions, for checking an app's caption path with no model or sound. See [docs/checks/speaker-names.md](docs/checks/speaker-names.md) | 2, prototype |
| `sergulath tts serve` | A stand-in speech.cpp server that answers text to speech with a tone (or a WAV), for checking an app's speech path with no model | 2, done |
| `sergulath audio devices` / `check` | Listens to an audio device for a few seconds: level (RMS and peak, dBFS) and how long it was above a threshold; a playback device is read through its loopback (no microphone permission), a recording device only with `--allow-input`. See [docs/checks/tts-virtual-mic.md](docs/checks/tts-virtual-mic.md) | 2, done |

### App tests

| Command | What it does | Stage |
|---|---|---|
| `sergulath profiles` / `check` | Lists the bundled app profiles (per-app, per-version facts, starting with ASTAROT's) and checks a profile offline for a given command | 0, done |
| `sergulath app status` / `start` / `stop` / `press` / `type` / `home` | The app under check: start it with a settings folder of its own (`--settings-dir`, `--fresh`), stop it, press its buttons by accessible name, type text into a control, or return to the home view | 2, done |
| `sergulath suite list` / `plan` / `run` | Runs end-to-end cases from a case file (TOML) and sums up pass, fail, error, unsupported, manual and skipped; ASTAROT's 26 cases are in `suites/astarot-e2e.toml`. See [docs/checks/e2e-suite.md](docs/checks/e2e-suite.md) | 2, done |
| `sergulath soak` | Watches a running app over time (default 30 min): process stays alive, process-tree memory stays bounded after warmup, and named overlays stay shown (read-only). See [docs/checks/soak-and-upgrade.md](docs/checks/soak-and-upgrade.md) | 2, done |
| `sergulath upgrade channel` / `check` / `restore` | **ASTAROT only, for now** (it assumes ASTAROT's packaging: the NSIS installer, `build-manifest.json`, and the profile's `[upgrade]` section). Checks the update channel manifest (read-only), or tests upgrading from an older version (0.6.0) to the beta channel or a local package in an isolated folder: settings and models survive and the updated app launches cleanly. `restore` puts the Windows registry back after a check that was killed while an installer ran. See [docs/checks/soak-and-upgrade.md](docs/checks/soak-and-upgrade.md) | 2, done |

## Plan

In stage 0 we turned existing scripts into commands. In stage 1 we tested how much we could check on a physical headset without anyone wearing it. When a Steam Frame is in standby, SteamVR reports no overlay hits and returns no overlay pixels. The VR View is blank while the headset has no tracking.

Those results shaped stage 2. We use virtual devices for checks that need a pose, the headset image for pixel checks and stand-in servers for checks that need a model. A suite runner combines them.

## What the PC can see

On 2026-11-22 we displayed a checkerboard test overlay in front of the headset to see which capture methods picked it up. We used a Steam Frame connected over Steam Link, SteamVR 2.19.4 and VRChat.

| Route | Scene app | Overlays (captions, test overlay) | The headset's own screens (Steam Frame "outside the play area" camera screen) |
|---|---|---|---|
| VR View window (`sergulath view save --out records/view.png`) | yes | yes | no: the view went black while the headset showed that screen |
| SteamVR screenshot API (`sergulath view screenshot --dir records`) | yes | no | no |
| Overlay pixels (`sergulath overlay --save records/overlays`) | no | one overlay at a time, only raw-pixel overlays and not while the headset is in standby | no |
| The virtual headset's window (`sergulath view save --headset --out records/headset.png`, `--overlay KEY` for one overlay; measured 2026-11-23) | yes | yes, as drawn by the compositor | not applicable |

A standalone headset draws its own system screens. They bypass the PC's compositor, so none of the PC capture methods can see them.

We connected to the Steam Frame over SSH with a registered key and ran `sergulath frame overlays`. The Frame runs its own SteamVR, including vrserver, vrcompositor and vrdashboard. XRService handles tracking and cameras, vrlink receives frames from the PC and gamescope displays Steam's 2D UI.

Two overlays on the headset make up the "outside the play space" screen. The `system.systemui` overlay contains the "プレイスペース外でカメラを有効にする" button. `XRService-CameraOverlay` shows the camera view. The table shows what a background client on the headset could see.

| On-device route | Result |
|---|---|
| Overlay state (shown, alpha) | yes, for every system overlay: tells whether that screen is up |
| Overlay pixels (`GetOverlayImageData`) | only raw-pixel overlays: `system.systemui` (a UI atlas with the button). The camera view, the headset view and Steam's UI are GPU textures and answer error 24 |
| The composited headset image | not found yet. The compositor's debug command `screenshot_all_request` was accepted but wrote nothing; a Vulkan capture layer would need the compositor restarted with changed settings, which these read-only tools do not do |

The VR View shows the scene only while the headset tracks. When a Frame on a desk loses tracking (`calibrating_out_of_range`), everything below the toolbar turns solid black or grey. `view save` reports a blank image and exits with code 1.

With a virtual headset on SteamVR 2.19.4 (2026-11-23), the VR View stayed black because the null driver supplied no mirror. On SteamVR 2.19.6 (2026-12-01, same Windows PC), the VR View showed the scene and SteamVR's dashboard. This time `view save` exited with code 0. With either version, `view save --headset` works with the virtual headset and also shows the image the null headset receives.

## Ground rules

1. Commands are read-only by default. To make a change, specify an action word or flag.
2. Take snapshots before changing SteamVR settings or the play area. `hmd run` tries to restore them on exit, even after a failure. Manual changes persist until you run the matching command (`hmd off`, `settings restore`, `view close` or `chaperone restore`).
3. `driver register` leaves the virtual controller driver registered after it exits. Pair it with `driver unregister`, and pair `hmd on` with `hmd off`. Check registration with `sergulath driver status`.
   - `driver run`, `hmd on` and `hmd run` refuse an existing registration of the staged path before stopping SteamVR. Only `--with-driver` adds a registration during an HMD switch. A child of `hmd run` without that flag can use `driver run` for a temporary registration. If the child uses `driver register`, it must also arrange for `driver unregister`.
   - `driver run`, `hmd run` and `hmd off` remove only a registration confirmed added by that session. Both run commands attempt recovery even if the restart after registration fails. After a failed `hmd on`, run `hmd off` in the same working folder.
   - An interruption or unknown ownership (including old snapshots) prevents automatic removal. If an old HMD snapshot has no matching registration record and the driver is still registered, `hmd off` restores settings and the play area, leaves SteamVR stopped and returns `4`. Use the same OpenVR registry file for setup and recovery. If driver removal fails, even in a nested `driver run`, HMD recovery leaves SteamVR stopped to avoid reloading the driver. Repeating `hmd off` cannot reuse a spent record. If removal was never confirmed and the driver is still registered, it reports the remaining registration and exits with `4`. Check the path with `driver status` and unregister manually only after confirming the registration is yours.
4. Stop ASTAROT before running `app start --settings-dir DIR --require-isolation` for checks. Verify that ASTAROT uses `DIR` before sending input. Only ASTAROT has been tested. Without `--settings-dir`, a normal launch can use the usual settings. See [declarations and limits](docs/profiles.md).
5. Get the person's consent in the app's own dialog before downloading models or using the microphone.
6. Record the machine, time (including the UTC offset) and software versions for each check. Results from one PC carry no guarantee for other machines.

## Requirements

- Windows 10 or 11, or Linux (x86-64), with SteamVR (CI runs the unit tests on Windows and Linux)
- Python 3.13, 3.14 or 3.15 and [pyopenvr](https://github.com/cmbruns/pyopenvr) for the client tools
- On Windows, `sergulath audio` requires PyAudioWPatch (`pip install .[audio]`). The speech check also needs a virtual audio cable (we used VB-CABLE). On Linux, use `pactl` and `parec` (libpulse) with PulseAudio or PipeWire.
- To press app buttons on Linux, install the AT-SPI bindings for the system Python (python-gobject and at-spi2-core, or python3-gi and gir1.2-atspi-2.0 on Debian). Window capture needs an X display (XWayland on a Wayland desktop) and libX11.
- The virtual controller driver requires a Rust toolchain. It builds its own vtables, so you don't need a C++ compiler. CI builds, tests and stages the driver on Windows and Linux. We've only tested it with SteamVR on Windows.

### Linux

On Linux, you can install SERGULATH with `pip install .` and run every command. The table lists the tools each feature uses.

| Part | Windows | Linux |
|---|---|---|
| Processes and Steam | the system's process snapshot (Tool Help), `taskkill`, the registry | `/proc` and signals; Steam in `~/.steam/steam`, `~/.local/share/Steam` or the Flatpak folder, started with `steam` on `PATH`. SteamVR is quit with SIGTERM to vrmonitor |
| Starting SteamVR | through Steam | through Steam, which has to be running and signed in: SteamVR for Linux runs in the Steam Linux Runtime (sniper) and starts its compositor through Steam's launcher service. Process names inside it are read as on the host (`vrmonitor.exe`, see `core/host.py`) |
| Pressing the app's buttons (`app press`/`type`/`home`, `caption sample`) | UI Automation (Windows PowerShell) | AT-SPI, through the system's Python with `gi` (`SERGULATH_ATSPI_PYTHON` to choose another). The app must not run with `NO_AT_BRIDGE=1`; `app start` takes it out. WebKitGTK shows a `<details>` fold's `<summary>` with no role. It can be pressed only if it has a click handler of its own or `role=button`. WebKitGTK gives a web page's text fields no way to set their text, so `app type` fails in such an app (both measured with WebKitGTK 2.54.5) |
| Window capture (`view open`/`close`/`save`, `caption check --view`) | PrintWindow | Xlib (`libX11`, `XGetImage`): the VR View (SteamVR's Qt has only xcb) and the null driver's window (vrcompositor-launcher.sh sets `SDL_VIDEODRIVER=x11`) are X11 windows, through XWayland on a Wayland desktop. Without `DISPLAY` these say they are not available |
| `audio` | WASAPI loopback (PyAudioWPatch) | `pactl` lists, `parec` records (PulseAudio, or PipeWire with pipewire-pulse): a playback device is a sink, read through its monitor. ASTAROT's virtual microphone route is a sink too ("VRCT Managed TTS Input", `vrct.managed.tts`, from 0.6.x) |
| Virtual controller driver | `bin/win64/driver_sergulath.dll` | `bin/linux64/driver_sergulath.so` (x86-64) or `bin/linuxarm64/driver_sergulath.so` (ARM64). Build it on the PC that runs SteamVR (the runtime uses the host's C library when it is newer); keep the checkout under the home folder, which the runtime shares |
| App profile | `%LOCALAPPDATA%\ASTAROT` | `[app.linux]`: the deb/rpm install `/opt/astarot/astarot`, logs in `$XDG_CONFIG_HOME/astarot/logs`. An AppImage or an unpacked tar.gz is given with `--exe` or `SERGULATH_APP_EXE`. A check's settings folder also holds the Linux data folder (`ASTAROT_DATA_DIR`) |
| `upgrade check` | setup.exe or ZIP; HKCU snapshot | the release's tar.gz unpacked over the older version (`[upgrade.linux]`), its version from build-manifest.json, the main window found through AT-SPI |

On systems other than Windows and Linux, these features report that they're unavailable and exit with code 1. The JSON output includes `"status": "unsupported"` and `unsupported_on`. The `suite` command counts these cases as unsupported and excludes them from the failure count.

On 2026-11-29 we tested on CachyOS with KDE Plasma 6.8.3 on Wayland, SteamVR 2.19.1 beta and Python 3.14.10. We also ran the unit tests on Python 3.11.18.

We built and staged the driver, checked that it exports `HmdDriverFactory` and registered it with `vrpathreg`. Registration left the other entries in `openvrpaths.vrpath` unchanged. `steamvr status` found vrmonitor inside the runtime and read the version from its log. Sending SIGTERM to vrmonitor ended SteamVR's processes.

We tested `audio devices` and `audio check` through PipeWire. A 2-second tone played into a temporary null sink produced 2020 ms of detected sound.

On the Linux build of ASTAROT 0.7.0-beta.2, we tried `app start`, `stop`, `status`, `app press`, `caption sample start`, `stop` and `app home` through AT-SPI. We also tested `upgrade check` with tar.gz packages and used Xlib to list and capture windows under XWayland.

We couldn't test anything that required a running SteamVR instance on that date. Steam wasn't signed in on the test PC. When we launched SteamVR on its own (`bin/vrstartup.sh`), it stopped because the compositor couldn't start without Steam. That left the OpenVR commands (`watch`, `overlay`, `view screenshot`, `chaperone`, `hmd`) untested on Linux. We also couldn't test the driver loaded by vrserver with `controller` and `overlay press` or capture SteamVR's own windows.

On 2026-12-01 we tried again on the same PC with Steam running and signed in. We used SteamVR 2.19.6, KDE Plasma 6.8.3 on Wayland, an NVIDIA GeForce RTX 4080 SUPER with driver 620.73.04 and Python 3.14.10.

That PC has no headset attached. When we started SteamVR on its own, it stopped during startup and `vrstartup.txt` showed `VR_Init error, exiting: Hmd Not Found (108)`. That's why we used the virtual headset for the SteamVR test.

After taking a snapshot, `sergulath hmd on` set `steamvr.forcedDriver` and `driver_null.*` and added the null headset's play area. The vrserver process loaded the null driver as the headset. Its log, `vrserver.txt`, showed `Active HMD set to null.Null Serial Number` and `Found universe 2 in chaperone file`.

The vrcompositor process failed to start with the same error on every attempt. `hmd on` failed with `SteamVR did not start within 90 s (2 attempts)`. The log (`vrcompositor.txt`) showed `CHmdWindowSDL: Using Wayland` and `Tried to find direct display through Wayland: (nil)`. It also reported `CHmdWindowSDL: VR requires direct mode.` and `Failed to start compositor: VRInitError_Compositor_CannotDRMLeaseDisplay`, even though vrcompositor-launcher.sh exports `SDL_VIDEODRIVER=x11`.

`hmd off` restored the settings and `chaperone_info.vrchap` to their state before `hmd on`. The keys and values matched, as did the file contents. The subsequent SteamVR restart stopped at Hmd Not Found (108), and the command exited with code 4. Running `steamvr stop` shut down SteamVR and left no processes behind.

We still haven't measured anything that requires a running compositor on Linux. That includes `watch`, `overlay` (listing and `--save`), `view save`, `view screenshot`, `chaperone show`, `apply` and `restore`. We also haven't tested the driver loaded by vrserver with `controller` and `overlay press` or captured SteamVR's own windows (the status window, the VR View and the virtual headset's window).

## Documentation

- [Write an app profile](docs/profiles.md) · [Starter profile](examples/myapp-profile.toml) and [starter suite](examples/myapp-suite.toml)
- [Set up Steam Frame over SSH](docs/frame-setup.md) · [Troubleshooting](docs/troubleshooting.md)
- [Choose a capture method](#what-the-pc-can-see) · [Read the headset image](docs/checks/headset-view.md)
- [Run the ASTAROT suite](docs/checks/e2e-suite.md) · [Check cleanup and recovery](#ground-rules)
- [Environment variables](#environment-variables) · [Release notes](CHANGELOG.md)

## Why

Checking an overlay app in VR takes someone wearing a headset. Leave a Steam Frame on a desk and it loses tracking. After a few minutes it enters standby and its controllers disconnect. The VR view mirror turns solid black or grey.

SERGULATH brings these checks together so you can repeat them and run them unattended where possible. That keeps each app's repository from accumulating one-off scripts.

SERGULATH's first target app is [ASTAROT](https://github.com/kein5/astarot). Each app's profile lists its overlay keys, log paths and the lines to look for in its logs. Settings isolation and upgrade have ASTAROT-specific limits.

To write a profile for your app, follow [docs/profiles.md](docs/profiles.md) and use the starter template [examples/myapp-profile.toml](examples/myapp-profile.toml). Pass the file path to `--profile`. To check your app the same way every time, copy the starter suite [examples/myapp-suite.toml](examples/myapp-suite.toml) as well.

**Sergulath's Emulation, Recording, Gauging & Unattended-Launch Automation Testing Harness**

## Contributing

We follow ASTAROT's branching conventions. Work on a feature branch and open a pull request into `develop`, the default branch. We merge pull requests with a merge commit and update `main` from `develop` only for releases. Use Conventional Commits for commit messages.

Run the commands below to set up your development environment and run the checks. The unit tests need neither SteamVR nor a headset.

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .                                   # the package under test
python -m unittest discover -s tests -t .       # Python unit tests
cargo test --manifest-path driver/Cargo.toml    # the virtual controller driver (Rust)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the ground rules that apply to changes.

## License

SERGULATH uses the MIT license (see [LICENSE](LICENSE)). The existing BSD-3-Clause licenses for pyopenvr and the OpenVR SDK still apply. See [NOTICE.md](NOTICE.md).

Like ASTAROT's internal code names, the name Sergulath comes from a demon said to serve Astarot ([kein5/astarot#689](https://github.com/kein5/astarot/issues/689)). The *Grimorium Verum* lists Sergulath under Nebiros. The name carries no supernatural meaning.
