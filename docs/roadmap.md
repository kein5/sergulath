# Roadmap (0.2.0 to 1.0.0)

[日本語](roadmap.ja.md)

This page records the direction the owner decided on 2026-12-19 (decision set 403, nine questions). It does not promise dates. One decision went against the recommendation, and the text below follows the decision rather than the proposal.

The rule that runs through every version is simple. We do not cut a version without evidence from real hardware where that version claims real-hardware behaviour. Implementation can run ahead of the hardware queue. A release cannot.

## Where things stand

v0.1.0 (2026-12-01) is the only published release, and it contains source only. There is no PyPI package yet.

The 0.2.0 candidate sits in draft PR #277 with the version bump and the I1 and S1 acceptance procedures written down. What holds it is not missing features. A VR View lease from 2026-12-12 still needs recovery by its original owner, so I1 recorded zero presses and S1 recorded zero seconds in each condition. `docs/checks/astarot-090.md` records that state as it is.

ASTAROT is the only bundled profile. Its wrist-launcher coordinates still come from the ASTAROT 0.6.0-beta.2 era and have not been re-measured against 0.9.0. On Linux the CLI and the unit tests run, but nothing that needs a running SteamVR compositor has been measured yet.

## Versions

### 0.2.0: I1 and S1 passing on real hardware

Recover the lease first, then measure I1 and S1 again and finish PR #277 with the passing evidence in the documentation. Re-measure the launcher coordinates and button rectangles against the current ASTAROT release at the same time.

Distribution stays as it was for 0.1.0. This version ships source only.

### 0.3.0: a second app

Add the TRIMASEL profile and its VR check suite. A second app is what shows where ASTAROT-only assumptions still live, because settings isolation has only been tested with ASTAROT and `upgrade` is already documented as ASTAROT-only.

Some parts may stay app-specific. When they do, the documentation says so instead of leaving the limit to be discovered.

### 0.4.0: getting unstuck

The 2026-12-12 lease held 0.2.0 for a week, and that week is the reason this version exists. It brings diagnosis and guided recovery for stale leases, plus a fixed shape for check records covering the machine, the time, the versions, the target binary's hash and the pass or fail result.

The `lock` command and the virtual-device commands graduate from prototype here. Graduation needs a rule decided in advance, such as how many real-hardware runs count, and we judge against that rule rather than against a feeling.

### 0.5.0: installable by other people

Publish to PyPI and attach a prebuilt driver. Today the driver needs a Rust toolchain and a local build, which keeps SERGULATH practical mainly on the owner's PC.

The driver DLL is unsigned. Environments with Smart App Control may refuse it, so we check that the prebuilt DLL actually loads on real hardware before we attach it to a release. A prebuilt file that SteamVR will not load is not distribution.

### 1.0.0: fixing the promise

1.0.0 is not a feature version. It declares the compatibility promise below, and we cut it when the completion conditions all hold.

## What 1.0.0 requires

1. No command is still marked as a prototype. Each one has either graduated, or it is marked experimental and sits outside the promise.
2. At least two apps are under check, ASTAROT and TRIMASEL. Assumptions that only fit ASTAROT do not all become visible until a second app goes through the same paths.
3. A third party can recover from a leftover lease or settings snapshot by following the documentation alone. We have rehearsed that recovery at least once and kept the record.
4. The compatibility promise and its exclusions are written down. The documentation-versus-behaviour tests guard part of that promise mechanically.
5. The supported range is stated without exaggeration. That means what we measured on Windows with a Steam Frame, what we have not measured on Linux, and the headsets we have not tried.

**ASTAROT's own release schedule is not a 1.0.0 condition.** The proposal recommended requiring a completed ASTAROT 0.10.0 real-hardware acceptance run on a published SERGULATH version. The owner decided otherwise on 2026-12-19: SERGULATH reaches 1.0.0 on its own conditions alone. ASTAROT acceptance work will still use this tool when it runs, but a delay on the ASTAROT side does not delay SERGULATH 1.0.0.

## Decisions behind the versions

### Profiles move faster than the CLI

The CLI changes carefully, because a verification tool that changes behaviour mid-acceptance makes failures hard to attribute. Profiles and suites follow their target apps at a different speed, since coordinates and accessible names age whenever an app's UI changes.

Every profile must state which version of the target app it was measured against. The bundled ASTAROT coordinates sat two versions behind without that age being visible anywhere, and a required field is what makes staleness something a check can catch.

### A movable headset gets a connectivity check first

The fixed-origin virtual headset cannot show whether captions follow a turning head, or how a wrist launcher fades with angle. The selectable `driver_asvr` backend from `docs/reference-comparison.md` has been the leading candidate since the 2026-11-24 comparison.

It is not a 1.0.0 condition. We run one connectivity check first, then decide from the result whether integration belongs in 0.5.0 or after 1.0.0. Integration also carries a C++ build and its distribution problems, which is exactly why the check comes before the commitment.

### Lease recovery stops at diagnosis and guidance

The recovery command reports whose lease remains, what state it left behind, and which folder to run what in to get back to a clean state. It does not automate a forced release.

Forcing a lease away while settings are still changed is how a PC ends up quietly misconfigured. Recovery by the original owner stays the correct route, and the command's job is to make that route obvious rather than to bypass it.

### Linux live SteamVR sits outside the 1.0.0 promise

The 1.0.0 promise covers what we measured on Windows with a Steam Frame. On Linux the CLI and the offline features work, and live SteamVR remains unmeasured after the 2026-12-01 attempt stopped at a DRM lease failure in the compositor.

We state that limit plainly instead of holding 1.0.0 for a measurement that depends on SteamVR's Linux behaviour. If a Linux live run happens later, the supported range grows with its evidence.

## The compatibility promise

At 1.0.0 we promise command names and their main options, the meaning of exit codes, the existing fields of `--format json` output, and the existing keys in profile and suite TOML. JSON fields may be added. We do not remove them or change what they mean within 1.x.

We do not promise the details of human-readable text output, the `sergulath.core` Python API, the UDP protocol between the CLI and the driver, or the contents of bundled profiles. Bundled profiles have to follow their target apps, so freezing their contents would defeat their purpose.

A breaking change waits for 2.0.0 and comes with migration steps.

## What limits the pace

The Windows machine with the Steam Frame is the bottleneck. I1 and S1, the TRIMASEL VR checks and ASTAROT's own acceptance work all want the same machine, and they run one after another rather than side by side. S1 alone needs fifteen minutes of recording per condition, plus restarts.

The order on that machine stays fixed: lease recovery first, then the I1 and S1 re-measurement, then the TRIMASEL VR checks. Nothing grabs the hardware while another project's acceptance run holds it.

Some boundaries do not move for any version. The Frame itself stays read-only in principle, and changes on the device need separate approval each time. A stale lease is never force-released as a shortcut. Checks assume nobody is wearing the headset, with an attended look kept as an optional extra.

## Decision record

| # | Question | Decision (2026-12-19) |
|---|---|---|
| 1 | Version shape | As proposed: 0.2.0 real-hardware pass, 0.3.0 TRIMASEL, 0.4.0 recovery and prototype graduation, 0.5.0 distribution, 1.0.0 fixes the promise. No version without real-hardware evidence for what it claims. |
| 2 | ASTAROT 0.10.0 acceptance as a 1.0.0 condition | **Not included, against the recommendation.** SERGULATH reaches 1.0.0 on its own conditions alone. |
| 3 | Profile speed | Separate from the CLI. Profiles and suites follow their apps quickly, and a profile must state the target version it was measured against. |
| 4 | Movable headset | Not a 1.0.0 condition. One connectivity check first, then decide between 0.5.0 and after 1.0.0. |
| 5 | Apps under check at 1.0.0 | Two required: ASTAROT and TRIMASEL. |
| 6 | Distribution | PyPI and a prebuilt driver in 0.5.0. The unsigned DLL must pass a real-hardware load check before we attach it. |
| 7 | Stale lease recovery | A command for diagnosis and guidance. No automated forced release. |
| 8 | Linux live SteamVR | Outside the 1.0.0 promise, with the unmeasured range stated plainly. |
| 9 | Compatibility scope | Commands, exit codes, existing JSON fields and existing TOML keys. Text details, the Python API, the driver UDP protocol and bundled profile contents stay outside. |
