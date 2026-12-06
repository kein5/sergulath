# Reaching a standalone headset over SSH (`sergulath frame`)

`sergulath frame overlays` reads a standalone headset's own system overlays (a Steam Frame runs its own SteamVR) over SSH. The PC-side commands are read-only: scripts are fed to the headset's `python3` on stdin, any images go to a private temporary folder on the headset and are removed after they are copied back, and nothing is installed on the headset.

The one-time setup below is the only change on the headset: **one line in its `authorized_keys`**, added by you.

## What you need

- The headset reachable from the PC (the original setup uses the Frame's USB Wi-Fi link) and accepting SSH logins as the user `steamos` (the user name is fixed by Valve for the Steam Frame). If connections are refused, SSH is not enabled on your headset yet — enabling it happens on the headset itself and is outside these tools.
- The Frame's address on that link. The built-in default, `10.35.78.1`, is the original author's Frame on its USB Wi-Fi link; yours may differ. Pass yours with `--host`.
- A password for the `steamos` account that you can type once, locally, for the registration step. SERGULATH never sees or stores it.

## 1. Make a dedicated key on the PC

```sh
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_steamframe -C sergulath-steamframe
```

Leave the passphrase empty: the tools run unattended and pass this key with `IdentitiesOnly=yes`. The default `--identity` is `~/.ssh/id_ed25519_steamframe`; another file can be given with `--identity`.

## 2. Register the public key on the headset

Append the public key to `~/.ssh/authorized_keys` on the headset. This asks for the `steamos` password once, in your own terminal:

```sh
cat ~/.ssh/id_ed25519_steamframe.pub | ssh steamos@<FRAME-ADDRESS> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

Replace `<FRAME-ADDRESS>` with your Frame's address (for the original setup that was `10.35.78.1`). Nothing else on the headset changes.

## 3. Check

```sh
ssh -i ~/.ssh/id_ed25519_steamframe steamos@<FRAME-ADDRESS> true   # should ask for no password
sergulath frame --host <FRAME-ADDRESS> overlays
```

`frame overlays` lists the headset's system overlays (found, shown, alpha). If you use the default key path and your Frame is at the default address, `--host` and `--identity` can be omitted — that is the original author's setup, not a property of every Frame.

## Notes

- The probe that runs on the headset loads `/opt/steamvr/bin/linuxarm64/libopenvr_api.so`; on a headset whose SteamVR lives somewhere else, set `SERGULATH_FRAME_OPENVR_LIB` on the PC (forwarded over SSH as `SERGULATH_OPENVR_LIB`) or set `SERGULATH_OPENVR_LIB` in the headset's own environment.
- Removing access again is the same one line: delete the `sergulath-steamframe` line from the headset's `~/.ssh/authorized_keys`.
