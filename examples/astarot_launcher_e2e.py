"""ASTAROT, unattended: show the VR UI's launcher, press its "log" button several times, and check that
the VR panel (ASTAROT2) opens and closes with each press. Nobody wears the headset.

Run it inside a virtual-headset session, which also registers the virtual controllers and puts
everything back afterwards, also when the check fails:

    sergulath hmd run --with-driver -- python examples/astarot_launcher_e2e.py [PRESSES]

Needs ASTAROT running with "Show VR UI" on (an app setting this script does not change).
Stop if a transition is not confirmed within three seconds. The report counts attempted presses only.
Exit code 0 when every press toggled the panel, 1 when one did not, 2 for a wrong PRESSES. When a
sergulath command fails, its own exit code.
"""
import argparse, json, subprocess, sys, time

PY = [sys.executable, "-m", "sergulath"]


def count(text):
    presses = int(text)
    if presses < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")  # none would pass without a press
    return presses


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("presses", nargs="?", type=count, default=4, metavar="PRESSES", help="how often to press (default: 4)")
PRESSES = parser.parse_args().presses


def sg(*args, check=True):
    done = subprocess.run([*PY, *args], capture_output=True, text=True)
    sys.stderr.write(done.stderr)
    if check and done.returncode != 0:
        print(f"sergulath {' '.join(args)} -> {done.returncode}: {done.stdout}", file=sys.stderr)
        raise SystemExit(done.returncode)
    return done


def visible(key):
    return json.loads(sg("overlay", "--key", key, "--format", "json").stdout.splitlines()[0])["visible"]


def wait_visible(key, want, timeout=3.0):
    deadline = time.monotonic() + timeout
    while True:
        now = visible(key)
        remaining = deadline - time.monotonic()
        if now == want or remaining <= 0:
            return now, now == want and remaining >= 0
        time.sleep(min(0.3, remaining))


sg("steamvr", "wait", "--until", "tracking", "--timeout", "60")
sg("controller", "connect", "--hand", "left")
sg("controller", "connect", "--hand", "right")
sg("controller", "dashboard", "close", "--require-input")
time.sleep(2)
sg("controller", "pose", "--hand", "left", "--show", "ASTAROT3")
time.sleep(6)  # the launcher shows after the wrist is looked at, then plays its intro
steps = []
for n in range(PRESSES):
    before = visible("ASTAROT2")
    press = json.loads(sg("overlay", "press", "--overlay", "ASTAROT3", "--button", "log", "--format", "json").stdout)
    after, toggled = wait_visible("ASTAROT2", not before)
    steps.append({"before": before, "after": after, "toggled": toggled, "hit_uv": press["hit_uv"]})
    if not toggled:
        break
print(json.dumps({"toggled": sum(s["toggled"] for s in steps), "presses": len(steps), "steps": steps}))
sys.exit(0 if all(s["toggled"] for s in steps) else 1)
