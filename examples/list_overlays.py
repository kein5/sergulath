"""The smallest useful thing: list any app's overlays with a profile file.

Run SteamVR and the app first, then:

    python examples/list_overlays.py ./myapp-profile.toml

(`examples/myapp-profile.toml` is the starter template.) This is what
`sergulath overlay --profile <file>` does, written out with the library
calls it is built on (`sergulath.core`).
"""

from __future__ import annotations

import sys

from sergulath import profiles
from sergulath.core import overlay, steamvr


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    profile = profiles.load(argv[1])
    keys = profiles.overlay_keys(profile)
    with steamvr.background_client() as openvr:
        states = overlay.capture(openvr, keys)
    for state in states:
        shown = "shown" if state.visible else "hidden" if state.found else "not found"
        print(f"{state.key}: {shown}, alpha {state.alpha}")
    return 0 if any(s.found for s in states) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
