---
name: sergulath-release
description: Prepare, verify and publish a SERGULATH source release from develop through main on GitHub.
---

# Release SERGULATH

## Prepare on develop

1. Confirm the requested version, release scope and hardware evidence with the maintainer.
   Read CONTRIBUTING.md, both roadmaps and the previous GitHub release. Verify the remote
   is kein5/sergulath. Fetch branches and tags, start with a clean tree and branch from
   origin/develop. Stop if the proposed tag or release exists.
2. Find the old version with `git grep -nF "$old"`. Update pyproject.toml,
   sergulath/__init__.py and driver/Cargo.toml. Run `mise exec -- uv lock` and
   `mise exec -- cargo check --manifest-path driver/Cargo.toml`. Inspect uv.lock and
   driver/Cargo.lock for unrelated changes. Keep historical records and test fixtures intact.
3. Date the entry in CHANGELOG.md. Update README.md, docs/README.ja.md, docs/images/release.svg
   and both roadmaps. Review the diff since the last tag and write release notes covering
   changes, upgrade steps, limitations and links to relevant docs/checks records.
   Verify the hardware criteria in docs/roadmap.md before claiming support.

## Verify and promote

Follow the setup in CONTRIBUTING.md. Run these commands in a full clone with mise activated.

```sh
mise run check
for minor in 3.13 3.14 3.15; do
  interpreter=$(mise exec "python@$minor" -- python -c 'import sys; print(sys.executable)') || exit 1
  uv run --isolated --locked --python "$interpreter" python -m unittest discover -s tests -t . || exit 1
done
uv run --locked sergulath --version
uv build
cargo test --manifest-path driver/Cargo.toml --locked
cargo deny --manifest-path driver/Cargo.toml --locked --config deny.toml check
git diff --check
```

Compare the CLI and distribution versions with the intended version. Open a PR into develop.
Require passing commit conventions, repository checks, cargo-deny and all six OS and Python combinations including
the independent wheel and sdist installs, profile checks and driver staging. Record real
headset checks separately. After review and merge, open the release PR from develop to main.
Review its complete diff and repeat the checks. Merge with a merge commit only when approved.
Fetch origin and confirm the tested develop SHA is a parent of the release merge and the
two trees match. Wait for the main checks on that exact merge SHA.

## Publish only with explicit authorization

Set `version` to the bare version, `sha` to the verified main merge SHA and `notes` to
the reviewed notes file. Check remote tags and GitHub releases again. Keep the source-only
policy unless the maintainer explicitly changes it. Do not upload builds or publish to PyPI.

```sh
set -eu
tag="v$version"
test "$(git rev-parse origin/main)" = "$sha"
git tag -a "$tag" "$sha" -m "SERGULATH $version"
git push origin "refs/tags/$tag"
gh release create "$tag" --verify-tag --title "SERGULATH $version" --notes-file "$notes"
git ls-remote origin "refs/tags/$tag^{}"
gh release view "$tag" --json tagName,name,body,url,isDraft,isPrerelease,assets
```

Compare the remote peeled SHA, tag, title, notes, links and publication state with the plan.
Download the GitHub source archive into a fresh directory, unpack it, run
`uv run --locked sergulath --version` and `uv run --locked sergulath profiles --format json`
there and compare with the tested checkout. Report the URL, SHA and results. If any step
fails, inspect the remote state before retrying. Never move a published tag.
