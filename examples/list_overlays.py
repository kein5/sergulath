"""The smallest useful thing: list any app's overlays with a profile file.

Run SteamVR and the app first, then:

    python examples/list_overlays.py ./myapp-profile.toml

(`examples/myapp-profile.toml` is the starter template.) This is what
`sergulath overlay --profile <file>` does, written out with the library
calls it is built on (`sergulath.core`), with the same exit codes: 0 when an overlay
was found, 1 when none was, 2 for a profile it cannot use, 3 without SteamVR and
4 when SteamVR refuses the connection.
"""

from __future__ import annotations

import argparse
import sys

from sergulath import profiles
from sergulath.core import overlay, steamvr
from sergulath.profiles import check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("profile", help="a profile file, or the name of a bundled profile")
    args = parser.parse_args()
    try:
        profile = profiles.load(args.profile)
        if problems := check.unusable(profile, "overlay", "overlays"):
            parser.error("; ".join(problems))
        keys = profiles.overlay_keys(profile)
        with steamvr.background_client() as openvr:
            states = overlay.capture(openvr, keys)
    except (profiles.UnknownProfile, profiles.InvalidProfile) as e:
        parser.error(str(e))
    except (steamvr.SteamVRNotRunning, steamvr.ClientRefused) as e:
        print(e, file=sys.stderr)
        return 3 if isinstance(e, steamvr.SteamVRNotRunning) else 4
    for state in states:
        shown = "shown" if state.visible else "hidden" if state.found else "not found"
        print(f"{state.key}: {shown}, alpha {state.alpha}")
    return 0 if any(s.found for s in states) else 1


if __name__ == "__main__":
    raise SystemExit(main())
