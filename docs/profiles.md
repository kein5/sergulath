# App profiles

A **profile** is a TOML file describing one app, including its process name, install path, overlay keys and button names.

The bundled profiles are `astarot` (the default and full example) and `trimasel` (Windows observation). The latter uses the [six OpenVR keys](https://github.com/kein5/trimasel/blob/4322ec4a3cc774dfffe96cee2e8f038a049d64ad/crates/trimasel-overlay/src/app.rs) and the process name `trimasel.exe` from source. Hardware verification is pending.

Check the keys offline with `sergulath profiles check --profile trimasel --for overlay`. With SteamVR and TRIMASEL running, use `sergulath overlay --profile trimasel --placement`. The profile has no measured buttons or install path. For `app status`, set `SERGULATH_APP_EXE` to the executable.

## Using your own profile

Copy the starter template and fill it in:

```sh
cp examples/myapp-profile.toml ./myapp.toml
# edit ./myapp.toml: replace the MYAPP / myapp placeholders
```

Then pass the **file path** wherever a command takes `--profile`:

```sh
sergulath overlay --profile ./myapp.toml            # the app's overlays: found, shown, alpha
sergulath overlay --profile ./myapp.toml --save records/overlays
sergulath app --profile ./myapp.toml status
sergulath watch --profile ./myapp.toml --count 10 --interval 1
sergulath watch --profile ./myapp.toml --overlay MYAPP0 --count 10 --interval 1
```

Every `app` action accepts `--profile` before or after the action name. For example, `app status --profile ./myapp.toml` selects the same app as `app --profile ./myapp.toml status`.

With `watch --profile`, each sample reads the current `[overlays]` keys in profile order. Repeat `--overlay KEY` to limit the reads to matching keys; a key that the profile lacks is named on stderr and not read. More keys add work to each sample, and the interval starts after those reads. Without a profile, only explicitly named overlays are read.

An empty selection exits with 1 before sampling. A selected overlay that SteamVR cannot find still gets a record (`found: false` in JSON). The CSV contains device rows only. Point `--csv` at a different file from the profile. If both refer to the same file, `watch` and `soak` exit with 2 to protect the profile.

A `--profile` value that names an existing file is read as that file; anything else is looked up as a bundled profile name. The exception is a program with the name of a bundled profile, such as the executable `astarot` in the folder of an unpacked Linux ASTAROT: there, `astarot` still means the bundled profile. `sergulath profiles` lists only the bundled profiles. Use the spelling shown there (for example `astarot`). A case variant such as `ASTAROT` only works if the bundled resource store resolves it.

If the value matches neither, or the file is not valid TOML in UTF-8, a command that uses the profile names it, says what is wrong and exits with 2 before it connects to SteamVR or starts, stops or presses anything.

## Check a profile before use

`profiles check` applies the current OS overrides and checks one command offline, without starting SteamVR or the app.

```sh
sergulath profiles check --profile ./myapp.toml --for overlay
sergulath profiles check --profile ./myapp.toml --for overlay-press
sergulath profiles check --profile ./myapp.toml --for app-process
sergulath profiles check --profile astarot --for app-status --format json
sergulath profiles check --profile ./myapp.toml --for app-window
sergulath profiles check --profile ./myapp.toml --for app-home --lang en
sergulath profiles check --profile ./myapp.toml --for logs
sergulath profiles check --profile ./myapp.toml --for caption-sample --lang en --line one
sergulath profiles check --profile ./myapp.toml --for upgrade
```

- `overlay` requires at least one entry in `[overlays]`. In both that table and the optional `[legacy_overlays]`, keys must be nonblank and free of NUL characters. Descriptions must be nonblank strings. If present, `overlay_pixels.bgra` must be a list of strings. `overlay` and `caption check --save` check the fields they use and exit with 2 on invalid input before connecting to SteamVR.
- `overlay-press` checks the fields behind `overlay press --button`. Overlay keys in `buttons`, `button_bounds` and `holders` must be nonblank and contain no NUL. Button names cannot contain NUL because the command line cannot pass it to `--button`. It needs at least one button, every point as `[u, v]` from 0 to 1, and every rectangle around the point of the same name. A rectangle without a matching button shows up as a missing button, because the press would ignore it. If present, `laser.pitch_up_deg` must be a finite number and each `[holders]` value must be `left` or `right`. `overlay press --at` needs no buttons. `overlay press` applies the same rules to the overlay and button you name, and exits with 2 before it moves the hand if a value is invalid.
- `logs` checks the profile for `logs --source app`. It requires a nonblank `app.log` string and checks every entry in the optional `app.legacy_log` list, even when the primary log exists. It does not open the logs or check timestamps.
- `app-process` checks `app.process` and any `app.legacy_process` names for `soak` without `--pid` and for `app stop`. It needs no executable path and does not inspect or stop running processes.
- `app-status` checks `app.process` and, unless `SERGULATH_APP_EXE` overrides it, `app.exe`.
- `app-window` checks the process and main window title for `app press` and `app type`, plus any alternate window titles. It needs no caption labels. If the main window is hidden, set `SERGULATH_APP_EXE` or supply `app.exe` to reopen it.
- `app-home` checks the same window settings plus `sample_stop`, `back` and `open_settings` in the selected language (default `ja`). Only set `close_settings` if needed.
- `caption-sample` checks `app.process`, `app.main_window_title` and the selected language's labels for both start and stop. Defaults are `--lang ja --line one`. Only the selected tab (`tab_one` or `tab_multi`) is required. Stop needs `back`, while `close_settings` is optional. You can omit `[captions]`. If the main window is hidden, bringing it back requires `SERGULATH_APP_EXE` on start and either that variable or `app.exe` on stop.
- `upgrade` checks what `upgrade check` and `upgrade channel` read: `app.process`, `app.main_window_title` and every `[upgrade]` key that you give. `models_dir` must be a folder inside the app's folder. `registry_keys` must be keys below `HKEY_CURRENT_USER`, written without that name (`'Software\MyApp'`). Channels are `http(s)` addresses, and `base_version` is a version such as `1.2.0`. ASTAROT's values stand in for the keys you leave out.

`app status`, `app stop`, `app press`, `app type`, `app home`, `soak` without `--pid`, `caption sample` and `upgrade` apply these rules to the fields they read, and exit with 2 before they end, start, press, download or clear anything. Fields they do not read cannot stop them. If the main window is hidden and `app.exe` is missing, the window commands still fail with 4 when they try to show it.

For every `--for` target, a key that is not part of the [schema](#schema) is reported as `unknown`, together with the keys that are known there. Commands ignore such a key, so a misspelled `[overlay_pixels]` or `legacy_process` would otherwise be missing without a word. Names you choose yourself, such as overlays, buttons, window roles and the app's own settings, are not checked. A misspelling inside the other OS's subtable only shows up on that OS.

Output includes the OS, field paths, missing or invalid values (including type errors), unknown keys and totals. Exit codes are 0 for a match, 1 for unmet requirements or unknown keys, 2 for an unknown selection or malformed TOML and 4 for a read failure. This cannot verify actual UI names, executable existence or settings isolation.

### Record the app version behind each measurement

Existing profiles still load. If yours contains button points or rectangles, add a table for each affected overlay.

```toml
[target_versions.MYAPP0]
buttons = "1.2.0"
button_bounds = "1.2.0"
```

Replace `MYAPP0` with the overlay key. Set `buttons` to the app version you measured and `button_bounds` to the version you used to derive the rectangles. For points alone, keep only the `buttons` entry. If the version is unknown, measure again on a known build.

For every `--for` target, `profiles check` requires a nonblank version string for each nonempty measurement table. It reports the field path as `missing` or `invalid` and exits with 1. It does not compare versions with the installed app.

The bundled `ASTAROT3` points and rectangles were [remeasured on ASTAROT 0.9.0](checks/astarot-090.md).

## Verify a press in your own app

Suppose pressing `confirm` on `MYAPP0` reveals an existing hidden panel, `MYAPP1`. Uncomment the button, bounds and target version tables in the starter profile. Replace the keys, point, bounds and measurement versions with your own values.

Check the profile offline, then read both overlays from the running app in SteamVR. Neither command sends input.

```sh
sergulath profiles check --profile ./myapp.toml --for overlay-press
sergulath overlay --profile ./myapp.toml --key MYAPP0 --key MYAPP1 --require-all-found --format json
```

With `--require-all-found`, a missing key gives exit 1 even if other keys were found. Hidden overlays count as found. The command still prints every record. Without this option, one match suffices.

Use `--require-all-visible` instead when every selected overlay must be shown. A missing or hidden overlay gives exit 1. This checks the OpenVR visibility flag only, without testing opacity or pixels.

After closing a panel, run `sergulath overlay --profile ./myapp.toml --key MYAPP1 --require-all-hidden`. Repeat `--key` to check several panels. Every key must still exist and be hidden. A missing or visible panel gives exit 1.

Check that both records have `found: true` and only `MYAPP0` is visible. The next step needs the virtual controller driver. Even with `--dry-run`, it connects and moves a virtual hand. It leaves the trigger alone.

```sh
sergulath overlay press --profile ./myapp.toml --overlay MYAPP0 --button confirm --dry-run --format json
```

A `hit` on the overlay can miss the button. Check `on_target` in the JSON output. It uses the unrounded coordinates and the same bounds as the trigger check. During a dry run, exit 0 still means the laser hit the overlay, even if `on_target` is false.

Add `--require-on-target` to the dry run above to get exit 1 when the laser misses the requested spot. Without `--dry-run`, this option gives exit 2 before the controller moves.

For repeated checks, copy [the aiming suite](../examples/myapp-aim-suite.toml) and replace `MYAPP0` and `confirm`. From the folder with `myapp.toml`, run `sergulath suite plan --cases myapp-aim-suite.toml --require-profile`. Planning sends no input. Replacing `plan` with `run` checks the profile, driver registration and response, and overlay visibility. If all checks pass, it moves the virtual hand without pulling the trigger.

The following command pulls the trigger. Run it only where you intend to operate the app.

```sh
sergulath overlay press --profile ./myapp.toml --overlay MYAPP0 --button confirm --expect-visible MYAPP1 --format json
```

Success means exit 0 with `before_visible: false` and `after_visible: true`. The same panel must become visible within three seconds of trigger release. Read the state again before retrying a failed check.

## Write a suite for your app

`suite` runs the same checks in the same order and sums them up. Start from the starter suite, which goes with the starter profile:

```sh
cp examples/myapp-suite.toml ./myapp-suite.toml
# edit ./myapp-suite.toml: replace the MYAPP placeholders
sergulath suite plan --cases ./myapp-suite.toml --require-profile     # what would run, without SteamVR or the app
sergulath suite run --cases ./myapp-suite.toml --require-profile
```

Its cases only read, so start SteamVR and your app first. They look for `./myapp.toml` in the folder where you run `suite`.

Without an explicit `--profile`, `app`, `overlay`, `caption`, `soak` and `upgrade` default to ASTAROT. So does `logs` when it includes the app log (no `--source`, or at least one `--source app`).

With `--require-profile`, name a profile even for `logs --source vrserver` or `logs --source vrcompositor`. The suite checks the arguments of all six commands. When you request only SteamVR logs, `logs` itself never opens the profile.

A setup of `["sergulath", "app", "stop"]` would stop ASTAROT. With `--require-profile`, both `suite plan` and `suite run` reject such omissions before setup (exit 2). This checks the six commands above, including those in hooks and after `--` in supported wrappers. It allows an explicit `--profile astarot`. It does not inspect external scripts or verify that you picked the right profile.

For the format, see [The case file](checks/e2e-suite.md#the-case-file). `suites/astarot-e2e.toml` shows setup and teardown, the virtual headset and buttons pressed on an overlay.

## Check a recording without SteamVR

Run this from the repository root. The three cases use synthetic data in `examples/myapp-watch.jsonl`.

```sh
sergulath suite run --cases examples/myapp-watch-suite.toml
```

All three cases should pass. W-01 checks for a switch from hidden to visible between consecutive samples. W-02 checks visibility in the final sample. W-03 checks that OpenVR found the overlay at every sample, even when hidden.

Change the last `visible` value to `false` in a copy and only W-02 should fail. In a fresh copy, change only the last `sample` from 2 to 3. Only W-03 should fail because sample 2 is missing.

To use your own `watch --format json` recording, replace `--input` and `--overlay-key` in each case in a copy of the suite. None of these checks establishes what caused the change.

## The smallest profile

The default `overlay` listing only needs this table.

```toml
[overlays]
MYAPP0 = "main overlay"
MYAPP1 = "secondary overlay"
```

How to find the facts:

- `process`: the app's process name in the task manager / `ps`. On Linux the name is compared in the Windows spelling (lower case, `.exe` ending added), so `myapp.exe` also matches a Linux process named `myapp`.
- `exe`: where the app is installed. On Windows, `%LOCALAPPDATA%` and other environment variables are expanded; `~` works on both systems. An AppImage or an unpacked build can be given per run with `--exe` or the `SERGULATH_APP_EXE` environment variable instead.
- `main_window_title`: the title of the app's main window.
- `[overlays]`: the keys the app passes to OpenVR when it creates its overlays (`IVROverlay::CreateOverlay`), in the app's order, each with a short description of what it shows. If the app is open source, search its code for the keys. `sergulath overlay --placement` queries only the keys in `[overlays]` (or `[legacy_overlays]` with `--legacy`). Repeat `--key KEY` to supply your own list instead. Neither mode discovers new keys.

## Schema

Top level:

| Key | Type | Used by | Meaning |
|---|---|---|---|
| `name` | string | `profiles` | The app's display name. |

`[app]` — the app itself:

| Key | Type | Required by | Meaning |
|---|---|---|---|
| `process` | string | `app`, `soak` without `--pid`, `upgrade`, `caption sample` | Current process name. |
| `legacy_process` | list of string | the same | Older process names (after a rename). |
| `exe` | string | `app status`, `app start`, `app press`, `app type`, `app home`, `caption sample stop` | Install path of the executable. |
| `legacy_exe` | list of string | the same | Older install paths, tried in order when `exe` does not exist. |
| `main_window_title` | string | `app press`, `app type`, `app home`, `upgrade`, `caption sample` | The main window's title. |
| `log` | string | `logs` | The app's log file. Its lines start with the date, the time and the zone, such as `2026-12-25T10:00:00.123Z`, `2026-12-25 19:00:00 +09:00` or `2026-12-25 10:00:00,123 UTC`. |
| `legacy_log` | list of string | `logs` | Older log paths. |
| `other_windows` | table of strings or lists | `app press`, `app type`, `app home`, `caption sample` | Other top-level windows to search for buttons, by role: `settings = ["Settings", "設定"]` (titles in any UI language). |
| `check_settings` | table | `app start --fresh`, `upgrade` | Settings seeded into the isolated settings folder a check starts the app with, so a check needs no first-run setup. The keys are the app's own setting names. |
| `isolation` | table | `app start` | Settings environment mapping and config format (below). |

Any top-level table may carry a `[<table>.windows]` or `[<table>.linux]` subtable: at load, the running system's values are merged over the table's own and both subtables are dropped. The bundled profile uses `[app.linux]` for the Linux install and log paths.

Optional sections:

| Section | Used by | Contents |
|---|---|---|
| `[overlays]` | `overlay`, `watch --profile` | Overlay key = description, in the app's order. |
| `[legacy_overlays]` | `overlay --legacy` | The same, for an older version's keys. |
| `[captions]` | `caption check` | `one = "KEY"` and `multi = "KEY"`: which overlay shows the one-line and the multi-line caption. |
| `[ui.<lang>]` | `caption sample`, `app home` | The accessible names of the app's buttons in that UI language, exactly as the app shows them: `open_settings`, `page`, `details_prefix` (a name that starts with this), `tab_one`, `tab_multi`, `sample_start`, `sample_stop`, `back`, `close_settings`. Only the names a command actually walks to are needed. |
| `[overlay_pixels]` | `overlay --save`, `caption check --save` | `bgra = ["KEY", ...]`: overlays whose pixels SteamVR hands back as BGRA. Overlays the app sets as raw pixels are RGBA and need no entry. |
| `[laser]` | `overlay press` | `pitch_up_deg`: how far the app's laser tilts up from the controller's tip, in degrees. |
| `[buttons.<KEY>]` | `overlay press --button` | Button name = `[u, v]`, the spot on that overlay in 0..1 from the left and the top. |
| `[button_bounds.<KEY>]` | `overlay press --button` | Optional inner rectangle per button as `[left, top, right, bottom]` in the same UV coordinates. Without one, including `--at`, the tolerance is 0.01 on each axis. |
| `[target_versions.<KEY>]` | `profiles check` | App version strings. Require `buttons` for points and `button_bounds` for rectangles. |
| `[holders]` | `overlay press` | Optional overlay key to virtual hand mapping, e.g. `ASTAROT3 = "left"`. |
| `[upgrade]` | `upgrade` | Update channels and package facts. **ASTAROT only in practice**: the implementation assumes ASTAROT's packaging (see below). |

## Checking the ASTAROT wrist launcher

The bundled `ASTAROT3` coordinates and conservative inner rectangles were remeasured on ASTAROT 0.9.0 (Windows, SteamVR 2.19.7) on 2026-12-19 (`docs/checks/astarot-090.md`).
On ASTAROT 0.9.0, the left-wrist launcher has two buttons (`log` and `recall`) instead of the eight-button 0.6.0-beta.2 layout.
When testing another release, confirm the left wrist attachment, laser pitch, UV convention and mapping before running E16.
It checks the associated ASTAROT2 panel only. It cannot certify other handlers or identify a new panel.
Use an exclusive session with no existing driver registration or other controller clients.
During a suite run, independent commands requiring the SteamVR lease are blocked even
from the same folder. Suite children inherit access. Only one controller mutation or overlay
press can run at a time, including within one lease. Even `--dry-run` connects and moves the hand.
Direct UDP senders do not participate in this CLI lock.
If interrupted setup leaves a `.stopping` marker, check the reported cleanup error and
finish stopping SteamVR before starting it again. The marker records an incomplete recovery.

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run --cases suites/astarot-e2e.toml --only E16 --strict-cleanup --record records/suite/E16
```

The virtual phase uses `app start --require-isolation --verify-isolation --fresh`.
It creates a new `run-*` directory under `records/suite/app-vr` and requires a live launch PID,
the ASTAROT startup entry in its private `logs/startup.log` and a nonempty core `logs/process.log`.
These are evidence that the shell and core use the new settings folder. They cannot verify
every individual setting. Missing evidence stops setup before HMD switching or controller input.
The launch record reports `isolation.verified` in JSON and omits log contents. The run directory
is retained for inspection. Use matching CLI versions for HMD setup and teardown. Older
launchers reject the suite's HMD protocol flag before switching SteamVR.
After tracking and dashboard checks it shows the launcher, allows six seconds for the intro,
then checks the measured ray after 0.4 s and again after 1.5 s of hover. Each 0.3 s press
requires an opposite starting state and an OpenVR visibility change within three seconds of
release (`--expect-visible KEY`, then `--expect-hidden KEY`). The panel must start and end hidden.
The deadline starts with the first trigger release attempt, including reply delays.
E16 sets `stop_on_failure = true` to skip later runnable cases if the panel state is uncertain.
The final headset image supplements the state checks. Phase teardown disconnects both hands
(clearing buttons) before restoring the headset. E16 uses no microphone or external messaging.

## Request a separate settings folder

Use a trusted, dedicated directory. For example, copy the bundled ASTAROT profile to `./astarot.toml` and adjust the executable path. Both `app --profile FILE start` and `app start --profile FILE` work. SteamVR is unnecessary.

```sh
sergulath app start --profile ./astarot.toml --exe ./astarot --settings-dir ./checks/settings --require-isolation
```

```toml
[app.isolation]
format = "astarot-json"

[app.isolation.env]
ASTAROT_CONFIG_DIR = "settings"
VRCT_CONFIG_DIR = "settings"
ASTAROT_DATA_DIR = "data"
VRCT_DATA_DIR = "data"
WEBVIEW2_USER_DATA_FOLDER = "webview"
```

Within the optional `[app.isolation]` declaration, the required `[app.isolation.env]` table maps child environment names to destination labels. The only approved mapping so far is the complete set above, including the older VRCT names. `settings` means DIR, `data` means DIR/data and `webview` means DIR/webview. Missing or extra entries, different pairings, literal paths and unknown fields in `[app.isolation]` are invalid.

- With a declaration, `format` defaults to `"env-only"`. This passes variables and rejects `--fresh` and `--set`. Only `"astarot-json"` supports `--fresh`, which replaces DIR/config.json with `[app.check_settings]` plus repeated `--set KEY=VALUE` overrides. Use `--set` with `--fresh`. No other config formats are supported.
- With DIR and no declaration, the legacy ASTAROT mapping and JSON behavior still apply unless you pass `--require-isolation`. Without DIR, no settings overrides are added. `--require-isolation`, `--fresh` and `--set` all require DIR.
- Text and JSON report the method (`profile`, `legacy` or `none`) and variable names only. JSON uses `isolation.method` and `isolation.variables` and omits the former `settings_dir` value.
- Exit 0 means success (including an already running app without DIR), 1 a missing required declaration, 2 invalid arguments or declaration, and 4 a launch failure. Validation precedes directory creation, config writes and launch.

**Only ASTAROT has been tested.** A declaration cannot guarantee that the executable honors the variables. An app that ignores them may still use your normal settings.

## What is still ASTAROT-specific

- `sergulath upgrade` reads `[upgrade]` (`repository`, `package_asset`, `legacy_package_assets`, `stable_manifest`, `beta_manifest`, `models_dir`, `registry_keys`, `base_version`, `sentinel_settings`), but the check itself mirrors ASTAROT's NSIS installer staging (`.upd/new`, `.upd/old`), reads the Linux version from `build-manifest.json`, and falls back to ASTAROT defaults (`kein5/astarot`, `ASTAROT.zip`, base version `0.6.0`) when the profile omits them. Treat `upgrade` as an ASTAROT command.

Everything else — `overlay`, `watch`, `view`, `steamvr`, `settings`, `chaperone`, `driver`, `controller`, `hmd`, `asr`, `tts`, `audio` — either needs no profile at all or reads only the sections above.
