"""Overlay presses with simulated tracking, intersections and controller input."""

import unittest
from types import SimpleNamespace
from unittest import mock

from sergulath.core import aim, press


class PressTest(unittest.TestCase):
    def setUp(self):
        self.driver = self.enterContext(mock.patch.object(press, "driver"))
        self.enterContext(mock.patch.object(press, "time"))
        self.world = self.enterContext(mock.patch.object(press.placement, "world_matrix", return_value=aim.IDENTITY))
        self.driver.read_pose.return_value = aim.IDENTITY
        self.driver.state.return_value = {
            hand: dict(connected=True, object_id=i, buttons=dict.fromkeys(("trigger", "grip", "menu", "system"), False))
            for i, hand in enumerate(("left", "right"), 1)}
        self.vr = mock.Mock()
        self.vr.error_code.OverlayError = LookupError
        self.vr.VROverlayIntersectionParams_t = SimpleNamespace
        self.vr.HmdVector3_t = lambda *values: values
        self.overlay = self.vr.IVROverlay.return_value
        self.overlay.getOverlayWidthInMeters.return_value = 2
        self.overlay.getOverlayTextureSize.return_value = (400, 100)
        self.overlay.getOverlayTextureBounds.return_value = SimpleNamespace(uMin=0, uMax=0.5, vMin=1, vMax=0)
        self.overlay.getOverlayTexelAspect.return_value = 1.0
        self.enterContext(mock.patch("time.sleep"))
        self.overlay.isOverlayVisible.return_value = True
        self.overlay.getOverlayAlpha.return_value = 1.0
        self.overlay.isDashboardVisible.return_value = False
        hit = SimpleNamespace(vUVs=SimpleNamespace(v=[0.001728, 0.995]), fDistance=0.123456)
        self.overlay.computeOverlayIntersection.return_value = True, hit

    def test_press_requires_complete_idle_buttons_and_connected_hands_at_both_checks(self):
        state = self.driver.state.return_value
        self.overlay.getOverlayTransformTrackedDeviceRelative.return_value = (1, aim.IDENTITY)
        for hand, change in (("right", {"buttons": {}}), ("right", {"buttons": None}),
                             ("right", {"buttons": dict(state["right"]["buttons"], trigger=0)}),
                             ("right", {"connected": "false"}), ("right", {"object_id": 2.0}),
                             ("left", {"connected": 1}), ("left", {"object_id": True})):
            invalid = {**state, hand: {**state[hand], **change}}
            for replies in ([invalid], [state, invalid]):
                with self.subTest(hand=hand, change=change, checks=len(replies)):
                    self.driver.state.reset_mock()
                    self.driver.state.side_effect = replies
                    result = press.press(self.vr, "key", 0, 1, holder="left")
                    self.assertEqual(self.driver.state.call_count, len(replies))
                    self.assertTrue(result.error)
                    self.assertFalse(result.pressed)
                    self.driver.click.assert_not_called()

    def test_invalid_geometry_stops_before_connecting_or_moving_the_controller(self):
        for dry_run in (False, True):
            for width in (0, -1, float("nan"), float("inf")):
                with self.subTest(width=width, dry_run=dry_run):
                    self.overlay.getOverlayWidthInMeters.return_value = width
                    result = press.press(self.vr, "key", 0, 1, dry_run=dry_run)
                    self.assertIn("dimensions", result.error)
                    self.assertIsNone(result.target_m)
            self.overlay.getOverlayWidthInMeters.return_value = 2
            self.world.return_value = [row[:] for row in aim.IDENTITY]
            self.world.return_value[0][3] = float("nan")
            result = press.press(self.vr, "key", 0, 1, dry_run=dry_run)
            self.assertIn("pose", result.error)
            self.assertIsNone(result.target_m)
            self.world.return_value = aim.IDENTITY
        self.driver.send.assert_not_called()
        self.driver.set_pose.assert_not_called()
        self.driver.click.assert_not_called()

    def test_invalid_intersections_never_count_as_hits_or_trigger_a_click(self):
        valid = self.overlay.computeOverlayIntersection.return_value
        for u, v, distance in ((0, 1, -0.1), (0, 1, float("inf")), (0, 1, float("nan")),
                               (float("nan"), 1, 0.1), (0, float("inf"), 0.1),
                               (-0.001, 1, 0.1), (0.500001, 1, 0.1), (0, -0.01, 0.1), (0, 1.01, 0.1)):
            invalid = True, SimpleNamespace(vUVs=SimpleNamespace(v=[u, v]), fDistance=distance)
            for dry_run, hits in ((True, [invalid]), (False, [invalid]), (False, [valid, invalid])):
                with self.subTest(u=u, v=v, distance=distance, dry_run=dry_run, checks=len(hits)):
                    self.overlay.computeOverlayIntersection.side_effect = hits
                    result = press.press(self.vr, "key", 0, 1, dry_run=dry_run)
                    self.assertFalse(result.hit)
                    self.assertIsNone(result.hit_uv)
                    self.assertIsNone(result.hit_distance_m)
                    self.assertFalse(result.pressed)
                    self.driver.click.assert_not_called()

    def test_dry_run_accepts_both_edges_of_the_displayed_crop(self):
        for raw_u, raw_v, expected in ((0, 0, [0, 0]), (0.5, 1, [1, 1])):
            self.overlay.computeOverlayIntersection.return_value = True, SimpleNamespace(
                vUVs=SimpleNamespace(v=[raw_u, raw_v]), fDistance=0.1)
            result = press.press(self.vr, "key", *expected, dry_run=True)
            self.assertTrue(result.on_target)
            self.assertEqual(result.hit_uv, expected)

    def test_unknown_or_degenerate_crop_cannot_confirm_a_hit(self):
        full = SimpleNamespace(uMin=0, uMax=1, vMin=0, vMax=1)
        for invalid in (LookupError("unavailable"), SimpleNamespace(uMin=0, uMax=0, vMin=0, vMax=1),
                        SimpleNamespace(uMin=0, uMax=1, vMin=0, vMax=float("nan"))):
            for dry_run, checks in ((True, [invalid]), (False, [invalid]), (False, [full, invalid])):
                with self.subTest(bounds=invalid, dry_run=dry_run, checks=len(checks)):
                    self.overlay.getOverlayTextureBounds.side_effect = [full, *checks]
                    result = press.press(self.vr, "key", 0, 0, dry_run=dry_run)
                    self.assertFalse(result.hit)
                    self.assertIsNone(result.hit_uv)
                    self.assertFalse(result.pressed)
                    self.driver.click.assert_not_called()

    def test_on_target_uses_unrounded_coordinates_even_in_a_dry_run(self):
        for dry_run in (True, False):
            for u, expected in ((0.25, True), (0.25001, False)):
                with self.subTest(dry_run=dry_run, u=u):
                    self.overlay.computeOverlayIntersection.return_value = True, SimpleNamespace(
                        vUVs=SimpleNamespace(v=[u, 0.5]), fDistance=0.1)
                    result = press.press(self.vr, "key", 0.4, 0.5, bounds=(0.3, 0.4, 0.5, 0.6), dry_run=dry_run)
                    self.assertTrue(result.hit)
                    self.assertEqual(result.hit_uv, [0.5, 0.5])
                    self.assertIs(result.to_dict()["on_target"], expected)
                    self.assertEqual(result.pressed, expected and not dry_run)

    def test_cropped_inverted_bounds_and_left_hand_click(self):
        result = press.press(self.vr, "key", 0, 1, hand="left")
        self.assertEqual(result.target_m, [-1, -0.5, 0])
        self.assertEqual((result.hit_uv, result.hit_distance_m), ([0.0035, 0.995], 0.1235))
        self.assertTrue(result.pressed)
        self.driver.send.assert_called_once_with("connect left")
        self.driver.click.assert_called_once_with("left", "trigger", 0.3)

    def test_shared_texture_d3d11_crop_normalizes_hit_uv_for_bounds_guard(self):
        self.overlay.getOverlayTextureSize.return_value = (2128, 1136)
        self.overlay.getOverlayTextureBounds.return_value = SimpleNamespace(
            uMin=10 / 2128, uMax=890 / 2128, vMin=708 / 1136, vMax=836 / 1136)
        raw_u = 10 / 2128 + 0.252 * (880 / 2128)
        raw_v = 1.0 - (708 / 1136 + 0.5 * (128 / 1136))
        self.overlay.computeOverlayIntersection.return_value = True, SimpleNamespace(
            vUVs=SimpleNamespace(v=[raw_u, raw_v]), fDistance=0.12)
        result = press.press(self.vr, "ASTAROT3", 0.252, 0.5, bounds=(0.08, 0.40, 0.42, 0.60))
        self.assertEqual(result.error, "")
        self.assertEqual(result.hit_uv, [0.252, 0.5])
        self.assertTrue(result.pressed)

    def test_dry_run_reports_a_miss_from_the_observed_pose_without_clicking(self):
        self.overlay.computeOverlayIntersection.return_value = False, None
        self.driver.read_pose.return_value = aim.from_quaternion([1, 2, 3], [1, 0, 0, 0])
        result = press.press(self.vr, "key", 0.5, 0.5, dry_run=True)
        params = self.overlay.computeOverlayIntersection.call_args.args[1]
        self.assertEqual((params.vSource, params.vDirection), ((1, 2, 3), (0, 0, -1)))
        self.assertFalse(result.hit)
        self.assertFalse(result.pressed)
        self.driver.send.assert_called_once_with("connect right")
        self.driver.click.assert_not_called()

    def test_a_size_steamvr_gives_at_the_second_call_is_the_one_aimed_with(self):
        self.overlay.getOverlayTextureSize.side_effect = [LookupError("InvalidTexture"), (400, 100)]
        self.assertEqual(press.press(self.vr, "key", 0, 1, dry_run=True).target_m, [-1, -0.5, 0])

    def test_texels_twice_as_wide_as_tall_halve_the_height(self):
        self.overlay.getOverlayTexelAspect.return_value = 2.0
        self.assertEqual(press.press(self.vr, "key", 0, 1, dry_run=True).target_m, [-1, -0.25, 0])

    def test_an_empty_texture_is_taken_for_square(self):
        self.overlay.getOverlayTextureSize.return_value = (0, 100)
        self.assertEqual(press.press(self.vr, "key", 0, 1, dry_run=True).target_m, [-1, -1, 0])

    def test_without_a_size_the_whole_texture_not_the_shown_part_is_taken_for_square(self):
        self.overlay.getOverlayTextureSize.side_effect = RuntimeError()
        for u_max, bottom in ((1, -1), (0.5, -2)):
            with self.subTest(u_max=u_max):
                self.overlay.getOverlayTextureBounds.return_value = SimpleNamespace(uMin=0, uMax=u_max, vMin=0, vMax=1)
                self.assertEqual(press.press(self.vr, "key", 0, 1, dry_run=True).target_m, [-1, bottom, 0])

    def test_missing_or_untracked_overlay_does_not_connect(self):
        self.overlay.findOverlay.side_effect = [LookupError("missing"), 1]
        self.world.return_value = None
        self.assertIn("not found", press.press(self.vr, "key", 0, 0).error)
        self.assertIn("no pose", press.press(self.vr, "key", 0, 0).error)
        self.driver.send.assert_not_called()

    def test_untracked_controller_does_not_click(self):
        self.driver.read_pose.return_value = None
        self.assertIn("no valid pose", press.press(self.vr, "key", 0, 0).error)
        self.overlay.computeOverlayIntersection.assert_not_called()
        self.driver.send.assert_called_once_with("connect right")
        self.driver.click.assert_not_called()

    def test_dashboard_blocks_before_intersection(self):
        self.overlay.isDashboardVisible.return_value = True
        result = press.press(self.vr, "key", 0, 0)
        self.overlay.computeOverlayIntersection.assert_not_called()
        self.assertIn("do not have input", result.error)
        self.driver.send.assert_called_once_with("connect right")
        self.driver.click.assert_not_called()

    def test_missing_expected_overlay_does_not_connect_or_move_controller(self):
        self.overlay.findOverlay.side_effect = lambda k: 1 if k == "key" else (_ for _ in ()).throw(LookupError("UnknownOverlay"))
        for kwargs in ({"expect_visible": "MISSING"}, {"expect_hidden": "MISSING"}):
            with self.subTest(**kwargs):
                result = press.press(self.vr, "key", 0, 0, **kwargs)
                self.assertIn("expected overlay", result.error)
                self.assertIn("not found", result.error)
                self.assertFalse(result.pressed)
        self.driver.send.assert_not_called()
        self.driver.set_pose.assert_not_called()
        self.driver.click.assert_not_called()

    def test_aim_requires_the_original_overlay_after_moving_and_hovering(self):
        for change in (LookupError("UnknownOverlay"), 2):
            for dry_run, handles in ((True, [1, change]), (True, [1, 1, change]), (False, [1, change]),
                                     (False, [1, 1, change]), (False, [1, 1, 1, change]),
                                     (False, [1, 1, 1, 1, change])):
                with self.subTest(dry_run=dry_run, handles=handles):
                    self.overlay.findOverlay.side_effect = handles
                    result = press.press(self.vr, "key", 0, 1, dry_run=dry_run)
                    self.assertIn("disappeared or was replaced", result.error)
                    self.assertFalse(result.hit)
                    self.assertFalse(result.on_target)
                    self.assertIsNone(result.hit_uv)
                    self.assertFalse(result.pressed)
                    self.driver.click.assert_not_called()

    def test_losing_the_expected_panel_before_click_stops_the_press(self):
        self.overlay.findOverlay.side_effect = [1, 2, 1, 3]
        result = press.press(self.vr, "key", 0, 1, expect_hidden="PANEL")
        self.assertIn("replaced", result.error)
        self.assertIsNone(result.before_visible)
        self.assertFalse(result.pressed)
        self.driver.click.assert_not_called()

    def test_losing_the_panel_after_click_is_not_a_successful_hide(self):
        self.driver.click.return_value = 0.0
        press.time.monotonic.return_value = 0.5
        for change in (3, LookupError("UnknownOverlay")):
            with self.subTest(change=change):
                self.driver.click.reset_mock()
                panel = mock.Mock(side_effect=[2, 2, 2, change])
                self.overlay.findOverlay.side_effect = lambda key: 1 if key == "key" else panel()
                self.overlay.isOverlayVisible.side_effect = [True, True, True, True, False]
                result = press.press(self.vr, "key", 0, 1, expect_hidden="PANEL")
                self.assertIn("PANEL", result.error)
                self.assertTrue(result.to_dict()["pressed"])
                self.assertTrue(result.before_visible)
                self.assertIsNone(result.after_visible)
                self.driver.click.assert_called_once()

    def test_expect_visible_succeeds_when_panel_appears_after_click(self):
        self.overlay.findOverlay.side_effect = lambda k: 1 if k == "key" else 2
        panel_states = iter([False, False, True])
        self.overlay.isOverlayVisible.side_effect = lambda h: True if h == 1 else next(panel_states)
        self.driver.click.return_value = 0.0
        press.time.monotonic.return_value = 0.5
        result = press.press(self.vr, "key", 0, 1, expect_visible="PANEL")
        self.assertEqual(result.error, "")
        self.assertTrue(result.pressed)
        self.assertFalse(result.before_visible)
        self.assertTrue(result.after_visible)
