# ASTAROT launcher and Steam Frame observations on 2026-11-23

## Launcher presses

On Windows, **12 of 12 scripted presses** of the ASTAROT launcher's
`log` button toggled the VR panel. The script ran twice with six presses
per run. A further 10 of 10 manual presses toggled the panel. The manual
presses are separate from the 12 scripted presses.

SteamVR used its virtual `null` headset and virtual controllers. The
script closed the dashboard and positioned the left hand so the wrist
launcher (`ASTAROT3`) faced the headset. For each press it read the
visibility of the panel (`ASTAROT2`), pressed `log`, then polled for the
opposite visibility with a three-second timeout. A press counted only
when the panel changed from hidden to visible or from visible to hidden.

After the virtual session ended and SteamVR restarted, the Steam Frame
became the active headset again without manual selection.

The [November 23 run report](https://github.com/kein5/sergulath/blob/c0ab1ce3d36b1a5cf50d7c95048a5887d7533d97/README.md#L92)
gives the counts. The [script at that revision](https://github.com/kein5/sergulath/blob/c0ab1ce3d36b1a5cf50d7c95048a5887d7533d97/examples/astarot_launcher_e2e.py)
shows the visibility check. The [six presses on ASTAROT 0.9.0](astarot-090.md#3-i1-recalibration-and-66-guarded-transitions-on-astarot-090)
belong to a later acceptance run.

## Steam Frame on the desk

With SteamVR 2.19.4, the headset remained `idle` even when the PC driver
requested that SteamVR block standby via `ShouldBlockStandbyMode`.
Without positional tracking, `ComputeOverlayIntersection` yielded no
usable hit and [VR View showed a flat grey image](view-and-chaperone.md).
The [November 24 comparison notes](https://github.com/kein5/sergulath/blob/bd004b4c4a8c5d0d1500ffeb34ddc8dabe6d44fd/docs/reference-comparison.md#L59)
record the standby check.

## Steam Frame panel capture

A separate test read the headset's display directly over SSH while the
Frame was in standby. The first attempt failed. After a bug fix, the
second attempt took about **0.83 seconds** to capture and transfer a
4320 × 2160 PNG of both eyes after lens correction. The image included
the camera overlay (`XRService-CameraOverlay`). This is one successful
capture, with no average or sustained frame rate measured.

See the [capture report](https://github.com/kein5/sergulath/pull/16)
and the [record of the image contents](https://github.com/kein5/sergulath/blob/bd004b4c4a8c5d0d1500ffeb34ddc8dabe6d44fd/docs/reference-comparison.md#L99).
