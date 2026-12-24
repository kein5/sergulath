# Troubleshooting

This guide covers common problems on a first run.

Exit codes are `0` for success, `1` for an unmet check or unavailable feature, `2` for usage errors, `3` when SteamVR is unavailable and `4` for failure. `driver run` and `hmd run` pass through the child command’s exit code by default. If that command cannot start, they change nothing and return `2`. If recovery fails, stderr reports the reason and the child’s code (`child_exit`). Add `--strict-restore` before `--` to return `4` on recovery failure.

## The first button press after closing the dashboard is lost

By default, closure alone is enough for success. Before pressing a button, check the exit code of

```sh
sergulath controller dashboard close --require-input --format json
```

Continue only on exit 0. SteamVR must report `open: false` and `apps_get_input: true` in the same poll within three seconds. Exit 1 on timeout includes the last poll, so you can see whether the dashboard reopened or input was still unavailable.

## "SteamVR is not running" (exit 3)

Read-only commands never start SteamVR themselves.

```sh
sergulath steamvr status     # is it running? which version? is a headset connected?
sergulath steamvr start      # starts SteamVR through Steam, the supported route
sergulath steamvr wait       # wait until the headset is connected or tracking
```

SteamVR takes a few seconds after its processes start before a command can connect. `steamvr start` and `steamvr wait` wait for that too. Any other command that is too early exits 4 and says that SteamVR may still be starting.

On Linux, Steam itself has to be running and signed in first: SteamVR for Linux runs inside the Steam Linux Runtime and its compositor starts through Steam's launcher service. Starting `vrstartup.sh` directly does not work.

If SteamVR does not start, the error (exit 4) names the cause its startup logs in Steam's `logs` folder show: Steam's launcher service could not be reached (Steam is not running or not signed in), no headset was found (`Hmd Not Found (108)`), or, on Linux under Wayland, the compositor could not lease a display for the headset (`VRInitError_Compositor_CannotDRMLeaseDisplay`). Otherwise it gives the path of `vrstartup.txt` to read. If the command had already changed SteamVR's settings (`hmd on`, `view open`, `settings set --restart`), a second line names the command that undoes the change.

## A command says it is not available here (exit 1, `"status": "unsupported"`)

Some parts exist only on one system (for example `audio` uses WASAPI loopback on Windows and PulseAudio/PipeWire on Linux), and some need something the machine does not have:

- **Window capture** (`view save`, `caption check --view`) needs a display. On Linux that means an X display — XWayland on a Wayland desktop counts; without `DISPLAY` these commands are unavailable.
- **Pressing the app's buttons** (`app press`, `caption sample`) needs UI Automation on Windows, or AT-SPI on Linux: the system Python needs its AT-SPI bindings (python3-gi and gir1.2-atspi-2.0 on Debian; python-gobject and at-spi2-core elsewhere). Point `SERGULATH_ATSPI_PYTHON` at a Python that has them. The app must not run with `NO_AT_BRIDGE=1` (`sergulath app start` removes it).
- **`upgrade check`** runs only on Windows and Linux.

## The virtual controller driver is not loaded

SteamVR loads drivers only at startup, and SERGULATH registers its driver only for a check (ground rule 3):

```sh
sergulath driver status       # built? staged? registered?
sergulath driver build        # once; on Windows see the README for the toolchain note
sergulath driver register --restart
# ... run the check ...
sergulath driver unregister --restart
```

`driver register --restart` waits until the driver answers and exits 4 if it never does. The driver then stays registered until `driver unregister`.

Or let one command carry the registration: `sergulath driver run --restart -- <command>` requires an unregistered driver and attempts removal on exit, even when the command fails. After interruption, verify ownership before manual removal. Build the driver on the PC that runs SteamVR (on Linux the runtime uses the host's C library when it is newer), and keep the checkout under the home folder.

## An overlay is "not found", or its pixels are empty

- Is the app running, and is the key right? Keys come from the profile (`sergulath profiles`, or your own profile file); `sergulath overlay --placement` shows what is actually there.
- A Steam Frame (or any headset) **in standby** hands out no overlay pixels and answers no hit test, and the VR View turns one flat colour (black or grey). That is the headset's state, not a failure of the read: wake it, or run the check under the virtual headset (`sergulath hmd run --with-driver -- ...`). The virtual headset goes to standby too, after about 5 minutes (measured 2026-12-04 on SteamVR 2.19.6: 300 s after the last OpenVR app started, not after SteamVR started), and then some overlays keep handing out their pixels from before standby. `overlay --save` and `caption check` therefore ask the headset first: in standby they read no pixels, their records carry `"headset": "standby"`, and they exit 1.
- The VR View also goes blank (one flat colour) when the headset **loses tracking** — a Frame left on a desk does this. `view save` then reports the image as blank and exits 1. Under the virtual headset the VR View is black on SteamVR 2.19.4 (the null driver gives it no mirror) but shows the scene on 2.19.6; `view save --headset` works under the virtual headset on both, so use it there.
- A caption overlay fades out a few seconds after the last line, so `caption check` can find it shown but transparent right after a sample stops.

## Another command refuses to run: the PC lock (exit 4)

Commands that start, quit or restart SteamVR, or change its headset, drivers or settings, share one lease per PC. If a working folder holds it, commands from another folder are refused until that command ends or its change is undone (`hmd off`, `view close`, `chaperone restore`, `settings restore`). The refusal names the undo commands for what is held, newest change first. Run them in the folder it gives as the owner.

```sh
sergulath lock status          # who holds it, and since when
sergulath lock diagnose        # why it stays, and the next step for its owner
sergulath lock release --force --lease-id ID
```

`lock diagnose` only reads. It names one next step, and withholds the undo command while a recorded process may still run or the evidence is unclear. It also lists changes that are still pending but no longer in the lease, for example after a forced release. It looks for them in the current folder and in the folders the lease names. Whoever made such a change decides whether to undo it. Under each settings change it says whether the value is still changed, already back, or now a different value. In the last case, undoing also discards that value. For `chaperone apply` it says whether the play area is the one from before the change. It exits 0 when nothing is left there, 1 when something is left or needs a review, and 4 when it cannot read what it needs. The `not checked` line lists the rest, so an exit code of 0 does not prove the PC is back to normal.

If `driver run`, `hmd on --with-driver` or `hmd run --with-driver` is interrupted, the driver can stay registered. `lock diagnose` reports this from any folder, even after another command has replaced the lease, and shows the driver's folder and who registered it. Until that is settled it gives no undo command, because SteamVR would load the driver when it starts again. Check with `sergulath driver status`. If the registration is yours, run `sergulath driver unregister` with the same SERGULATH checkout, then `sergulath lock diagnose` again for the next step. A driver left by `driver register` is not reported. An interrupted command can also leave SteamVR stopped. The `SteamVR` line of `lock diagnose` says whether it runs now. When nothing has to be undone or checked first, it also names `sergulath steamvr start`. Use that only if SteamVR should be running. If `hmd off` itself is interrupted after it has put the settings back, the virtual headset's play area can stay in SteamVR's file. `lock diagnose` then says to run `sergulath hmd off` again in that folder.

Use `lock release --force` only after confirming that the owner's session is gone. `ID` is the `lease_id` from `lock status`. If the reservation has changed, check again. Releasing an ordinary hold leaves its settings changed. Restore the snapshot before starting a sleep trial. A sleep reservation stays until verified recovery.

If the lease file is there but cannot be read, `lock status`, `sleep status` and every command that needs the lease exit 4 and leave the file alone, because it may still hold a change. `lock release --force` refuses too. Try again first. If the error stays, close all SERGULATH clients and open the file: what is left may name the folder that made the change. Move the file away. Then run `sergulath lock diagnose` in that folder and undo what it finds with the commands above, newest change first. If the file names no folder, check each folder you use SERGULATH from.

## `frame overlays` cannot reach the headset

`frame overlays` returns `1` if none of the requested overlays were found or `--save` had no image to save, `3` if OpenVR initialization failed on the headset (`init_error`) and `4` if the overlay interface could not be obtained (`interface_error`), the probe stopped before it read every overlay (`unread`) or an image could not be copied back (`copy_error`).

With `--save`, the images are first written to a temporary folder on the headset (`/tmp/sergulath.*`) and removed after they are copied. If the folder could not be removed, for example because the connection was lost, stderr names it and gives the reason. This alone does not change the exit code, which tells whether the overlays and images reached the PC. The folder may still hold images of what the headset showed. Remove it over SSH once the headset can be reached again.

If you use a custom `suite run` case, check any `unsupported_when` rule that matches these diagnostics. The runner evaluates that rule only for exit `1`. With the default allowed codes, exits `3` and `4` fail the case and trigger any configured reset. Adding a code to the step’s `exit` list accepts that code, including other failures with the same code. It does not mark the step as unsupported.

`sergulath frame` talks to a standalone headset over SSH and needs the setup in [docs/frame-setup.md](frame-setup.md): a dedicated key, the headset's address (`--host`; the default is the original author's Frame), and the key registered on the headset. Nothing is installed or changed on the headset by these commands.

## Still stuck?

Open an issue with the command, its exit code and its `--format json` output (remove anything private first — records can show a room, a desktop or file names), plus your OS, SteamVR version and headset.
