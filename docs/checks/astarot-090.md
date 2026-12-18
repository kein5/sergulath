# ASTAROT 0.9.0 preflight on Windows, 2026-12-18

**Blocked before launch.** No new button coordinates or headset results are available.
The bundled ASTAROT3 points still come from 0.6.0-beta.2. The [earlier suite result](e2e-suite.md)
used a different release.

- SERGULATH develop at `d1bae72`, Windows build 26320, SteamVR 2.19.7. The intended physical
  headset was a Steam Frame. Its connection and firmware were not verified.
- [ASTAROT 0.9.0](https://github.com/kein5/astarot/releases/tag/v0.9.0) for Windows, extracted separately.
  SHA-256 of `ASTAROT.zip` matched the release digest
  `e5c616ac3317a8f10c46b206937f9a82788f77d1a91fcb2ec72c2876f32357ca`.
  The executable reported 0.9.0 and SHA-256
  `0eec4d09afc0bdc6aff11cacde126625257bcbb72a5e9eb98fa7aaef64d798b8`.
- Steam was running. SteamVR and ASTAROT were stopped. `lock status` reported a different
  owner's pending VR View restore since December 12, with no active PID. The reservation
  was left intact. Resume only after the owner completes recovery and the lease is free.

## Checks awaiting exclusive access

For I1, measure the launcher key, wrist attachment, button rectangles and laser hit on
the virtual headset before sending input. Require six in-bounds log presses, each changing
ASTAROT2 visibility within three seconds of release, starting and ending hidden.
No image or hit was obtained. The effect of the old points is unknown.
E16 was planned offline only. The full 26-case suite was not run.

| S1 condition, physical headset | Recorded seconds | Longest gap | Longest freeze |
| --- | ---: | --- | --- |
| Baseline (screen timeout 300 s, pause key absent) | 0 | Unmeasured | Unmeasured |
| Screen timeout 1800 s only | 0 | Unmeasured | Unmeasured |
| Pause compositor on standby set to false only | 0 | Unmeasured | Unmeasured |

For each condition, record VR View at 30 fps with a visible counter changing once a second.
Align video timestamps to the PC clock and compare with HMD and overlay samples from
`watch` every 0.5 s. Require at least 900 continuous evaluable seconds per condition.
A missing or unchanged counter for 3 s or longer during confirmed active rendering fails.
If tracking is invalid or activity indicates standby, treat a dark or static mirror as
inconclusive. Preserve that observation separately. Never extend it to mask a failed interval.
Neither the mirror nor a successful power trial establishes that the displays are lit.

Local evidence is in the operator's work folder `sergulath-v020-real-machine` under
`lease.json`, `power.json`, `plan.json` and `report.md`. No video or live watch log exists.

## Follow-up on the 0.2.0 candidate, 17:07 JST

The [acceptance procedure](windows-020.md) remains blocked at exclusive access.
On develop base `25b72f7` with the candidate version applied, a new download of the
[Windows ZIP](https://github.com/kein5/astarot/releases/download/v0.9.0/ASTAROT.zip)
matched both hashes above. The executable metadata says 0.9.0. It was never launched.

After the CPU measurement ended, `lock status` returned 1 with a foreign view
snapshot and no running PIDs. Steam was running alone. The read-only power check
reported 300 seconds, the pause key absent and no virtual headset keys. Its empty
local pending list does not clear the other directory's hold. No snapshot was
released or restored here. No settings changed.

The bundled overlay profile passed five offline field checks. The default plan
selected 26 cases (21 planned, 3 skipped, 1 manual, 1 unsupported). A private E16
plan retained the virtual phase, repeated the open/close pair three times and
omitted the normal-profile relaunch. Neither plan ran. I1 has zero presses and no
new texture, ray or rectangle measurements. All three S1 rows above remain at zero
recorded and evaluable seconds. There are no watch samples, gap or freeze measurements.
