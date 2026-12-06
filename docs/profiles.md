# App profiles

Everything SERGULATH needs to know about one app — its process name, where it is installed, its overlay keys, the names of its buttons — lives in a **profile**: one TOML file per app. The commands stay generic; the profile carries the app-specific facts.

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
sergulath watch --overlay MYAPP0                    # watch takes the overlay key directly (no --profile)
```

A `--profile` value that names an existing file is read as that file; anything else is looked up as a bundled profile name. `sergulath profiles` lists only the bundled profiles.

## The smallest profile

Only `[app]` and `[overlays]` are needed for the read-only `overlay` command:

```toml
name = "My App"

[app]
process = "myapp.exe"
exe = "%LOCALAPPDATA%\\MyApp\\myapp.exe"
main_window_title = "My App"

[overlays]
MYAPP0 = "main overlay"
MYAPP1 = "secondary overlay"
```

How to find the facts:

- `process`: the app's process name in the task manager / `ps`. On Linux the name is compared in the Windows spelling (lower case, `.exe` ending added), so `myapp.exe` also matches a Linux process named `myapp`.
- `exe`: where the app is installed. On Windows, `%LOCALAPPDATA%` and other environment variables are expanded; `~` works on both systems. An AppImage or an unpacked build can be given per run with `--exe` or the `SERGULATH_APP_EXE` environment variable instead.
- `main_window_title`: the title of the app's main window.
- `[overlays]`: the keys the app passes to OpenVR when it creates its overlays (`IVROverlay::CreateOverlay`), in the app's order, each with a short description of what it shows. If the app is open source, search its code for the keys; otherwise list overlays while the app runs and match them by size and position (`sergulath overlay --placement`).

## Schema

Top level:

| Key | Type | Used by | Meaning |
|---|---|---|---|
| `name` | string | `profiles` | The app's display name. |

`[app]` — the app itself:

| Key | Type | Required by | Meaning |
|---|---|---|---|
| `process` | string | `app`, `soak`, `upgrade`, `caption` | Current process name. |
| `legacy_process` | list of string | the same | Older process names (after a rename). |
| `exe` | string | `app start`, `caption`, `upgrade` | Install path of the executable. |
| `legacy_exe` | list of string | the same | Older install paths, tried in order when `exe` does not exist. |
| `main_window_title` | string | `app`, `caption` | The main window's title. |
| `log` | string | `logs` | The app's log file. |
| `legacy_log` | list of string | `logs` | Older log paths. |
| `other_windows` | table of lists | `app press`, `caption` | Other top-level windows to search for buttons, by role: `settings = ["Settings", "設定"]` (titles in any UI language). |
| `check_settings` | table | `app start --fresh`, `upgrade` | Settings seeded into the isolated settings folder a check starts the app with, so a check needs no first-run setup. The keys are the app's own setting names. |

Any table may carry a `[<table>.windows]` or `[<table>.linux]` subtable: at load, the running system's values are merged over the table's own and both subtables are dropped. The bundled profile uses `[app.linux]` for the Linux install and log paths.

Optional sections:

| Section | Used by | Contents |
|---|---|---|
| `[overlays]` | `overlay`, `soak`, `suite` | Overlay key = description, in the app's order. |
| `[legacy_overlays]` | `overlay --legacy` | The same, for an older version's keys. |
| `[captions]` | `caption` | `one = "KEY"` and `multi = "KEY"`: which overlay shows the one-line and the multi-line caption. |
| `[ui.<lang>]` | `caption sample`, `app press` | The accessible names of the app's buttons in that UI language, exactly as the app shows them: `open_settings`, `page`, `details_prefix` (a name that starts with this), `tab_one`, `tab_multi`, `sample_start`, `sample_stop`, `back`, `close_settings`. Only the names a command actually walks to are needed. |
| `[overlay_pixels]` | `overlay --save` | `bgra = ["KEY", ...]`: overlays whose pixels SteamVR hands back as BGRA. Overlays the app sets as raw pixels are RGBA and need no entry. |
| `[laser]` | `overlay press` | `pitch_up_deg`: how far the app's laser tilts up from the controller's tip, in degrees. |
| `[buttons.<KEY>]` | `overlay press --button` | Button name = `[u, v]`, the spot on that overlay in 0..1 from the left and the top. |
| `[upgrade]` | `upgrade` | Update channels and package facts. **ASTAROT only in practice**: the implementation assumes ASTAROT's packaging (see below). |

## What is still ASTAROT-specific

Two parts assume ASTAROT today, whatever the profile says:

- `sergulath upgrade` reads `[upgrade]` (`repository`, `package_asset`, `legacy_package_assets`, `installer_asset`, `stable_manifest`, `beta_manifest`, `models_dir`, `registry_keys`, `base_version`, `sentinel_settings`), but the check itself mirrors ASTAROT's NSIS installer staging (`.upd/new`, `.upd/old`), reads the Linux version from `build-manifest.json`, and falls back to ASTAROT defaults (`kein5/astarot`, `ASTAROT.zip`, base version `0.6.0`) when the profile omits them. Treat `upgrade` as an ASTAROT command.
- `app start --settings-dir` gives the app an isolated settings folder through ASTAROT's own environment variables (`ASTAROT_CONFIG_DIR`, `ASTAROT_DATA_DIR`, and the older `VRCT_*` spellings, plus `WEBVIEW2_USER_DATA_FOLDER`). For another app those variables do nothing unless the app reads them, so the started app would use its normal settings — the ground rule "never touch an app's own settings" is only guaranteed for ASTAROT.

Everything else — `overlay`, `watch`, `view`, `steamvr`, `settings`, `chaperone`, `driver`, `controller`, `hmd`, `asr`, `tts`, `audio` — either needs no profile at all or reads only the sections above.
