"""Window enumeration and capture with stand-ins for Xlib and GDI."""

import ctypes
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath.core import window_capture as capture


class XWindowTest(unittest.TestCase):
    def setUp(self):
        self.x = self.enterContext(mock.patch.object(capture, "_XDisplay")).return_value.__enter__.return_value
        self.x.attributes.return_value = SimpleNamespace(map_state=2, width=1, height=2)

    def test_looks_inside_frames_and_distinguishes_hidden_and_unmapped(self):
        self.x.atom.return_value = 99
        self.x.lib.XDefaultRootWindow.return_value = 1
        self.x.children.side_effect = {1: [2, 3], 2: [4]}.get
        self.x.text.side_effect = {4: "VR View", 3: "Other"}.get
        props = {(4, "_NET_WM_PID"): [42], (3, "WM_STATE"): [3]}
        self.x.cardinals.side_effect = lambda window, prop: props.get((window, prop), [])
        self.x.attributes.side_effect = [SimpleNamespace(map_state=2), None]
        with mock.patch.object(capture.host, "process_path", return_value=Path("vrmonitor")):
            self.assertEqual(capture._x11_windows(), [
                capture.Window(4, 42, "vrmonitor.exe", "VR View", True, False),
                capture.Window(3, 0, "", "Other", False, True)])

    def test_a_minimized_window_is_visible_as_on_windows_and_a_hidden_one_is_not(self):
        """Window managers unmap a minimized window, so `view open` took the VR View for closed and restarted SteamVR."""
        self.x.atom.return_value = 99
        self.x.lib.XDefaultRootWindow.return_value = 1
        self.x.children.return_value = [2]
        self.x.text.return_value = "VR View"
        for state, mapped, seen in (({"WM_STATE": [3]}, 0, (True, True)), ({"_NET_WM_STATE": [99]}, 0, (True, True)),
                                    ({"_NET_WM_STATE": [99]}, 2, (True, True)), ({"WM_STATE": [1]}, 2, (True, False)),
                                    ({"WM_STATE": [0]}, 0, (False, False)), ({}, 1, (False, False))):
            with self.subTest(state=state, mapped=mapped):
                self.x.cardinals.side_effect = lambda window, prop: state.get(prop, [])
                self.x.attributes.return_value = SimpleNamespace(map_state=mapped)
                window, = capture._x11_windows()
                self.assertEqual((window.visible, window.minimized), seen)

    def test_missing_unmapped_and_zero_size_never_read_pixels(self):
        for attrs, error in [(None, "gone"), (SimpleNamespace(map_state=0), "not shown"),
                             (SimpleNamespace(map_state=2, width=0, height=2), "not shown")]:
            with self.subTest(attrs=attrs), self.assertRaisesRegex(OSError, error):
                self.x.attributes.return_value = attrs
                capture._x11_capture(7)
        self.x.lib.XGetImage.assert_not_called()

    def test_missing_image_and_unsupported_depth(self):
        image = SimpleNamespace(contents=SimpleNamespace(bits_per_pixel=16))
        self.x.lib.XGetImage.side_effect = [None, image]
        with self.assertRaisesRegex(OSError, "XGetImage failed"):
            capture._x11_capture(7)
        with self.assertRaisesRegex(OSError, "16 bits"):
            capture._x11_capture(7)
        self.x.lib.XDestroyImage.assert_called_once_with(image)

    def test_big_endian_image_with_row_padding(self):
        data = ctypes.create_string_buffer(bytes(range(16)))
        image = self.x.lib.XGetImage.return_value
        image.contents = SimpleNamespace(bits_per_pixel=32, width=1, height=2, bytes_per_line=8,
                                         data=data, byte_order=1)
        self.assertEqual(capture._x11_capture(7), (1, 2, bytes([1, 2, 3, 255, 9, 10, 11, 255])))
        self.x.lib.XDestroyImage.assert_called_once_with(image)


class GdiTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(capture.host, "WINDOWS", True))
        self.user = self.enterContext(mock.patch.object(capture, "user32"))
        self.gdi = self.enterContext(mock.patch.object(capture, "gdi32"))
        self.enterContext(mock.patch.object(ctypes, "get_last_error", return_value=0, create=True))

        def rect(hwnd, out):
            out._obj.right = out._obj.bottom = 1
            return True

        self.user.GetClientRect.side_effect = rect

    def test_undefined_alpha_becomes_opaque(self):
        def read(dc, bitmap, start, height, data, info, usage):
            data[:] = [3, 2, 1, 0]
            return 1

        self.gdi.GetDIBits.side_effect = read
        self.assertEqual(capture.capture_client(5), (1, 1, bytes([1, 2, 3, 255])))

    def test_failed_print_releases_bitmap_and_both_contexts(self):
        self.user.PrintWindow.return_value = False
        with self.assertRaisesRegex(OSError, "PrintWindow failed"):
            capture.capture_client(5)
        self.gdi.GetDIBits.assert_not_called()
        self.gdi.DeleteObject.assert_called_once_with(self.gdi.CreateCompatibleBitmap.return_value)
        self.gdi.DeleteDC.assert_called_once_with(self.gdi.CreateCompatibleDC.return_value)
        self.user.ReleaseDC.assert_called_once_with(5, self.user.GetDC.return_value)

    def test_failed_get_dc_raises_without_creating_gdi_objects(self):
        self.user.GetDC.return_value = 0
        with self.assertRaisesRegex(OSError, "GetDC failed"):
            capture.capture_client(5)
        self.gdi.CreateCompatibleDC.assert_not_called()
        self.gdi.CreateCompatibleBitmap.assert_not_called()
        self.gdi.SelectObject.assert_not_called()
        self.user.PrintWindow.assert_not_called()
        self.gdi.DeleteObject.assert_not_called()
        self.gdi.DeleteDC.assert_not_called()
        self.user.ReleaseDC.assert_not_called()

    def test_failed_compatible_dc_releases_window_dc(self):
        self.gdi.CreateCompatibleDC.return_value = 0
        with self.assertRaisesRegex(OSError, "CreateCompatibleDC failed"):
            capture.capture_client(5)
        self.gdi.CreateCompatibleBitmap.assert_not_called()
        self.gdi.SelectObject.assert_not_called()
        self.user.PrintWindow.assert_not_called()
        self.gdi.DeleteObject.assert_not_called()
        self.gdi.DeleteDC.assert_not_called()
        self.user.ReleaseDC.assert_called_once_with(5, self.user.GetDC.return_value)

    def test_failed_bitmap_releases_both_contexts(self):
        self.gdi.CreateCompatibleBitmap.return_value = 0
        with self.assertRaisesRegex(OSError, "CreateCompatibleBitmap failed"):
            capture.capture_client(5)
        self.gdi.SelectObject.assert_not_called()
        self.user.PrintWindow.assert_not_called()
        self.gdi.DeleteObject.assert_not_called()
        self.gdi.DeleteDC.assert_called_once_with(self.gdi.CreateCompatibleDC.return_value)
        self.user.ReleaseDC.assert_called_once_with(5, self.user.GetDC.return_value)

    def test_failed_select_object_releases_bitmap_and_both_contexts(self):
        self.gdi.SelectObject.return_value = 0
        with self.assertRaisesRegex(OSError, "SelectObject failed"):
            capture.capture_client(5)
        self.user.PrintWindow.assert_not_called()
        self.gdi.SelectObject.assert_called_once_with(
            self.gdi.CreateCompatibleDC.return_value, self.gdi.CreateCompatibleBitmap.return_value)
        self.gdi.DeleteObject.assert_called_once_with(self.gdi.CreateCompatibleBitmap.return_value)
        self.gdi.DeleteDC.assert_called_once_with(self.gdi.CreateCompatibleDC.return_value)
        self.user.ReleaseDC.assert_called_once_with(5, self.user.GetDC.return_value)
