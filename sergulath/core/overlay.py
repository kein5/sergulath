"""Read an app's overlays: whether each exists and is shown, and its pixels (read-only)."""

from __future__ import annotations

import ctypes
import math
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

    @property
    def write_failed(self) -> bool:
        """The pixels were read, but their PNG could not be written (`error` says why)."""
        return self.width_px > 0 and self.image is None and bool(self.error)

    @property
    def alpha_text(self) -> str:
        return f"{self.alpha:.2f}" if 0 <= self.alpha <= 1 else "invalid"

    def to_dict(self) -> dict:
        data = asdict(self)
        if not 0 <= self.alpha <= 1:
            data["alpha"] = None
        if not math.isfinite(self.width_m):
            data["width_m"] = None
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


def _read_image_data(openvr, overlay, handle, fallback_buffer=None) -> tuple[int, int, bytes]:
    """Read one overlay's RGBA pixels, probing its dimensions first when possible.

    SteamVR's ARM64 Linux vrclient (SteamVR 2.18.2 on Steam Frame) copies `bufferSize` bytes
    from its mapped readback buffer without clamping to `width * height * 4`, so passing a fixed
    64 MiB buffer for a smaller overlay over-reads past the mapping and crashes with SIGSEGV.
    Probing `(None, 0)` first returns `VROverlayError_ArrayTooSmall` with the exact dimensions,
    letting us pass `width * height * 4` as `bufferSize` (OpenVR's documented two-call pattern).
    """
    fn_table = getattr(overlay, "function_table", None)
    raw_fn = getattr(fn_table, "getOverlayImageData", None)
    if raw_fn is not None:
        probe_w = ctypes.c_uint32(0)
        probe_h = ctypes.c_uint32(0)
        err = raw_fn(handle, None, 0, ctypes.byref(probe_w), ctypes.byref(probe_h))
        array_too_small = getattr(openvr, "VROverlayError_ArrayTooSmall", 22)
        if err != 0 and err != array_too_small:
            openvr.error_code.OverlayError.check_error_value(err)
        width, height = int(probe_w.value), int(probe_h.value)
        if width == 0 or height == 0:
            return 0, 0, b""
        needed = width * height * 4
        if needed > _MAX_BYTES:
            raise ValueError(f"overlay image {width}x{height} ({needed} bytes) exceeds limit {_MAX_BYTES}")
        buf = (ctypes.c_uint8 * needed)()
    else:
        buf = fallback_buffer if fallback_buffer is not None else (ctypes.c_uint8 * _MAX_BYTES)()

    width, height = overlay.getOverlayImageData(handle, buf, len(buf))[:2]
    if width <= 0 or height <= 0:
        return 0, 0, b""
    actual = width * height * 4
    if actual > len(buf):
        raise ValueError(f"overlay image {width}x{height} ({actual} bytes) exceeds buffer {len(buf)}")
    # Slicing a ctypes array directly builds a Python list with one entry per byte.
    return width, height, memoryview(buf)[:actual].tobytes()


def capture(openvr, keys: list[str], out_dir: Path | None = None, retries: int = 5,
            read_pixels: bool | None = None, read_placement: bool = False,
            bgra_keys: frozenset[str] | set[str] = frozenset(), verify_hidden: bool = False) -> list[OverlayState]:
    """Look up each key. With `read_pixels` (on when `out_dir` is given), count each overlay's
    drawn pixels; with `out_dir`, also save them as `<key>.png` (png.file_name). With `read_placement`, also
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
    if out_dir and read_pixels:
        out_dir.mkdir(parents=True, exist_ok=True)
    fallback_buffer = None
    if read_pixels and getattr(getattr(overlay, "function_table", None), "getOverlayImageData", None) is None:
        fallback_buffer = (ctypes.c_uint8 * _MAX_BYTES)()
    pending: list[tuple[OverlayState, int, int, bytes]] = []  # saved once the headset is known awake
    for key in keys:
        try:
            handle = overlay.findOverlay(key)
            visible = bool(overlay.isOverlayVisible(handle))
            # An invalid handle can also report false.
            if verify_hidden and not visible and overlay.findOverlay(key) != handle:
                states.append(OverlayState(key, found=False, error="overlay replaced during visibility check"))
                continue
        except openvr.error_code.OverlayError as e:
            states.append(OverlayState(key, found=False, error=str(e) or type(e).__name__))
            continue
        state = OverlayState(
            key,
            found=True,
            visible=visible,
            alpha=float(overlay.getOverlayAlpha(handle)),
            width_m=float(overlay.getOverlayWidthInMeters(handle)),
        )
        if read_placement:
            state.placement = placement.read(openvr, overlay, handle, poses).to_dict()
        if read_pixels:
            # A read can fail while the app is replacing the overlay's image (a caption that
            # updates every second), so try a few times before reporting.
            for attempt in range(retries):
                try:
                    width, height, rgba = _read_image_data(openvr, overlay, handle, fallback_buffer)
                    alpha = rgba[3::4]
                    state.width_px, state.height_px = width, height
                    state.drawn_px = len(alpha) - alpha.count(0)
                    if out_dir and width and height:
                        pending.append((state, width, height, bgra_to_rgba(rgba) if key in bgra_keys else rgba))
                    state.error = ""
                    break
                except Exception as e:  # noqa: BLE001 - report and go on with the other overlays
                    state.error = f"image: {type(e).__name__} {e}".rstrip()
                    if attempt + 1 < retries:
                        time.sleep(0.2)
        states.append(state)
    if read_pixels:
        activity = headset_activity(openvr)  # standby may have begun during the reads
    if activity == STANDBY:
        for state in states:
            if state.found:
                state.width_px = state.height_px = state.drawn_px = 0
                state.error = STANDBY_ERROR
            state.headset = STANDBY
        return states
    for state, width, height, rgba in pending:
        path = out_dir / png.file_name(state.key)
        try:
            png.write_rgba(path, width, height, rgba)
            state.image = path
        except Exception as e:  # noqa: BLE001 - report and go on with the other overlays
            state.error = f"image: {type(e).__name__} {e}".rstrip()
    for state in states:
        state.headset = activity
    return states


def _display(value: str) -> str:
    return value if value.isprintable() else repr(value)


def unwritten(states: list[OverlayState]) -> str:
    """Names the overlays whose PNG could not be written, and why ("" when none)."""
    failed = [f"{_display(s.key)} ({_display(s.error)})" for s in states if s.write_failed]
    return "could not save " + ", ".join(failed) if failed else ""


def describe(state: OverlayState, label: str = "") -> str:
    key = _display(state.key)
    name = f"{key} ({_display(str(label))})" if label else key
    if not state.found:
        return f"{name}: not found"
    width = f"{state.width_m:.2f} m" if math.isfinite(state.width_m) else "invalid"
    text = f"{name}: visible={state.visible} alpha={state.alpha_text} width={width}"
    if state.width_px:
        text += f" image={state.width_px}x{state.height_px} drawn_px={state.drawn_px} -> {_display(str(state.image))}"
    if state.error:
        text += f" ({_display(state.error)})"
    if state.placement is not None:
        from . import placement

        text += "\n  " + placement.describe(placement.Placement(**state.placement))
    return text
