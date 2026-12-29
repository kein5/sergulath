# Contributing

Thanks for looking. SERGULATH is developed alongside [ASTAROT](https://github.com/kein5/astarot), but issues and pull requests for other OpenVR overlay apps are welcome.

## Branches and commits

- Work on a feature branch and open a pull request into `develop` (the default branch). Pull requests are merged with a merge commit.
- `main` is updated from `develop` only for releases.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:`, ...).

## Development setup

Install [mise](https://mise.jdx.dev/) and review mise.toml before trusting it. Run the commands below in Bash. No SteamVR, headset or desktop is needed for the unit tests.

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
mise trust
mise install
mise exec -- uv sync --locked --python "$(mise which python)"
mise exec -- uv run --locked python -m unittest discover -s tests -t .
mise exec -- cargo test --manifest-path driver/Cargo.toml --locked
mise run check
```

CI runs the unit tests, distribution installs and driver checks on Windows and Linux
with Python 3.13, 3.14 and 3.15. The default for development is 3.14. To test another
supported version, for example 3.15, run the following command.

```sh
mise exec -- uv run --isolated --locked --python "$(mise exec python@3.15 -- python -c 'import sys; print(sys.executable)')" python -m unittest discover -s tests -t .
```

Activate mise in your shell and run `hk install` once per clone to enable pre-commit checks.
Gitleaks reads the staged diff. The other hooks read working files, so stage any fixes.
Run `mise run check` in a full clone for the same checks as CI. It runs hk on all files
(including actionlint with ShellCheck, ShellCheck on .sh and .bash files and the uv lock check),
scans Git history with Gitleaks and queries OSV for uv.lock and driver/Cargo.lock.
When updating mise.toml, refresh mise.lock for Linux and Windows x64 and keep the hk schema
in hk.pkl aligned. Use releases at least 14 days old.

## Ground rules for changes

These are the project's standing rules (see also "Ground rules" in the README):

1. Read-only by default. A change needs an explicit action word or flag.
2. Snapshot SteamVR settings and the play area before changing them. Pair manual changes with explicit restores. Run wrappers attempt recovery even on failure and report recovery errors separately. Preserve the child exit code unless `--strict-restore` gives recovery failure precedence (4).
3. Manual `driver register` persists until `driver unregister`. Refuse an existing registration before stopping SteamVR for `driver run`, `hmd on` or `hmd run`. Record the path, initial presence, owner and add result. Remove only a confirmed addition by that session, once. Leave interrupted or uncertain registrations for manual review.
4. Never touch an app's own settings; when the tools start an app, they give it a separate settings folder.
5. No model downloads and no microphone use without the person's consent in the app's own dialog.
6. Records state the machine, the time (with the UTC offset) and the versions they were taken with.

App-specific facts belong in a profile, not in the commands: see [docs/profiles.md](docs/profiles.md).

## Reporting a problem

Open an issue with the issue template. Include the command you ran, its exit code, the `--format json` output if you can share it, and your OS, SteamVR version and headset.
