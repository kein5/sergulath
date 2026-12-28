"""Point a virtual controller's laser at a spot on an overlay and pull the trigger.

The overlay's real pose and size are read through OpenVR (as `overlay --placement` does), the
controller is placed `distance_m` in front of the spot so the app's laser (see `aim`) meets it,
SteamVR's own intersection test confirms the hit, and the trigger is clicked.
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass

from . import aim, driver, headset_view, placement


@dataclass
class PressResult:
    key: str
    hand: str
    at: list[float]
    target_m: list[float] | None = None
    controller_m: list[float] | None = None
    hit: bool = False
    hit_uv: list[float] | None = None
    hit_distance_m: float | None = None
    pressed: bool = False
    before_visible: bool | None = None
    after_visible: bool | None = None
    error: str = ""
    on_target: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _to_overlay_uv(overlay, handle, raw_u: float, raw_v: float) -> list[float] | None:
    """Convert OpenVR's full-texture bottom-left vUVs to overlay-local top-left (u, v)."""
    try:
        b = overlay.getOverlayTextureBounds(handle)
        u_min, v_min = float(b.uMin), float(b.vMin)
        du, dv = float(b.uMax) - u_min, float(b.vMax) - v_min
    except Exception:  # noqa: BLE001 - unknown crop cannot confirm a hit
        return None
    if not math.isfinite(du) or not math.isfinite(dv) or du == 0 or dv == 0:
        return None
    return [(float(raw_u) - u_min) / du, (1.0 - float(raw_v) - v_min) / dv]


def intersect(openvr, overlay, handle, ray: placement.Matrix):
    """SteamVR's own test of a laser along the ray's -z (ComputeOverlayIntersection)."""
    params = openvr.VROverlayIntersectionParams_t()
    origin = aim.axis(ray, 3)
    direction = [-c for c in aim.axis(ray, 2)]
    params.vSource = openvr.HmdVector3_t(*origin)
    params.vDirection = openvr.HmdVector3_t(*direction)
    params.eOrigin = openvr.TrackingUniverseStanding
    ok, results = overlay.computeOverlayIntersection(handle, params)
    if not ok:
        return None
    uv = _to_overlay_uv(overlay, handle, results.vUVs.v[0], results.vUVs.v[1])
    if uv is None:
        return None
    distance = float(results.fDistance)
    if not math.isfinite(distance) or distance < 0 or not all(0 <= coord <= 1 for coord in uv):
        return None
    return uv, distance


def _connected_index(controller) -> int | None:
    if not isinstance(controller, dict) or controller.get("connected") is not True:
        return None
    index = controller.get("object_id")
    return index if type(index) is int and index >= 0 else None


def press(openvr, key: str, u: float, v: float, *, hand: str = "right", distance_m: float = 0.12,
          pitch_up_deg: float = 0.0, hold_s: float = 0.3, settle_s: float = 0.4, hover_s: float = 1.5,
          dry_run: bool = False, bounds=None, holder: str | None = None,
          expect_visible: str | None = None, expect_hidden: str | None = None) -> PressResult:
    result = PressResult(key, hand, [u, v])
    if any(key is not None and not key.strip() for key in (expect_visible, expect_hidden)):
        result.error = "expected overlay key must not be blank"
        return result
    if not all(math.isfinite(t) and t >= 0 for t in (hold_s, settle_s, hover_s)) or not hold_s:
        result.error = "invalid press duration"
        return result
    if holder == hand and not dry_run:
        result.error = "the pressing hand holds the overlay"
        return result
    if bounds is None:
        bounds = (max(0, u - .01), max(0, v - .01), min(1, u + .01), min(1, v + .01))
    left, top, right, bottom = bounds
    if not (0 <= left <= u <= right <= 1 and 0 <= top <= v <= bottom <= 1):
        result.error = "invalid target or button bounds"
        return result
    overlay = openvr.IVROverlay()
    try:
        handle = overlay.findOverlay(key)
    except openvr.error_code.OverlayError as e:
        result.error = f"overlay not found ({e})"
        return result
    effect = expect_visible or expect_hidden
    panel = None
    if effect:
        try:
            panel = overlay.findOverlay(effect)
        except openvr.error_code.OverlayError as e:
            result.error = f"expected overlay {effect!r} not found ({e})"
            return result
    world = placement.world_matrix(openvr, overlay, handle)
    if world is None:
        result.error = "the overlay has no pose now (it follows a device that is not tracked?)"
        return result
    width, height = headset_view.overlay_size(openvr, overlay, handle)
    if not all(math.isfinite(size) and size > 0 for size in (width, height)):
        result.error = "invalid overlay dimensions"
        return result
    target = aim.point_on(world, width, height, u, v)
    ray = aim.ray_at(world, target, distance_m)
    body = aim.body_for_ray(ray, pitch_up_deg)
    if not all(math.isfinite(value) for row in body for value in row):
        result.error = "invalid controller pose for the overlay"
        return result
    result.target_m = [round(c, 4) for c in target]
    driver.send(f"connect {hand}")
    driver.set_pose(openvr, hand, body)
    time.sleep(settle_s)

    def same_target() -> bool:
        try:
            return overlay.findOverlay(key) == handle
        except openvr.error_code.OverlayError:
            return False

    def panel_visible() -> bool | None:
        try:
            visible = bool(overlay.isOverlayVisible(panel))
            # An invalid handle can also report false. Require the same live overlay.
            if overlay.findOverlay(effect) == panel:
                return visible
        except openvr.error_code.OverlayError as error:
            result.error = f"cannot verify expected overlay {effect!r}: {error}"
            return None
        result.error = f"expected overlay {effect!r} was replaced during the press"
        return None

    want = expect_visible is not None
    index = None
    for delay in (None, hover_s):
        if delay is not None:
            time.sleep(delay)
            result.hit, result.hit_uv, result.hit_distance_m = False, None, None
            result.on_target = False
        if not dry_run:
            state = driver.state()
            controller = state.get(hand)
            current_index = _connected_index(controller)
            if index is None:
                index = current_index
            buttons = controller.get("buttons") if current_index is not None else None
            if (index is None or current_index != index or not isinstance(buttons, dict)
                    or not {"trigger", "grip", "menu", "system"} <= buttons.keys()
                    or any(value is not False for value in buttons.values())):
                result.error = "virtual controller changed, disconnected, reported invalid state or is already holding a button"
                return result
            if holder:
                device, _ = overlay.getOverlayTransformTrackedDeviceRelative(handle)
                expected = _connected_index(state.get(holder))
                if (expected is None or expected != getattr(device, "value", device)
                        or driver.read_pose(openvr, holder, expected_index=expected) is None):
                    result.error = f"overlay is not on the virtual {holder} hand"
                    return result
        if not same_target():
            result.error = "target disappeared or was replaced while aiming"
            return result
        if not dry_run:
            if not overlay.isOverlayVisible(handle) or not .99 <= overlay.getOverlayAlpha(handle) <= 1.0:
                result.error = "target is not fully visible"
                return result
            if overlay.isDashboardVisible() or not openvr.VRSystem().isInputAvailable():
                result.error = "apps do not have input"
                return result
            if effect:
                result.before_visible = panel_visible()
                if result.before_visible is None:
                    return result
                if result.before_visible == want:
                    result.error = f"{effect} already in expected state before press"
                    return result
        seen = driver.read_pose(openvr, hand, expected_index=index)
        if seen is None:
            result.error = "no valid pose for the requested controller"
            return result
        result.controller_m = [round(seen[r][3], 4) for r in range(3)]
        laser = placement.multiply(seen, aim.laser_tilt(pitch_up_deg))
        hit = intersect(openvr, overlay, handle, laser)
        if hit is not None and not same_target():
            result.error = "target disappeared or was replaced during the hit test"
            return result
        result.hit = hit is not None
        result.on_target = hit is not None and left <= hit[0][0] <= right and top <= hit[0][1] <= bottom
        result.hit_uv = [round(c, 4) for c in hit[0]] if hit else None
        result.hit_distance_m = round(hit[1], 4) if hit else None
        if dry_run:
            return result
        if not result.on_target:
            result.error = "laser missed the requested spot"
            return result

    released = driver.click(hand, "trigger", hold_s)
    result.pressed = True
    if effect:
        deadline = released + 3
        while time.monotonic() < deadline:
            result.after_visible = panel_visible()
            if result.after_visible is None:
                return result
            if result.after_visible == want and time.monotonic() <= deadline:
                return result
            time.sleep(.1)
        result.error = f"{effect} did not change visibility within 3 seconds"
    return result
