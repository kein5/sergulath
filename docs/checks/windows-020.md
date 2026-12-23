# Windows acceptance procedure for 0.2.0

The release was accepted on 2026-12-24 with these [results](astarot-090.md#i1-again-msvc-driver-and-s1-2026-12-23-and-24-jst). They name each departure from this procedure: the Frame's standby timeout was changed with `frame worn`, the PC settings were set with `settings set`, one row was accepted although the PC was in standby, and the baseline reported the headset as worn.

Keep the [observations](astarot-090.md) separate from this procedure. A plan or a
successful settings restore supplies no evidence of an input event or a rendered frame.

## Exclusive access

Check `sergulath lock status --format json` before touching SteamVR. Stop on a foreign
hold, even with zero PIDs. Its owner needs to check the snapshot and undo the change
in the originating directory. For a pending mirror change the inverse is `sergulath view close`,
which restarts SteamVR. Coordinate this with other operators. Never drop the hold to run a test.
Confirm a free lease, no pending snapshots, no conflicting controller clients, no pre-existing
registration of the test driver and no user app running. Record initial process and power states.
Keep the Frame unworn and read-only throughout.

## I1 on the virtual headset

Use the verified Windows ZIP in a new directory. Point `SERGULATH_APP_EXE` to that
executable. Use a separate empty settings root and require the virtual phase's fresh launch,
PID and private startup and core log checks. Stop if any check fails. The stock suite's
final `app start` uses normal settings. For a machine that started without ASTAROT,
use a private E16-only case file with no suite-level startup and just `app stop` at suite
teardown. Keep the virtual setup and teardown, dashboard check and stop-on-failure flag.

1. In a separate calibration session using the same virtual setup, inspect the overlay list,
   attachment and texture with `sergulath overlay --placement --save records/calibration --format json`.
   Confirm the actual key and left wrist. Record texture width and height, visible crop,
   orientation, laser pitch and bounding edges of each labelled control. Convert pixel
   edges to top-left UV coordinates relative to the sampled texture. Exclude borders,
   clipped areas and neighbours. A missing image or ambiguous label stops calibration.
2. Record a conservative inner rectangle and point in a test profile only after measuring.
   Run `sergulath overlay press --profile records/measured.toml --overlay ASTAROT3 --button log --hand right --dry-run --format json`
   only if the key matches and the measured profile is loaded. This moves the hand.
   Check the actual intersection and coordinate convention. Never use an unchecked point.
   Disconnect both hands and restore the headset even on early exit.
3. After calibration, repeat the two E16 press steps three times within one case.
   Use the same measured profile for all press steps. Start hidden. Require a hit and press on every step, alternating visible and hidden
   on the verified panel within three seconds of each release. End hidden. Keep both
   ray checks and all six JSON results. Stop on the first miss, timeout, unexpected state
   or lost reply. Never send a compensating press. Require strict cleanup and a free lease.

For the UI review, have the operator identify the log control from the image before
reading the coordinates. Record whether the label alone predicted the action. Check
empty targets and duplicate input rejection offline. Record abort and cleanup separately.
An automated transition alone cannot establish usability for a person wearing the headset.

## S1 on a physical Frame

Use a visible counter updated once per second **inside the rendered scene**. A timestamp
burned into the video by the recorder cannot reveal a frozen mirror. Capture the VR View
window alone at 30 fps with original presentation timestamps (PTS). Keep it visible.
Use a transient mirror window, opened manually after each restart if needed. A pending
`view open` snapshot would block `sleep run`. If a mirror or a reliable counter is
unavailable, record the condition as blocked.

Record `sergulath sleep status --format json` before and after each condition.
Verify physical HMD identity and a baseline of 300 seconds with the pause key absent.
Collect baseline without a power write. For each other row use exactly one change.
The fixed recording budget below reserves 60 seconds for capture setup and teardown
around the 900-second observation. Do not extend it after a failure.

```sh
sergulath sleep run --screen-timeout 1800 --duration 960 --restart --format json
sergulath sleep run --keep-rendering --duration 960 --restart --format json
```

Run each command separately. Start observation after the applied event and stop before
restore. Check the restored event, baseline values and lease before the next condition.
If restoration fails, preserve the snapshot and follow the reported recovery command.
Do not continue. These PC settings cannot defeat the headset proximity sensor reliably.

In parallel with each recording, save unbuffered JSON Lines from
`sergulath watch --profile astarot --interval 0.5 --count 1861 --format json`.
Keep a sidecar of sample numbers and monotonic receipt times. Record paired PC wall and
monotonic timestamps at both video boundaries and the corresponding PTS. Check clock
drift and sampling gaps. The watch wall clock has only whole seconds. Join HMD and
overlay rows by sample number and bracket each frame with the surrounding samples.
Use `sergulath watch summary --input watch.jsonl` to locate invalid poses, then inspect
the raw connection, tracking, activity and overlay rows.

- For each frame use the interval up to the next PTS, with the last frame limited
  to its known duration. Measure missing video time beyond the preceding frame's
  duration. Mark absent or unreadable counter intervals. Measure unchanged runs from
  the first identical value up to the next change. Merge contiguous losses, including
  a gap followed by a blank frame. Inspect counter skips and regressions against the
  source log. Save maxima, their timestamps and the surrounding watch samples.
- Fail on any confirmed continuous loss or freeze of at least 3.000 seconds during
  active rendering. Preserve failures even if later footage is clean. Standby, invalid
  tracking, ambiguous timing or missing evidence cannot certify a pass. Report them
  separately and never concatenate partial windows.
- Require at least 900 continuous evaluable seconds per condition, with both maxima
  below 3 seconds. Report recorded and evaluable durations separately. A working
  mirror does not prove that the physical displays stayed lit.
