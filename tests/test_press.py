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
        self.vr = mock.Mock()
        self.vr.error_code.OverlayError = LookupError
        self.vr.VROverlayIntersectionParams_t = SimpleNamespace
        self.vr.HmdVector3_t = lambda *values: values
        self.overlay = self.vr.IVROverlay.return_value
        self.overlay.getOverlayWidthInMeters.return_value = 2
        self.overlay.getOverlayTextureSize.return_value = (400, 100)
        self.overlay.getOverlayTextureBounds.return_value = SimpleNamespace(uMin=0, uMax=0.5, vMin=1, vMax=0)
        self.overlay.isDashboardVisible.return_value = False
        hit = SimpleNamespace(vUVs=SimpleNamespace(v=[0.123456, 0.75]), fDistance=0.123456)
        self.overlay.computeOverlayIntersection.return_value = True, hit

    def test_cropped_inverted_bounds_and_left_hand_click(self):
        result = press.press(self.vr, "key", 0, 1, hand="left")
        self.assertEqual(result.target_m, [-1, -0.5, 0])
        self.assertEqual((result.hit_uv, result.hit_distance_m), ([0.1235, 0.75], 0.1235))
        self.assertTrue(result.pressed)
        self.assertEqual(self.driver.send.call_args_list, [
            mock.call("connect left"), mock.call("button left trigger 1"), mock.call("button left trigger 0")])

    def test_dry_run_reports_a_miss_from_the_observed_pose_without_clicking(self):
        self.overlay.computeOverlayIntersection.return_value = False, None
        self.driver.read_pose.return_value = aim.from_quaternion([1, 2, 3], [1, 0, 0, 0])
        result = press.press(self.vr, "key", 0.5, 0.5, dry_run=True)
        params = self.overlay.computeOverlayIntersection.call_args.args[1]
        self.assertEqual((params.vSource, params.vDirection), ((1, 2, 3), (0, 0, -1)))
        self.assertFalse(result.hit)
        self.assertFalse(result.pressed)
        self.driver.send.assert_called_once_with("connect right")

    def test_raw_pixels_and_empty_bounds_fall_back_to_square(self):
        self.overlay.getOverlayTextureSize.side_effect = [RuntimeError(), (0, 100)]
        for _ in range(2):
            self.assertEqual(press.overlay_size(self.overlay, 1), (2, 2))

    def test_missing_or_untracked_overlay_does_not_connect(self):
        self.overlay.findOverlay.side_effect = [LookupError("missing"), 1]
        self.world.return_value = None
        self.assertIn("not found", press.press(self.vr, "key", 0, 0).error)
        self.assertIn("no pose", press.press(self.vr, "key", 0, 0).error)
        self.driver.send.assert_not_called()

    def test_untracked_controller_does_not_click(self):
        self.driver.read_pose.return_value = None
        self.assertIn("no pose", press.press(self.vr, "key", 0, 0).error)
        self.overlay.computeOverlayIntersection.assert_not_called()
        self.driver.send.assert_called_once_with("connect right")

    def test_dashboard_blocks_even_a_confirmed_hit(self):
        self.overlay.isDashboardVisible.return_value = True
        result = press.press(self.vr, "key", 0, 0)
        self.assertTrue(result.hit)
        self.assertIn("dashboard", result.error)
        self.driver.send.assert_called_once_with("connect right")
