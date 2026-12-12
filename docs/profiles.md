# App profiles

A **profile** is a TOML file describing one app, including its process name, install path, overlay keys and button names.

One profile is bundled: `astarot` (for [ASTAROT](https://github.com/kein5/astarot)), in `sergulath/profiles/astarot.toml`. It is also the most complete worked example of the schema below.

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

With `watch --profile`, each sample reads the current `[overlays]` keys in profile order. Repeat `--overlay KEY` to limit the reads to matching keys. More keys add work to each sample, and the interval starts after those reads. Without a profile, only explicitly named overlays are read.

An empty selection exits with 1 before sampling. A selected overlay that SteamVR cannot find still gets a record (`found: false` in JSON). The CSV contains device rows only. Point `--csv` at a different file from the profile. If both refer to the same file, `watch` exits with 2 to protect the profile.

A `--profile` value that names an existing file is read as that file; anything else is looked up as a bundled profile name. `sergulath profiles` lists only the bundled profiles. Use the spelling shown there (for example `astarot`). A case variant such as `ASTAROT` only works if the bundled resource store resolves it.

## Check a profile before use

`profiles check` applies the current OS overrides and checks one command offline, without starting SteamVR or the app.

```sh
sergulath profiles check --profile ./myapp.toml --for overlay
sergulath profiles check --profile astarot --for app-status --format json
sergulath profiles check --profile ./myapp.toml --for caption-sample --lang en --line one
```

- `overlay` checks for at least one key and string description in `[overlays]` for the default listing.
- `app-status` checks `app.process` and, unless `SERGULATH_APP_EXE` overrides it, `app.exe`.
- `caption-sample` checks `app.process`, `app.main_window_title` and the selected language's labels for both start and stop. Defaults are `--lang ja --line one`. Only the selected tab (`tab_one` or `tab_multi`) is required. Stop needs `back`, while `close_settings` is optional. You can omit `[captions]`. If the main window is hidden, bringing it back requires `SERGULATH_APP_EXE` on start and either that variable or `app.exe` on stop.

Output includes the OS, field paths, missing or invalid values (including type errors) and totals. Exit codes are 0 for a match, 1 for unmet requirements, 2 for an unknown selection or malformed TOML and 4 for a read failure. This cannot verify actual UI names, executable existence or settings isolation.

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
| `process` | string | `app`, `soak`, `upgrade`, `caption sample` | Current process name. |
| `legacy_process` | list of string | the same | Older process names (after a rename). |
| `exe` | string | `app status`, `app start`, `app press`, `app type`, `app home`, `caption sample stop`, `upgrade` | Install path of the executable. |
| `legacy_exe` | list of string | the same | Older install paths, tried in order when `exe` does not exist. |
| `main_window_title` | string | `app press`, `app type`, `app home`, `caption sample` | The main window's title. |
| `log` | string | `logs` | The app's log file. |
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
| `[overlay_pixels]` | `overlay --save` | `bgra = ["KEY", ...]`: overlays whose pixels SteamVR hands back as BGRA. Overlays the app sets as raw pixels are RGBA and need no entry. |
| `[laser]` | `overlay press` | `pitch_up_deg`: how far the app's laser tilts up from the controller's tip, in degrees. |
| `[buttons.<KEY>]` | `overlay press --button` | Button name = `[u, v]`, the spot on that overlay in 0..1 from the left and the top. |
| `[upgrade]` | `upgrade` | Update channels and package facts. **ASTAROT only in practice**: the implementation assumes ASTAROT's packaging (see below). |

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

- `sergulath upgrade` reads `[upgrade]` (`repository`, `package_asset`, `legacy_package_assets`, `installer_asset`, `stable_manifest`, `beta_manifest`, `models_dir`, `registry_keys`, `base_version`, `sentinel_settings`), but the check itself mirrors ASTAROT's NSIS installer staging (`.upd/new`, `.upd/old`), reads the Linux version from `build-manifest.json`, and falls back to ASTAROT defaults (`kein5/astarot`, `ASTAROT.zip`, base version `0.6.0`) when the profile omits them. Treat `upgrade` as an ASTAROT command.

Everything else — `overlay`, `watch`, `view`, `steamvr`, `settings`, `chaperone`, `driver`, `controller`, `hmd`, `asr`, `tts`, `audio` — either needs no profile at all or reads only the sections above.
