# Changelog

All notable changes to SERGULATH are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the version in `pyproject.toml`.

## [Unreleased]

## [0.1.0] - 2026-12-01

First version number assigned to the tools as they stand at the end of stage 2. No packaged release was published for 0.1.0; install from a clone (see the README's "Use" section).

### Added

- Read-only core commands: `watch`, `overlay` (with `--placement` and pixel saving), `profiles`, `logs`, `steamvr status`, `settings`, `view save` / `screenshot`, `caption sample` / `caption check`, and `frame overlays` for a standalone headset's own system overlays over SSH.
- SteamVR control through Steam: `steamvr start` / `wait` / `stop`, `view open` / `close`, and `chaperone show` / `apply` / `restore`, each with a snapshot and a restore.
- A virtual controller driver (Rust, Windows DLL and Linux shared library) with `driver`, `controller`, `overlay press`, and a virtual headset (`hmd`) for checks nobody wears.
- Stand-in servers and audio checks: `asr serve`, `tts serve`, `audio devices` / `check`.
- An end-to-end suite runner (`suite list` / `run`), a long-running `soak` check, an ASTAROT-only `upgrade` check, `app` control, and a per-PC `lock` for commands that change SteamVR.
- Linux support for the command line (AT-SPI for app buttons, Xlib window capture, PipeWire/PulseAudio for audio), measured on CachyOS on 2026-11-29; running against a live SteamVR on Linux is not yet measured.
