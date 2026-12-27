# Diagnosing an interrupted SteamVR session

Design for 0.4.0, decision set 403, question 7 (2026-12-19). The read-only command
`sergulath lock diagnose` explains what remains and where the owner can undo it.
It never performs recovery. The commands in the recovery tables already exist
on develop at `25b72f7`.

## Implemented so far

`lock diagnose` reads the lease, classifies its recorded processes and looks for
the snapshots its holds name. It also lists pending snapshots without a hold in
the current folder and the folders of those holds (`roots`). It gives one next
step and exits as described below. `limits` in its output lists what it does not
check yet: the virtual headset's own play area, driver registrations without a
receipt and temporary files. A held change older than a snapshot without a hold
gives review. If the held change is newer, its undo command stays and the status
is blocked, because newest first is the right order. A sleep trial points to
`sergulath sleep status` instead of a restore command.

A hold is written before its snapshot is saved, and the change comes after that.
If only the temporary file of the snapshot is there, the state is `not_started`
and there is nothing to undo.

Each changed setting is compared with the settings now, and `keys` maps its name
to `before`, `after`, `both` or `neither`. It is null when they cannot be
compared. The comparison does not change the status yet. SteamVR rewrites its
settings file while it runs, and nobody has recorded what it does to these
values, so a mismatch alone cannot prove a later change. For `chaperone apply`
the whole file is compared the way `chaperone restore` does it, without time
stamps. Its snapshot does not keep what was set, so `keys` maps the file name to
`before` or `differs`.

A snapshot that the undo command could not read gives review without a command.
That includes the play area snapshot that `hmd off` needs.

If `hmd off` stopped with the settings back but not the virtual headset's play
area, the state of its hold is `partly_restored` and `sergulath hmd off` is the
next step. The next command in that folder drops such a hold. The play area
snapshot is then one without a hold and gives review, and the text says that
`sergulath hmd off` takes the area out. It leaves that out while a `chaperone apply`
is pending. That one must be undone first, because its snapshot can contain the
virtual play area.

Every registration receipt in the state directory is read, and the ones whose
driver is still registered are reported with `receipt`, `driver` and `owner`. A
receipt handed over to a pending `hmd on` keeps `sergulath hmd off` as the next
step. Any other gives review without a command and points to
`sergulath driver status`, because an undo that starts SteamVR would load the
driver. A receipt for another OpenVR registry cannot be checked and is skipped.
A driver that `driver register` added is not reported.

`steamvr_running` says whether SteamVR's server is in the list of processes, or
is null when that cannot be read. It does not change the status. The text names
`sergulath steamvr start` only when nothing must be undone or checked first,
because SteamVR may have been stopped on purpose.

### Read the current JSON output

Run `sergulath lock diagnose --format json` in the inspecting folder. It writes
one JSON object on one line. This excerpt shows the fields needed to interpret
a pending VR View change in another folder. The path is illustrative and the
example is indented for readability.

```json
{
  "status": "blocked",
  "exit": 1,
  "mine": false,
  "pids": [],
  "steamvr_running": true,
  "findings": [
    {
      "kind": "view",
      "state": "pending",
      "keys": {"steamvr.showMirrorView": "after"},
      "reason": null
    }
  ],
  "next": {
    "actor": "owner",
    "reason": "pending_change",
    "folder": "D:\\work\\comparison-video-vr",
    "check": "sergulath lock diagnose",
    "command": "sergulath view close",
    "effect": "starts_or_restarts_steamvr"
  }
}
```

Here the server is running and no recorded process holds the lease, but the
mirror setting still matches the value applied by the other session. Read
`keys` as a mapping from setting names to comparisons. A null `keys` means
the comparison was unavailable.

Stop the inspecting job. Give the owner the folder and the check in `next`.
The owner should recheck there and coordinate exclusive access before closing
the view. Closing it can restart SteamVR. Never execute `next.command` blindly,
and never interpret a missing command as permission to release a lease.

The remaining sections describe the design. The proposed JSON below includes
fields the CLI does not emit, including a separate `comparison` and `target`
on findings, `owner` on snapshots and `reason` on process entries.

## What the next operator sees

A week after the [December 12 VR View session](checks/astarot-090.md),
another checkout could see zero running holders and an empty local settings
directory while the mirror snapshot still reserved SteamVR. Stop the new job.
Give the original operator the folder and the inverse operation together.

Example text from the second checkout, assuming the referenced files validate.
The drive, parent directories, filename, last command and key comparison are
illustrative. The text example abbreviates the timestamp. Preserve full timestamps when known.

> **Blocked · pending VR View restore · exit 1**<br>
> Checking D:\work\acceptance · owner D:\work\comparison-video-vr (another folder)<br>
> Last command view open · hold since 2026-12-12 · running PIDs none · unverified PIDs none<br>
> Local pending settings 0 · owner pending settings 1<br>
> D:\work\comparison-video-vr\records\settings\20261212T120000-view.json<br>
> steamvr.showMirrorView matches the applied value. The reservation remains.<br>
> Original operator only, in D:\work\comparison-video-vr, with the original environment.<br>
> Recheck there with `sergulath lock diagnose`. Once exclusive access is coordinated,<br>
> `sergulath view close` restores the mirror setting and starts SteamVR even if stopped.<br>
> Check the key against the saved original and repeat diagnosis from both folders.

No PID means no observed running lease holder. It says nothing about SteamVR,
the operator's intent or the lifetime of a change. The mirror window need
not still exist. Never close it from the inspecting checkout.

## CLI contract

This section describes the proposed contract.

Add a sibling to `lock status`. Keep status, its filtered lease, `lease_id`,
exit codes and release protocol unchanged. A new command can report an orphan
with no effective lease and can decline to classify a damaged file. Keep it
outside [LOCKED](../sergulath/cli.py). Accept only `--format text` (default)
or `--format json`. No prompts, cleanup flags, callbacks or interactive actions.

Follow [output.py](../sergulath/output.py). Send data to stdout and diagnostics
to stderr. Use one JSON Lines object for the entire observation so a consumer
cannot mistake the first finding for the final decision. The following proposal uses the same illustrative paths. For automation, use
[the current output](#read-the-current-json-output) above.

```json
{"status":"blocked","exit":1,"cwd":"D:/work/acceptance","state_dir":"D:/state","lease_file":"D:/state/steamvr-lease.json","owner":"D:/work/comparison-video-vr","mine":false,"command":"view open","since":"2026-12-12T12:00:00+0900","pids":[],"roots":["D:/work/acceptance","D:/work/comparison-video-vr"],"findings":[{"kind":"view","state":"pending","owner":"D:/work/comparison-video-vr","folder":"D:/work/comparison-video-vr","snapshot":"D:/work/comparison-video-vr/records/settings/20261212T120000-view.json","since":"2026-12-12T12:00:00+0900","target":"D:/config/steamvr.vrsettings","keys":["steamvr.showMirrorView"],"comparison":"after","reason":"foreign_hold"}],"next":{"actor":"owner","folder":"D:/work/comparison-video-vr","check":"sergulath lock diagnose","command":"sergulath view close","effect":"starts_or_restarts_steamvr"},"limits":["other_roots_unsearched","runtime_not_probed"]}
```

Keep these fields across results. Use null for unknown scalars, including
`mine` without an owner, and for unavailable collections. An empty array means
checked and empty. Each PID entry has `pid`, `state`, `reason` and `roles`.
Each finding carries its own attribution, even when it differs from the lease.
Include the evidence path for non-snapshots, registry and stage for registrations,
and per-key comparisons for mixed results. Preserve all findings, ordered by
kind and canonical path. Give one next step for the whole report. Set
`next.command` to null for wait, review or no action. The text renderer uses
the same decision and prints the reason for withholding a command.

| Exit | Status and meaning |
|---|---|
| 0 | `clear_in_scope` means no outstanding claim or unexplained change found in the listed sources. Always print the limits. This grants no access. |
| 1 | `blocked` for a running command or pending work. `review` for readable but inconclusive evidence, including unverifiable identity, a missing owner or conflicting changes. |
| 2 | Argument error through argparse, before inspection. |
| 3 | Reserved for SteamVR unavailable. Diagnosis never needs a running runtime. |
| 4 | `error` for failed inspection, including malformed records, permission errors or an unstable read after retry. Retain partial findings when possible. Interrupts also exit 4. |

Error takes precedence over review, then blocked, then clear. Any live or
uncertain holder suppresses all changes even if another finding has an obvious
inverse. Wait for the session owner, then take a fresh observation. A previous
report cannot reserve the machine.

## Collect evidence without joining the lease

1. Print the effective [state directory](../sergulath/core/lock.py) and current
   resolved working folder. `SERGULATH_STATE_DIR` wins, then Windows
   `LOCALAPPDATA/sergulath`, otherwise `XDG_STATE_HOME/sergulath` or
   `~/.local/state/sergulath`. This scope can differ by account or override.
   Read raw `steamvr-lease.json` before filtering. Record generation, command
   (last acquisition), lease since and each hold's own label, since and absolute
   snapshot. Decode the tagged `sleep_owner`. Compare against `SERGULATH_OWNER`
   or the normalized resolved cwd. An owner is an identifier, never a username.
2. Inspect cwd and local roots established by canonical hold paths ending in
   the expected `records` layout below. Cross-check the default owner path,
   snapshot parent and any embedded owner. A custom owner may span folders.
   Report the exact identifier and require the original override if confirmed.
   Never use an arbitrary owner string as a path or suggest setting it to
   impersonate another owner. For a missing, moved or ambiguous root, show
   the recorded location and ask the owner to locate the original records and
   environment. Without a hold, inspect a candidate checkout by running diagnosis
   there. Never search other users, drives or every checkout. A lost hold in
   an unknown folder may be invisible.
3. Read the registry chosen by [driver.openvr_paths_file](../sergulath/core/driver.py)
   including `VR_PATHREG_OVERRIDE`. Use its first config directory for
   `steamvr.vrsettings` and `chaperone_info.vrchap`. Compare recorded targets
   to these paths before considering any restore. A missing registry or config
   mapping means review. Distinguish a legitimately absent optional file from
   a missing expected target. Never follow arbitrary targets from a snapshot.
4. Open only regular local files in those layouts, read-only. Reject traversal,
   symlink or reparse redirects, network paths, special files, ambiguous aliases
   and unsafe command arguments. Escape control characters in text. Bound reads,
   reject duplicate JSON fields, non-finite values and invalid shapes. Unknown
   versions or labels require review. Expose key names and comparisons, never
   full settings, boundary geometry, tokens or environment dumps.
5. Sample file identities, contents, directory entries and PID identities twice,
   including the lease generation or a digest for legacy records. Retry the
   entire scan once on change. Never combine generations. No lock acquisition,
   writes, directory creation, marker cleanup or waiting on a guard. Avoid
   `lock.read()` (it accepts any JSON object as a lease) and `live()` (it drops
   missing holds and may open a marker with `r+b` and attempt an exclusive lock).
   Use OS process queries only. Never initialize OpenVR, send UDP, invoke
   vrpathreg, launch children, contact the Frame or start or stop SteamVR.

### Claims and interrupted writes

| Evidence | Interpretation and operator response |
|---|---|
| `pids`, `starts`, `tokens` | Compare Windows creation time or Linux boot ID and start ticks. Matching live identity means wait. A different identity means PID reuse. Confirmed exit or zombie means dead. Denied or inconclusive probes, missing start data on a live PID or contradictory evidence mean unverified. Marker presence cannot prove life. Diagnosis can be more conservative than status. Never signal a process. |
| `suite_id`, `suite_parents`, `hmd_wrapper_pid`, `hmd_wrapper_snapshot`, `registration_pid`, `input_pid` | Show wrapper, parent, suite and child roles against individual PIDs. Check surviving children even if the parent died. Never inherit or reproduce private suite credentials. A dead-only lease has no active process claim. Report review if the last command could have left unverified effects, including input or a restart. |
| `steamvr-lease.json.lock`, `steamvr-settings.lock`, `.guard` appended to the lease filename, `command-<uuid>.lock` | The persistent mutex files (the first two) are normal. A guard directory can indicate an update or an abandoned guard. A legacy guard file can block acquisition even past 30 seconds. Report type and age, recheck after clients finish. Report unmatched command markers as possible crash debris. Never infer permission to delete or release from age. |
| `steamvr-lease.tmp`, `registration-*.tmp`, settings snapshot `*.tmp`, config `steamvr.sergulath-tmp` and `chaperone_info.sergulath-tmp` | Interrupted publication is possible. Compare final files and holds, preserve staging evidence for owner review. Never promote a temporary file. A hold can precede publication. A missing path can also follow a rename or deletion. Look for its exact restored sibling. |
| [Suite](../sergulath/core/suite.py) markers `records/settings/<token>.stopping` and `records/chaperone/<token>.restoring` | The first precedes HMD shutdown when the server was running. Match the token to the HMD filename. The second contains the boundary snapshot path as bytes. Check both pending and renamed files. Neither proves completion. Check `sergulath steamvr status --no-devices` separately. |
| Interrupted start, stop, restart or wrapper | SteamVR may be stopped before a snapshot, starting asynchronously or still running after a failed restart. A renamed snapshot alone cannot prove startup. In the original folder, only after checking the intended prior state and all other findings, use `sergulath steamvr start` if it should be running or `sergulath steamvr stop` if it should be stopped. No inferred default. |

## Decide what the owner can do

Every path below is relative to the originating working folder unless stated
otherwise. Require the same account, state directory, owner, registry and
appropriate CLI installation. Show the full folder and snapshot separately
from the suggested command. Recheck immediately there and coordinate exclusive
access before any change. For `FILE`, print the actual quoted absolute path
only when it can be rendered safely for the operator's shell.

### Settings and play area

Enumerate **all** pending JSON files and holds independently. Match by exact
canonical path, label, target and record shape. Ordinary snapshots lack an
owner field even today. A matching lease can supply attribution. A folder
alone cannot. Except for a verified sleep orphan, treat unclaimed, missing or contradictory records as review,
even when `lock status` says free. Never silently use a nearby backup.

[Settings publication](../sergulath/core/settings.py) stages the snapshot,
reserves the hold, publishes the snapshot and then writes the settings.
For each change compare current with `before` and `after`, preserving JSON
types and the `{"__absent__":true}` sentinel. Report before, after, both,
neither or unavailable. A before match can mean a write never happened or
a restore stopped before rename. It does not spend the hold. Mixed or
divergent values require review. Treat `*.restored.json` as history, checking
relevant siblings for incomplete follow-up. Never replay history by default.

| Evidence and writer | Owner guidance when attributed and consistent |
|---|---|
| [View](../sergulath/commands/view.py) hold `view`, `records/settings/*-view.json`, `steamvr.showMirrorView=true` | `sergulath view close` selects the last pending view file, restores the key, releases the hold and starts SteamVR. Require a unique match. A manually opened window may have no snapshot. |
| [Settings](../sergulath/commands/settings.py) hold `settings <filename>`, ordinary `records/settings/*.json` | `sergulath settings restore --snapshot "FILE"` while stopped. If already running and a restart is agreed, append `--restart`. Check restored keys separately. Ordinary restore can rename before startup. |
| [Sleep](../sergulath/commands/sleep.py) hold `sleep`, `*-sleep.json` | Only `sergulath settings restore --snapshot "FILE" --restart` after all holders exit. Verify embedded `sleep_trial.owner` and canonical snapshot, current settings target and unique power keys. Require a positive finite `power.turnOffScreensTimeout` or `power.pauseCompositorOnStandby=false` or both. With a lost hold, matching embedded ownership and no competing claims, the restore can reserve recovery again. Failure to restart or read back keeps recovery pending. Never suggest another change under this hold. |
| Legacy sleep name in any of the three layouts accepted by `_LEGACY_TRIAL` | Report absent provenance. Require owner confirmation of the trusted original path and power values. The CLI can accept a matching hold or an explicit local original without one. Withhold the command until attribution is established. A suffix alone proves nothing. |
| [HMD](../sergulath/commands/hmd.py) hold `hmd` or `<token>-hmd`, `*-hmd.json` | Inspect `steamvr.forcedDriver`, `driver_null.enable` and `driver_null.windowX`, `windowY`, `windowWidth` and `windowHeight` in the same section. Pair with universe and registration below. `sergulath hmd off` stops SteamVR, restores the latest HMD settings and pending HMD universes, handles registration and starts SteamVR if permitted. A generic settings restore misses the other steps. |
| Virtual configuration without a matching session, or virtual values already in saved keys | Flag forced driver string `null` or `asvr` and enabled null driver independently. Inspect `sergulath settings show steamvr.forcedDriver driver_null.enable`. Recompute virtual-before from changes. Locate the original session and trusted baseline. Never suggest an override or infer ownership from window values. |
| [Universe](../sergulath/core/chaperone.py) `records/chaperone/universe/*-hmd.json`, no separate hold | Check universe 2, `before`, `added`, `file_existed` and the actual entry. An existing area stays. Undo removes an added entry and may remove a newly created empty file. `hmd off` processes **all** pending HMD universes in reverse order, even after settings-only restore. Require attribution for every one. A bare universe 2 is insufficient evidence to remove it. |
| [Chaperone](../sergulath/commands/chaperone.py) hold `chaperone`, `records/chaperone/*.json` | The hold, then a whole-file snapshot with content or absence, state and live export precede the API commit. Area, walls and standing/seated origins can change. After the owner confirms no intervening edits, `sergulath chaperone restore` writes back or deletes the file and restarts. Check `matches_snapshot`. A mismatch exits 1 **after** marking restored. Preserve evidence and stop. |

For multiple changes, list every dependency. Undo a proven inner boundary
change before removing the HMD universe it captured, or whole-file recovery
can recreate the virtual area. If `hmd off` ran first, it notes the pending
whole-file snapshots, and `chaperone restore` leaves the area out of them.

For overlapping keys require a verified chain
of changes and undo newest first. Never rely on filenames alone. If chronology,
ownership, the implicit latest selection or restart safety is unclear, suppress
the mutation and show the conflict. Recompute after each step.

### Driver registration and input

Compare `external_drivers` with the normalized stage path
`build/driver/sergulath` under the running **module's repository**, which can
differ from cwd. Include other SERGULATH stage paths and all
[registration receipts](../sergulath/core/registration.py) in the state
directory. The `registration-<hash>.json` key binds stage and registry.
Check the hash, paths, owner, session (snapshot path or run UUID) and actual
registration. A build may leave partial staging. Registration, staged binary
and loaded driver are separate facts. Use `sergulath driver status` separately
from the original installation to inspect the path and driver response.

| Evidence | Decision |
|---|---|
| Matching HMD session, `present_before=false`, `added=true`, `spent=false`, `deferred=true` | Explicit handover allows `sergulath hmd off` to claim once. Check the original snapshot identity even if the settings file was already renamed. |
| `added=null`, missing or mismatched receipt with registration, or no handover | Registration can succeed before confirmation. Interrupted `driver run` and `hmd run --with-driver` can leave non-deferred receipts. A nested `parent_hmd` conveys no removal right. Stop for ownership review. |
| `spent=true` without verified removal, or `removed=true` | Claim precedes shutdown/removal. Never retry a spent claim. Verified removal with absence is history. A later registration may belong to someone else. Check actual membership even after an error. |
| Explicit register/unregister, `manual=true`, or registered path without a lease | A manual change revokes prior authority and can leave no receipt. Registration can be intentional and outlive the command. Only after independent confirmation by its owner, in the installation with the matching stage and registry, is `sergulath driver unregister` an option. Loading changes at restart. Never offer it for an uncertain record. |

If removal is uncertain, HMD recovery can restore settings and the area yet
leave SteamVR stopped with exit 4. Review registration before **any** restart.
A successful wrapper child exit without `--strict-restore` also cannot prove
cleanup. A receipt is optional for a driver-free HMD with no
registration.

[Controller](../sergulath/commands/controller.py) and
[overlay press](../sergulath/core/press.py) can leave either hand connected,
moved or pressed, including movement during dry run. Dashboard visibility,
app input and app actions can change. No persistent hold records them. When
the original operator controls the driver, check `sergulath controller state`
and `sergulath controller dashboard status` separately. For a known test hand
use `sergulath controller disconnect --hand left` or
`sergulath controller disconnect --hand right` to release buttons and disconnect.
Do not repeat a press or toggle. Prior pose, UI state and the driver's internal
standby flag have no general CLI rollback.

### What remains outside the scan

Always state these limits. A free lease cannot certify a clean machine.

- Suites and run wrappers can leave child processes, skipped teardown, an app
  stopped or running, private settings under a chosen folder, or changed UI
  and normal app settings. Consult the original suite logs and
  `sergulath app status` with the same profile. Avoid blanket stops or reruns.
- [Upgrade checks](../sergulath/core/upgrade.py) have a separate work directory.
  Partial downloads, sandbox installs, config and models, `.upd/new` and
  `.upd/old`, and Windows `registry-old.json` or `registry-update.json` can
  survive. A killed installer can leave HKCU changed before finally runs.
  Preserve the owner's work directory for manual review. No lease restore
  command reverses that change.
- Captures, screenshot pairs, CSV, logs, audio, build outputs and private
  run directories can be incomplete. Probe overlays, audio helpers, mock
  servers and arbitrary children need separate session checks. A failed
  [Frame copy](../sergulath/core/frame.py) can leave remote temporary files.
  Never inspect or clean remote storage through diagnosis.

### Force release stays separate

Never recommend `lock release --force`, even for a missing owner, an old
marker or zero PIDs. No release ID, button or command chain in diagnosis.
The existing manual path rejects verified or token-protected holders,
requires a matching lease ID to drop ordinary holds and can clear eligible
unverified PIDs while retaining a pending sleep reservation. Removing a claim
cannot undo a settings write, a boundary commit or registration. If ownership
cannot be recovered, preserve the report for a separate operator decision.

## Acceptance plan

### Offline matrix

Use two temporary working folders, a private `SERGULATH_STATE_DIR`, a fake
`VR_PATHREG_OVERRIDE` pointing to private config and stage paths, and injected
process observations. Never fall back to host paths. Run each row in both
formats. Assert the exact exit, attribution, paths, reasons and absence of
unsafe advice. Use the existing lock, sleep, registration, HMD, suite and
view/chaperone tests as sources of writer fixtures.

| Fixtures | Required observation |
|---|---|
| Empty roots, historical restores, persistent mutex, removed receipt with absent driver | 0 with coverage limits. Missing registry instead gives review. |
| December example, own vs foreign, empty caller, custom owner, distinct state roots, missing folder | 1. Correct owner folder and restart warning only when verified. No command for ambiguous identity. |
| Live, dead, zombie, reused, denied, missing start, token only, dead parent with live child, recovery racing a suite | Separate PID states. Wait on any possible holder. No marker lock probe. |
| Corrupt or unreadable lease, duplicate keys, truncated snapshot, broken receipt, changed generation, renamed file mid-read | 4 on failed inspection. No mixed results. Test stable second attempt separately. |
| Guard file vs directory, orphan marker, each temporary file, hold before publication, deletion vs rename, stopping/restoring markers | Preserve traces. No blind restart, promotion or deletion. |
| Every snapshot family with and without hold, stacked keys, same timestamp, absent vs null vs false vs zero, divergent target, virtual-before, token HMD, orphan universe, whole-file mismatch | Match actual selector, flag conflicting order and incomplete restores. Never suggest bypass. |
| Tagged sleep, orphan trial, three legacy names, wrong owner/path/keys, failed readback, already-restored values | Exact verified restart path only for attributable trials. No unrelated inverse. |
| Every receipt row with registration present and absent, two registries, different module roots, manual replacement, nested run, settings-only restore | No double removal or restart over uncertain registration. |
| Spaces, Unicode, control characters, links, special files, network paths, bad flags, interrupt | Safe display or refusal. Usage 2, interrupt 4. No injected commands. |

Trap writes, renames, deletes, mkdir, OS locks, child creation, sockets and
OpenVR entry points. Compare file names, bytes and modification times before
and after repeated runs, including failure paths and a nonexistent state root.
Parse every offered inverse with the real parser. Keep status and release
regression tests unchanged. Simulate an operator who aborts, repeats diagnosis
or starts in the wrong folder. None of these may change state.

### Windows rehearsal and graduation proposal

Fix the threshold before testing. Require **three consecutive independent
passes per scenario** on the target Windows setup for 0.4.0. Use fresh
sessions to exercise repeated cleanup and stale receipt reuse. This is a
repeatability check, with no statistical reliability claim. Count failures
and inconclusive runs separately and restart that scenario's streak after
either. Keep a command experimental if its scenario lacks evidence.

1. Reserve an exclusive slot with the owner. Use disposable folders A and B,
   the same state root and installation, an unworn Frame and a recorded clean
   baseline. Stop for existing holds, other users or unexplained registration.
   Never disrupt the outstanding December session to create a fixture.
2. For lock and view, A runs `sergulath view open` from a closed mirror.
   Let the process exit leaving a real hold. B diagnoses it without help.
   Require the correct owner, no live holder and the exact path. Confirm
   unchanged files and processes during diagnosis. Hand back to A, recheck,
   run `sergulath view close` once and verify the prior key including absence,
   restored filename, runtime state and free lease from both folders.
3. In separate sessions exercise HMD on/off with and without driver, standalone
   driver registration and removal, and both run wrappers with a failing child
   and strict restore. Verify driver load, both hands, pose, button release,
   dashboard input and an approved virtual overlay target. Test a virtual-only
   boundary change inside HMD, restoring it first. Compare settings, universes,
   registration, controller state and return to the original headset each time.
4. Separately rehearse ordinary settings restore and a timed sleep trial with
   approved PC settings. Check restart, key readback and actual Windows PID
   identity while a command runs. Test interrupted recovery only in a dedicated
   approved session. Stop on any unexpected difference and preserve evidence.
   Offline fixtures cannot establish driver load, SteamVR rewrites, physical
   headset return or successful restart.

For 1.0.0 keep at least one actual documented third-party recovery. Have a
second operator follow the written view procedure alone with access to A
under the original account. Record whether they identified the folder and
restart effect, stopped in B and completed recovery without coaching. A
prompted run or a simulation does not count. Save machine, timestamp with
zone, OS, CLI commit/version, SteamVR and headset versions, target binary
SHA-256, initial and final state, commands, exits, redacted reports, operator,
interventions and pass/fail with reason. No hardware result is claimed here.
