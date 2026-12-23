"""Runs ON the headset, fed to `python3 -` over SSH by `sergulath frame worn`. It connects to the
headset's own SteamVR as a background OpenVR client (nothing is installed) and prints JSON lines.

SERGULATH_WORN is a JSON object:
  set    [[section, key, value or null], ...]  written through IVRSettings; null removes the key
  keys   [[section, key, "bool" or "float"], ...]  reported before and after the writes
  watch  seconds to wait for the headset to stay out of standby (0: look once)
  hold   how long without a break it has to stay out of standby
"""
import ctypes
import json
import os
import sys
import time

LIB = os.environ.get("SERGULATH_OPENVR_LIB", "/opt/steamvr/bin/linuxarm64/libopenvr_api.so")
ASK = json.loads(os.environ["SERGULATH_WORN"])
# Slots in the function tables (pyopenvr 2.12 order).
SET_BOOL, SET_FLOAT, GET_BOOL, GET_FLOAT, REMOVE_KEY = 1, 3, 5, 7, 10  # IVRSettings_003
POSES, ACTIVITY = 11, 15  # IVRSystem_023
STANDBY = 3
FILE_WAIT_S = 10.0  # SteamVR writes its settings file a moment after a change


def user_file():
    """The headset user's own settings: only what differs from Valve's defaults."""
    paths = os.path.expanduser("~/.config/openvr/openvrpaths.vrpath")
    with open(paths, encoding="utf-8") as f:
        folder = json.load(f)["config"][0]
    try:
        with open(os.path.join(folder, "steamvr.vrsettings"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def emit(**record):
    print(json.dumps(record), flush=True)


lib = ctypes.CDLL(LIB)
lib.VR_InitInternal2.restype = ctypes.c_void_p
lib.VR_InitInternal2.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_int, ctypes.c_char_p]
lib.VR_GetGenericInterface.restype = ctypes.c_void_p
lib.VR_GetGenericInterface.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
err = ctypes.c_int(0)
lib.VR_InitInternal2(ctypes.byref(err), 3, None)  # VRApplication_Background: cannot start SteamVR
if err.value:
    emit(init_error=err.value)
    sys.exit(3)


def table(name):
    found = lib.VR_GetGenericInterface(b"FnTable:" + name, ctypes.byref(err))
    if not found:
        emit(interface_error=err.value, interface=name.decode())
        sys.exit(4)
    return ctypes.cast(found, ctypes.POINTER(ctypes.c_void_p))


C = ctypes.c_char_p
E = ctypes.POINTER(ctypes.c_int)
settings, system = table(b"IVRSettings_003"), table(b"IVRSystem_023")
set_bool = ctypes.CFUNCTYPE(None, C, C, ctypes.c_bool, E)(settings[SET_BOOL])
set_float = ctypes.CFUNCTYPE(None, C, C, ctypes.c_float, E)(settings[SET_FLOAT])
get_bool = ctypes.CFUNCTYPE(ctypes.c_bool, C, C, E)(settings[GET_BOOL])
get_float = ctypes.CFUNCTYPE(ctypes.c_float, C, C, E)(settings[GET_FLOAT])
remove_key = ctypes.CFUNCTYPE(None, C, C, E)(settings[REMOVE_KEY])
poses = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_float, ctypes.c_void_p, ctypes.c_uint32)(system[POSES])
activity = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint32)(system[ACTIVITY])


def call(fn, *args):
    e = ctypes.c_int(0)
    value = fn(*args, ctypes.byref(e))
    if e.value:
        raise RuntimeError("SteamVR settings error %d for %s.%s" % (e.value, args[0].decode(), args[1].decode()))
    return value


def values():
    stored = user_file()
    found = []
    for section, key, kind in ASK["keys"]:
        names = (section.encode(), key.encode())
        now = call(get_bool if kind == "bool" else get_float, *names)
        mine = stored.get(section, {})
        found.append({"section": section, "key": key, "value": now, "stored": key in mine, "stored_value": mine.get(key)})
    return found


def headset():
    pose = ctypes.create_string_buffer(80)  # TrackedDevicePose_t
    poses(1, 0.0, pose, 1)
    return {"activity": activity(0), "pose_valid": pose.raw[76] != 0,
            "tracking_result": int.from_bytes(pose.raw[72:76], "little", signed=True)}


try:
    emit(before=values(), **headset())
    for section, key, value in ASK.get("set", []):
        names = (section.encode(), key.encode())
        if value is None:
            call(remove_key, *names)
        elif isinstance(value, bool):
            call(set_bool, *names, value)
        else:
            call(set_float, *names, value)
    if ASK.get("set"):
        wanted = {(s, k): v for s, k, v in ASK["set"]}
        deadline = time.monotonic() + FILE_WAIT_S
        while True:
            now = values()
            saved = all(v["stored_value"] == wanted[v["section"], v["key"]] for v in now
                        if (v["section"], v["key"]) in wanted)
            if saved or time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        emit(after=now, saved=saved)
    start = time.monotonic()
    awake_since = None
    while True:
        seen = headset()
        now = time.monotonic()
        if seen["activity"] in (-1, STANDBY):
            awake_since = None
        elif awake_since is None:
            awake_since = now
        held = 0.0 if awake_since is None else now - awake_since
        awake = awake_since is not None and (held >= ASK["hold"] or not ASK["watch"])
        if awake or now - start >= ASK["watch"]:
            emit(awake=awake, awake_s=round(held, 1), **seen)
            break
        time.sleep(0.5)
except (RuntimeError, OSError, ValueError, KeyError) as e:
    emit(error="%s: %s" % (type(e).__name__, e))
    sys.exit(4)
finally:
    lib.VR_ShutdownInternal()