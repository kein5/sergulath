# Contributing

Thanks for looking. SERGULATH is developed alongside [ASTAROT](https://github.com/kein5/astarot), but issues and pull requests for other OpenVR overlay apps are welcome.

## Branches and commits

- Work on a feature branch and open a pull request into `develop` (the default branch). Pull requests are merged with a merge commit.
- `main` is updated from `develop` only for releases.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:`, ...).

## Development setup

No SteamVR, headset or desktop is needed for the unit tests.

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .                                   # Python 3.11 or later
python -m unittest discover -s tests -t .       # Python unit tests
cargo test --manifest-path driver/Cargo.toml    # virtual controller driver (Rust toolchain)
```

CI runs the Python unit tests and a package install on Windows and Linux for every pull request.

## Ground rules for changes

These are the project's standing rules (see also "Ground rules" in the README):

1. Read-only by default. A change needs an explicit action word or flag.
2. Snapshot before changing any SteamVR setting, play area or registration, and restore on exit, including after a failure.
3. A virtual driver is registered only for the duration of a check.
4. Never touch an app's own settings; when the tools start an app, they give it a separate settings folder.
5. No model downloads and no microphone use without the person's consent in the app's own dialog.
6. Records state the machine, the time (with the UTC offset) and the versions they were taken with.

App-specific facts belong in a profile, not in the commands: see [docs/profiles.md](docs/profiles.md).

## Reporting a problem

Open an issue with the issue template. Include the command you ran, its exit code, the `--format json` output if you can share it, and your OS, SteamVR version and headset.
