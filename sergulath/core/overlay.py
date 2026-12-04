"""Read an app's overlays: whether each exists and is shown, and its pixels (read-only)."""

from __future__ import annotations

import ctypes
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from . import png

# Large enough for the biggest overlay texture SteamVR hands out.
_MAX_BYTES = 4096 * 4096 * 4


@dataclass
class OverlayState:
    key: str
    found: bool
    visible: bool = False
    alpha: float = 0.0
    width_m: float = 0.0
    width_px: int = 0
    height_px: int = 0
    drawn_px: int = 0  # pixels with non-zero alpha
    image: Path | None = None
    error: str = ""
    placement: dict | None = None  # with read_placement: see core.placement
    headset: str = ""  # with read_pixels: the headset's activity level around the read (core.watch.ACTIVITY)

    @property
    def standby(self) -> bool:
        """The pixels were not read because the headset was in standby."""
        return self.headset == STANDBY

    def to_dict(self) -> dict:
        data = asdict(self)
        data["image"] = str(self.image) if self.image else None
        if data["placement"] is None:
            del data["placement"]
        if not data["headset"]:
            del data["headset"]
        return data


# EDeviceActivityLevel_k_EDeviceActivityLevel_Standby. A headset in standby hands out no overlay
# pixels that follow the app: a Steam Frame answers OverlayError_InvalidTexture, and under the
# virtual headset (2026-12-04, SteamVR 2.19.6) ASTAROT's overlays kept handing out the image from
# before standby (the virtual headset went to standby 300 s after the last OpenVR app started).
STANDBY = "standby"
STANDBY_ERROR = ("image: not read, the headset is in standby (SteamVR hands out no pixels then, or the ones "
                 "from before standby); wake it, or restart SteamVR under the virtual headset")


def headset_activity(openvr) -> str:
    """The headset's activity level by name ("standby", "idle", ...), or "" when it cannot be read."""
    from .watch import ACTIVITY

    try:
        level = openvr.VRSystem().getTrackedDeviceActivityLevel(openvr.k_unTrackedDeviceIndex_Hmd)
    except Exception:  # noqa: BLE001 - no headset, or a client without IVRSystem
        return ""
    return ACTIVITY.get(int(level), str(level))


def bgra_to_rgba(pixels: bytes) -> bytes:
    data = bytearray(pixels)
    data[0::4], data[2::4] = data[2::4], data[0::4]
    return bytes(data)


def capture(openvr, keys: list[str], out_dir: Path | None = None, retries: int = 5,
            read_pixels: bool | None = None, read_placement: bool = False,
            bgra_keys: frozenset[str] | set[str] = frozenset()) -> list[OverlayState]:
    """Look up each key. With `read_pixels` (on when `out_dir` is given), count each overlay's
    drawn pixels; with `out_dir`, also save them as `<key>.png`. With `read_placement`, also
    read where each overlay sits (core.placement).

    GetOverlayImageData hands back an overlay's pixels in the order its image was given:
    RGBA for SetOverlayRaw, but the texture's own byte order for SetOverlayTexture, which is
    BGRA for a DXGI_FORMAT_B8G8R8A8 texture (ASTAROT 0.7's VR panel, launcher and popup). The
    keys in `bgra_keys` are turned back into RGBA before saving, so the PNG has the colours the
    headset shows.

    Pixels are read only while the headset is out of standby: it is asked before and after the
    reads, and if either answer is standby, no image is kept or saved and each state has
    `headset` "standby" and STANDBY_ERROR (the other fields are read as usual)."""
    overlay = openvr.IVROverlay()
    states = []
    poses = None
    if read_placement:
        from . import placement

        poses = openvr.VRSystem().getDeviceToAbsoluteTrackingPose(
            openvr.TrackingUniverseStanding, 0, openvr.k_unMaxTrackedDeviceCount)
    if read_pixels is None:
        read_pixels = out_dir is not None
    activity = headset_activity(openvr) if read_pixels else ""
    if activity == STANDBY:
        read_pixels = False
    buffer = (ctypes.c_uint8 * _MAX_BYTES)() if read_pixels else None
    if out_dir and buffer is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    pending: list[tuple[OverlayState, int, int, bytes]] = []  # saved once the headset is known awake
    for key in keys:
        try:
            handle = overlay.findOverlay(key)
        except openvr.error_code.OverlayError as e:
            states.append(OverlayState(key, found=False, error=str(e) or type(e).__name__))
            continue
        state = OverlayState(
            key,
            found=True,
            visible=bool(overlay.isOverlayVisible(handle)),
            alpha=float(overlay.getOverlayAlpha(handle)),
            width_m=float(overlay.getOverlayWidthInMeters(handle)),
        )
        if read_placement:
            state.placement = placement.read(openvr, overlay, handle, poses).to_dict()
        if buffer is not None:
            # A read can fail while the app is replacing the overlay's image (a caption that
            # updates every second), so try a few times before reporting.
            for attempt in range(retries):
                try:
                    width, height = overlay.getOverlayImageData(handle, buffer, _MAX_BYTES)[:2]
                    rgba = bytes(buffer[: width * height * 4])
                    alpha = rgba[3::4]
                    state.width_px, state.height_px = width, height
                    state.drawn_px = len(alpha) - alpha.count(0)
                    if out_dir:
                        pending.append((state, width, height, bgra_to_rgba(rgba) if key in bgra_keys else rgba))
                    state.error = ""
                    break
                except Exception as e:  # noqa: BLE001 - report and go on with the other overlays
                    state.error = f"image: {type(e).__name__} {e}".rstrip()
                    time.sleep(0.2)
        states.append(state)
    if buffer is not None:
        activity = headset_activity(openvr)  # standby may have begun during the reads
    if activity == STANDBY:
        for state in states:
            if state.found:
                state.width_px = state.height_px = state.drawn_px = 0
                state.error = STANDBY_ERROR
            state.headset = STANDBY
        return states
    for state, width, height, rgba in pending:
        path = out_dir / f"{state.key}.png"
        try:
            png.write_rgba(path, width, height, rgba)
            state.image = path
        except Exception as e:  # noqa: BLE001 - report and go on with the other overlays
            state.error = f"image: {type(e).__name__} {e}".rstrip()
    for state in states:
        state.headset = activity
    return states


def describe(state: OverlayState, label: str = "") -> str:
    name = f"{state.key} ({label})" if label else state.key
    if not state.found:
        return f"{name}: not found"
    text = f"{name}: visible={state.visible} alpha={state.alpha:.2f} width={state.width_m:.2f} m"
    if state.width_px:
        text += f" image={state.width_px}x{state.height_px} drawn_px={state.drawn_px} -> {state.image}"
    if state.error:
        text += f" ({state.error})"
    if state.placement is not None:
        from . import placement

        text += "\n  " + placement.describe(placement.Placement(**state.placement))
    return text
