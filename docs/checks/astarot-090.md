# ASTAROT 0.9.0 checks on Windows, 2026-12-18 to 2026-12-23

**I1 passed on ASTAROT 0.9.0, and S1 passed in all three conditions on 2026-12-23 and 24, unattended and with the headset held awake by software** ([latest results](#i1-again-msvc-driver-and-s1-2026-12-23-and-24-jst)).
The 2026-12-12 VR View lease was recovered on 2026-12-19. The bundled `ASTAROT3` coordinates and bounds now match ASTAROT 0.9.0 (`[target_versions.ASTAROT3] = "0.9.0"`). The [earlier 26-case suite result](e2e-suite.md) used 0.7.0-beta.3.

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

## Lease recovery, I1 pass and unworn Frame hold, 2026-12-19 JST

### 1. Lease recovery

After confirming no other active VR threads or VR/ASTAROT processes, the pending December 12 VR View snapshot (`steamvr.showMirrorView: false -> true`) was restored from its originating directory with `sergulath view close --format json` (exit 0, no forced release).
The snapshot was renamed to `.restored.json`, `steamvr.vrsettings` returned to `"showMirrorView": false` with `"turnOffScreensTimeout": 300` and `power.pauseCompositorOnStandby` absent, and `sergulath lock status --format json` returned exit 0 with `held: false`.

### 2. Unworn Steam Frame state and S1

With SteamVR 2.19.7 running on the physical Steam Frame (`Deckard MP`, Valve, tracking system `cv`, Steam Link driver `SL,0.5.11 (20261201.6121205)`):

- `sergulath frame overlays --format json` reached the headset over SSH and found all 7 system overlays, all with `visible: false`.
- A 10-second continuous `sergulath watch --profile astarot --interval 0.5 --count 20` recorded 20/20 HMD samples with `connected: true`, `pose_valid: false`, `tracking: "calibrating_out_of_range"`, and `activity: "idle"` (`sergulath watch summary`: `invalid_runs: 1`, samples 0–19).
- `sergulath sleep status --format json` reported `wake: "unknown"`, and `vrserver.txt` logged `vrlink: [ProblemAttribution]` holding off encoding on ~1,190 of 1,350 frames (`Holdoff`).

Because the unworn headset does not track actively and display illumination cannot be inferred from tracking state, all three S1 conditions remain at 0 recorded / 0 evaluable seconds and are classified **inconclusive — attended re-measurement required** (per Decision Set 399 Q8 and [windows-020.md](windows-020.md)).

| S1 condition, physical Frame (2026-12-19) | Status | Recorded s | Evaluable s | Watch samples | Longest gap | Longest freeze |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Baseline (`turnOffScreensTimeout` 300 s, pause key absent) | Inconclusive (attended required) | 0 | 0 | 20 (unworn precheck, 20/20 invalid pose) | Unmeasured | Unmeasured |
| `turnOffScreensTimeout` 1800 s only | Inconclusive (attended required) | 0 | 0 | 0 | Unmeasured | Unmeasured |
| `pauseCompositorOnStandby = false` only | Inconclusive (attended required) | 0 | 0 | 0 | Unmeasured | Unmeasured |

### 3. I1 recalibration and 6/6 guarded transitions on ASTAROT 0.9.0

The official Windows `ASTAROT.zip` (`e5c616ac3317a8f10c46b206937f9a82788f77d1a91fcb2ec72c2876f32357ca`) was freshly unpacked and `astarot.exe` verified at version `0.9.0` (`0eec4d09afc0bdc6aff11cacde126625257bcbb72a5e9eb98fa7aaef64d798b8`).
All launches used a fresh empty settings folder with `--require-isolation --verify-isolation --fresh --set OVERLAY_VR_PANEL=true` (`isolation.verified: true`).

1. **Calibration**: Under the virtual headset (`hmd on --with-driver --window 0 0 1920 1080`), `ASTAROT3` attached to `controller/left` with `width_m = 0.1834`, shared texture `2128x1136`, and visible crop `u = [0.004699, 0.418233]`, `v = [0.623239, 0.735915]` (`880x128 px` at `(10, 708)`).
   Visual inspection before reading coordinates showed that ASTAROT 0.9.0 replaced the 0.6.0-beta.2 8-button launcher with two buttons: left **「ログ」** (`log`, crop px `x=32..411, y=44..83`, UV `0.0364..0.4682`, `0.3438..0.6562`, center `[0.252, 0.500]`, conservative inner bounds `[0.08, 0.40, 0.42, 0.60]`) and right **「呼び戻す」** (`recall`, crop px `x=436..815, y=44..83`, UV `0.4955..0.9273`, `0.3438..0.6562`, center `[0.711, 0.500]`, conservative inner bounds `[0.54, 0.40, 0.88, 0.60]`).
   The legacy 0.6.0-beta.2 `log` point `(0.580, 0.5)` now falls on the right-hand `recall` button, and the old `language` button is absent from `ASTAROT3`.
2. **Coordinate-convention fix caught by `--dry-run`**: Initial `--dry-run` on SteamVR 2.19.7 returned raw full-texture bottom-left OpenVR `vUVs` (`[0.1089, 0.3204]` for `log` at `[0.252, 0.5]`, confirmed vertically with `v=0.25 -> 0.3355` and `v=0.75 -> 0.3054`). `sergulath/core/press.py` was fixed to normalize `ComputeOverlayIntersection` `vUVs` through `getOverlayTextureBounds` into overlay-local top-left `(u, v)`.
3. **Acceptance run (6/6 passed)**: Using the measured 0.9.0 profile, `suite run --strict-cleanup` executed `--dry-run` (`hit_uv = [0.252, 0.5]`, `hit_distance_m = 0.12`) followed by six guarded alternating `log` presses (`PID 33424`, `ASTAROT2` starting hidden: `false -> true -> false -> true -> false -> true -> false`, every step `hit: true`, `pressed: true`, `hit_uv = [0.252, 0.5]`, `hit_distance_m = 0.12`, transition within 3 s of release, `cleanup_errors: []`, exit 0, post-run `lock status` free and driver unregistered).
   Note: `view save --headset` found no `"Headset Window"` under `vrcompositor.exe` on SteamVR 2.19.7; overlay textures were captured directly with `overlay --placement --save`. The stock 26-case suite was not run because its teardown restarts the user's normal ASTAROT profile and E17 references the removed 0.6.x `language` button.

### 4. Driver build (MSVC absence vs GNU and Windows CI)

- Default `x86_64-pc-windows-msvc` fails locally (`link.exe` not found; no MSVC Build Tools or Windows SDK installed).
- Windows CI (`windows-latest`) verifies MSVC `cargo test --locked`, `sergulath driver build`, and staging of `bin/win64/driver_sergulath.dll` without SteamVR or a headset.
- The pre-installed `1.100.0-x86_64-pc-windows-gnu` toolchain (released 2026-11-09, no new installs) passed all 5 Rust driver tests, built `driver_sergulath.dll` (exporting `HmdDriverFactory` and importing only Windows system DLLs), and loaded cleanly into live SteamVR 2.19.7 for all I1 sessions.
- Live SteamVR loading of the MSVC-built DLL remains unverified locally; 0.2.0 remains source-only.

## I1 again, MSVC driver and S1, 2026-12-23 and 24 JST

SteamVR 2.19.7 on Windows build 26320, SteamOS 0.5.11 on the Frame. The headset was not worn.

**I1 passed** on `ca9c347c`, the release candidate, with the bundled profile and a fresh isolated ASTAROT 0.9.0: 6/6 guarded transitions, `cleanup_errors: []`, exit 0. An earlier candidate (`c8907afb`) had passed the same way. Twice ASTAROT connected while SteamVR was still starting, failed with `VROverlayError 24` and did not recover: once in calibration and once in a run that failed before any press. Both began with SteamVR stopped. With SteamVR started first, the runs passed.

**The MSVC driver loads in SteamVR.** Windows CI built it from `ca9c347c` (SHA-256 `22ca4fcbb192035aaa7986026cc0ab9bbcb1ab5b4ca0a67967f18baf4f2a3620`). `vrserver.exe` loaded it, and I1 and the baseline below ran on it.

**S1.** The Frame was kept awake with `sergulath frame worn` and stood where its cameras could see a lit room, so `tracking` was `running_ok`. The VR View was recorded at up to 30 fps with a counter overlay drawn by SteamVR's compositor, for 930 s per condition. The mirror setting was changed together with each power setting through `settings set` and put back with `settings restore`, instead of `sleep run`, which refuses a pending mirror snapshot.

| Condition | Continuous evaluable s | Longest gap s | Longest freeze s | Result |
| --- | ---: | ---: | ---: | --- |
| Screen timeout 1800 s only | 930.3 | 0.034 | 1.067 | Pass |
| Pause compositor on standby set to false only | 930.0 | 0.034 | 1.066 | Pass by the owner's decision |
| Baseline (300 s, pause key absent), headset reported as worn | 930.4 | 0.067 | 1.067 | Pass |

- The counter changes once a second, so a freeze of about 1 s is the normal value.
- In the second row the PC's SteamVR entered standby after about 262 s and went on rendering. The [procedure](windows-020.md) does not let footage in standby certify a pass. The owner decided on 2026-12-23 to accept the row on its numbers.
- Unattended, the baseline first stopped after about 271 s: nobody moves the headset, so the PC's SteamVR reaches its own 300 s timeout, enters standby and the VR View turns black. Answering `ShouldBlockStandbyMode` with true (271.3 s) and connecting a reader every two minutes (272.2 s) did not change that, nor did moving a virtual controller or pressing its grip.
- The baseline in the table was measured on `ca9c347c` after `sergulath driver worn on`, which holds the headset's `/proximity` input on the PC at true, as a worn headset reports. `activity` stayed `user_interaction` in all 1,861 samples. This stands in for a wearer; nobody wore the headset. The owner accepted it for the release on 2026-12-24.
- The other two rows were measured on 2026-12-23 with `c8907afb`, before `frame worn` and `driver worn` were merged into the candidate. An experimental build of `driver worn` had passed the baseline too (930.2 s, gap 0.233 s, freeze 1.233 s).
- An earlier attempt without `frame worn` gave no evaluable time in any condition. A first attempt with it was discarded because the counter program stopped after 200 updates.
- After every condition the PC settings, the driver registration and the Frame's own setting were back at their earlier values. A mirror does not prove that the displays stayed lit.
