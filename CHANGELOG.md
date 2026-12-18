# Changelog

All notable changes to SERGULATH are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the version in `pyproject.toml`.

## [Unreleased]

## [0.2.0] - Draft

This source-only candidate passed ASTAROT 0.9.0 wrist checks (I1, 6/6) and still needs an attended physical Frame S1 run ([Windows checks](docs/checks/astarot-090.md)).

### Added

- `suite plan` previews selected cases and phase operations offline (#51). `suite run --strict-cleanup` returns 4 if reset or teardown fails, even when a case fails too (#53).
- `profiles check` validates the parts of a profile needed by a command without starting SteamVR (#52).
- `watch --profile` samples an app's current overlays in profile order (#59). `watch summary` finds intervals of invalid headset poses in saved JSON Lines without connecting to SteamVR (#57).
- The ASTAROT virtual suite checks that controller input reaches apps and that a wrist press opens the VR panel and a second press closes it (E16, #55). `overlay press` can check the ray against button bounds and verify a visibility transition after release. Bundled `ASTAROT3` coordinates and bounds now target ASTAROT 0.9.0 (two-button launcher, [0.9.0 check record](docs/checks/astarot-090.md)).
- App profiles can declare how to isolate settings (#58). `app start --require-isolation` rejects missing support. The virtual suite also verifies fresh ASTAROT startup and core logs before switching headsets.
- Linux ARM64 driver builds use `bin/linuxarm64` and look for the matching `vrpathreg`. Linux can fall back to the system OpenVR library if the bundled library fails to load (#47, #49).
- `controller dashboard close --require-input` checks that the dashboard closes and apps regain input within three seconds (#66).
- `sleep status`, `sleep run` and `sleep wait` for timed SteamVR power trials, verified restoration and read-only HMD tracking observations (#54).

### Changed

- `driver run`, `hmd on` and `hmd run` check for an existing registration of the staged driver before stopping SteamVR (#67). Cleanup removes only a registration the session confirmed it added.

- `settings set` now exits 2 before stopping SteamVR or writing settings if a key is invalid or lacks `=`. Use `section.name=` to set an empty string.

- `hmd on` and `hmd run` now exit 2 before stopping SteamVR if the `--window` width or height is zero or negative. X and Y can still be negative.

- `app press` now exits 2 before opening the window if `--timeout` is negative or non-finite. Use `--timeout 0` to look for each control once.

- `overlay press --distance` now requires a finite, positive distance in metres. Invalid values exit 2 before connecting to SteamVR.

- `steamvr wait` now exits 2 for a negative or non-finite `--timeout`. A timeout of zero still exits 1 immediately.

- `frame overlays` now exits 3 for headset OpenVR initialization errors and 4 for interface errors. Exit 1 still means no overlay was found. Custom suite steps that matched these errors with `unsupported_when` now fail by default. See [troubleshooting](docs/troubleshooting.md#frame-overlays-cannot-reach-the-headset).

- `suite run` now exits 2 before setup if `--record` receives an empty directory name.

- `steamvr start` now exits 2 before launching SteamVR when `--timeout` is negative or non-finite. Zero remains valid.

- Dropping a pending non-sleep reservation with `lock release --force` now requires `--lease-id ID` from `lock status`. A running command with a verified identity cannot be released. Sleep reservations remain until recovery succeeds.

### Fixed

- SteamVR log timestamps with English month names parse independently of the PC locale, including fractional seconds on Linux (#49).
- Suite validation catches malformed case tables and command arguments before setup. Duplicate JSON fields and nonstandard numeric constants in step output can no longer satisfy assertions (#217, #218, #226).
- `watch summary` rejects duplicate fields and invalid device, overlay and Frame records before counting samples (#227–235).

- `overlay press` now normalizes OpenVR `ComputeOverlayIntersection` `vUVs` through `getOverlayTextureBounds` into overlay-local top-left `(u, v)` coordinates so `button_bounds` guards work on cropped shared-texture overlays.
- `overlay press --button ""` now lists the available buttons and exits 2 when the profile has no empty button name. Previously it reported a `TypeError` and exited 4.

- `controller pose` now exits 2 before connecting to SteamVR if any `--position` coordinate is non-finite.

- `tts serve --wav ""` now exits 2 before starting the server. Omit `--wav` to serve a tone.

- `audio check` now exits 2 before looking up the device if `--save` has an empty path. Omit `--save` to check audio without writing a WAV file.

- `overlay press` now exits 2 before connecting to SteamVR if `--hold` or `--hover` is invalid. Both durations must be finite. Use a positive hold time and a hover time of zero or more.
- `overlay press --at U V` now exits 2 before connecting to SteamVR if either coordinate falls outside 0 to 1 inclusive or is not finite.

- `controller pose --show` now exits 2 if you supply `--look-at` or `--rotation`. Use `--position` to set the orientation yourself.
- `controller pose --show ""` now exits 2 before connecting to SteamVR and asks for a non-empty overlay key.

- `app press --prefix` now exits 2 before opening the window if any name is empty. An empty prefix could match the first control.

- `watch summary --input ""` now exits 2 and asks for a non-empty path. Previously it tried to open the current directory and exited 4.

- `controller button --state click` now exits 2 when `--hold` is negative or not finite, and sends nothing to the driver. Before, it pressed and released the button, then exited 4.

- `audio check --device ""` now exits 2 before looking up devices. Previously the empty name matched every device, so the command could listen to one you did not name.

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
