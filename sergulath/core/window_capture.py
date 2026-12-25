"""Capture a desktop window's client area: on Windows with PrintWindow, on Linux from the X
server with Xlib (no extra packages either way).

Used for SteamVR's VR View, which vrmonitor draws from the compositor's mirror texture: what
it shows includes overlays, but not the screens a standalone headset draws on its own side; and
for the virtual headset's window ("Headset Window", the null driver's, drawn by vrcompositor).

On Linux both are X11 windows, also on a Wayland desktop (through XWayland): SteamVR's Qt has
only the xcb platform, and vrcompositor-launcher.sh sets SDL_VIDEODRIVER=x11. They are found by
their _NET_WM_PID and read with XGetImage, which needs no screen-capture permission and, under
XWayland, also works while other windows cover them. A native Wayland window cannot be read this
way (Wayland gives no client another's pixels without a portal's consent dialog).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from ctypes import wintypes
from dataclasses import dataclass

from . import host

UNSUPPORTED = ("it reads desktop windows through Win32 (EnumWindows, PrintWindow) on Windows and the X server "
               "(Xlib; XWayland on a Wayland desktop) on Linux")
WINDOWS_ONLY = UNSUPPORTED  # the old name, kept for callers

user32 = ctypes.WinDLL("user32", use_last_error=True) if hasattr(ctypes, "WinDLL") else None
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True) if hasattr(ctypes, "WinDLL") else None
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if hasattr(ctypes, "WinDLL") else None

PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2  # also captures DirectX content (Windows 8.1 and later)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass
class Window:
    hwnd: int
    pid: int
    process: str
    title: str
    visible: bool  # also when minimized, as Windows has it
    minimized: bool


def full_process_path(pid: int) -> str:
    """The executable path of a process, or "" when it cannot be read."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _process_name(pid: int) -> str:
    return full_process_path(pid).rsplit("\\", 1)[-1].lower()


def require_supported(feature: str = "capturing a window") -> None:
    """Windows always; Linux when an X server (or XWayland) and libX11 are there."""
    if host.WINDOWS:
        return
    if not host.LINUX:
        raise host.NotSupportedHere(feature, UNSUPPORTED)
    if not os.environ.get("DISPLAY"):
        raise host.NotSupportedHere(feature, "no X display (DISPLAY is not set): SteamVR's windows are X11 windows, "
                                             "on a Wayland desktop through XWayland")
    _xlib()


def windows(process: str | None = None) -> list[Window]:
    """Top-level windows, optionally only those of one process (by exe name, compared as
    `host.normalize` spells it, so "vrmonitor.exe" also finds Linux's vrmonitor)."""
    require_supported("finding desktop windows")
    if not host.WINDOWS:
        found = _x11_windows()
        return [w for w in found if not process or w.process == host.normalize(process)]
    found: list[Window] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = _process_name(pid.value)
        if process and name != process.lower():
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        found.append(Window(int(hwnd), pid.value, name, title.value,
                            bool(user32.IsWindowVisible(hwnd)), bool(user32.IsIconic(hwnd))))
        return True

    user32.EnumWindows(proto(visit), 0)
    return found


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def capture_client(hwnd: int) -> tuple[int, int, bytes]:
    """The window's client area as (width, height, RGBA bytes). Works while other windows cover it."""
    require_supported()
    if not host.WINDOWS:
        return _x11_capture(hwnd)
    # Per-monitor DPI awareness, so a scaled display gives the window's real pixels.
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise OSError(ctypes.get_last_error(), "GetClientRect failed")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        raise OSError(0, "the window has no client area (minimized?)")
    window_dc = user32.GetDC(hwnd)
    if not window_dc:
        raise OSError(ctypes.get_last_error(), "GetDC failed")
    memory_dc = bitmap = old = None
    try:
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        if not memory_dc:
            raise OSError(ctypes.get_last_error(), "CreateCompatibleDC failed")
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        if not bitmap:
            raise OSError(ctypes.get_last_error(), "CreateCompatibleBitmap failed")
        old = gdi32.SelectObject(memory_dc, bitmap)
        if not old:
            raise OSError(ctypes.get_last_error(), "SelectObject failed")
        if not user32.PrintWindow(hwnd, memory_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            raise OSError(ctypes.get_last_error(), "PrintWindow failed")
        header = _BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bgra = (ctypes.c_uint8 * (width * height * 4))()
        if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, bgra, ctypes.byref(header), 0):
            raise OSError(ctypes.get_last_error(), "GetDIBits failed")
    finally:
        if old:
            gdi32.SelectObject(memory_dc, old)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)
    data = bytearray(bgra)
    data[0::4], data[2::4] = data[2::4], data[0::4]  # BGRA -> RGBA
    data[3::4] = b"\xff" * (width * height)  # GDI leaves alpha undefined
    return width, height, bytes(data)


# ---- Linux: the X server through Xlib -------------------------------------------------------

class _XWindowAttributes(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


class _XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int), ("format", ctypes.c_int),
                ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int), ("bitmap_unit", ctypes.c_int),
                ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
                ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int), ("red_mask", ctypes.c_ulong),
                ("green_mask", ctypes.c_ulong), ("blue_mask", ctypes.c_ulong)]


_X_IS_VIEWABLE = 2
_X_ICONIC_STATE = 3
_X_ZPIXMAP = 2
_X_ALL_PLANES = 0xFFFFFFFFFFFFFFFF
_X_ANY_PROPERTY_TYPE = 0
_X_LSB_FIRST = 0
_XLIB = None
# Xlib's default error handler ends the process; a window that closes while it is read is normal.
_X_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda display, event: 0)


def _xlib():
    global _XLIB
    if _XLIB is not None:
        return _XLIB
    name = ctypes.util.find_library("X11") or "libX11.so.6"
    try:
        lib = ctypes.CDLL(name)
    except OSError as e:
        raise host.NotSupportedHere("capturing a window", f"libX11 could not be loaded ({e})") from e
    Display, Window, Atom = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong
    lib.XOpenDisplay.argtypes, lib.XOpenDisplay.restype = [ctypes.c_char_p], Display
    lib.XCloseDisplay.argtypes = [Display]
    lib.XDefaultRootWindow.argtypes, lib.XDefaultRootWindow.restype = [Display], Window
    lib.XInternAtom.argtypes, lib.XInternAtom.restype = [Display, ctypes.c_char_p, ctypes.c_int], Atom
    lib.XQueryTree.argtypes = [Display, Window, ctypes.POINTER(Window), ctypes.POINTER(Window),
                               ctypes.POINTER(ctypes.POINTER(Window)), ctypes.POINTER(ctypes.c_uint)]
    lib.XGetWindowProperty.argtypes = [Display, Window, Atom, ctypes.c_long, ctypes.c_long, ctypes.c_int, Atom,
                                       ctypes.POINTER(Atom), ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                       ctypes.POINTER(ctypes.c_void_p)]
    lib.XGetWindowAttributes.argtypes = [Display, Window, ctypes.POINTER(_XWindowAttributes)]
    lib.XGetImage.argtypes = [Display, Window, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                              ctypes.c_ulong, ctypes.c_int]
    lib.XGetImage.restype = ctypes.POINTER(_XImage)
    lib.XDestroyImage.argtypes = [ctypes.POINTER(_XImage)]
    lib.XFree.argtypes = [ctypes.c_void_p]
    lib.XSync.argtypes = [Display, ctypes.c_int]
    lib.XSetErrorHandler(_X_ERROR_HANDLER)
    _XLIB = lib
    return lib


class _XDisplay:
    def __enter__(self):
        self.lib = _xlib()
        self.display = self.lib.XOpenDisplay(None)
        if not self.display:
            raise OSError(0, f"cannot open the X display {os.environ.get('DISPLAY')!r}")
        return self

    def __exit__(self, *exc):
        self.lib.XCloseDisplay(self.display)

    def atom(self, name: str) -> int:
        return self.lib.XInternAtom(self.display, name.encode(), 0)

    def prop(self, window: int, name: str, length: int = 1024) -> tuple[int, bytes, int]:
        """(format, data, item count) of a property, or (0, b"", 0) when it is not there."""
        actual, fmt, count, after, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        status = self.lib.XGetWindowProperty(self.display, window, self.atom(name), 0, length, 0, _X_ANY_PROPERTY_TYPE,
                                             ctypes.byref(actual), ctypes.byref(fmt), ctypes.byref(count),
                                             ctypes.byref(after), ctypes.byref(data))
        if status != 0 or not data.value:
            return 0, b"", 0
        try:
            # 32-bit items come as C longs; 8-bit items as bytes.
            size = count.value * (ctypes.sizeof(ctypes.c_long) if fmt.value == 32 else fmt.value // 8)
            return fmt.value, ctypes.string_at(data.value, size), count.value
        finally:
            self.lib.XFree(data)

    def cardinals(self, window: int, name: str) -> list[int]:
        fmt, data, count = self.prop(window, name)
        if fmt != 32:
            return []
        return list((ctypes.c_ulong * count).from_buffer_copy(data))

    def text(self, window: int) -> str | None:
        for name in ("_NET_WM_NAME", "WM_NAME"):
            fmt, data, _ = self.prop(window, name)
            if fmt == 8 and data:
                return data.decode("utf-8" if name == "_NET_WM_NAME" else "latin-1", "replace")
        return None

    def children(self, window: int) -> list[int]:
        root, parent = ctypes.c_ulong(), ctypes.c_ulong()
        kids, count = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not self.lib.XQueryTree(self.display, window, ctypes.byref(root), ctypes.byref(parent),
                                   ctypes.byref(kids), ctypes.byref(count)):
            return []
        try:
            return [kids[i] for i in range(count.value)]
        finally:
            if kids:
                self.lib.XFree(kids)

    def attributes(self, window: int) -> _XWindowAttributes | None:
        attrs = _XWindowAttributes()
        return attrs if self.lib.XGetWindowAttributes(self.display, window, ctypes.byref(attrs)) else None


def _x11_windows() -> list[Window]:
    """Top-level client windows (those with a title or a _NET_WM_PID), looking one level below a
    window manager's frame when there is one."""
    found: list[Window] = []
    names: dict[int, str] = {}
    with _XDisplay() as x:
        hidden = x.atom("_NET_WM_STATE_HIDDEN")

        def visit(window: int, depth: int) -> None:
            pid = (x.cardinals(window, "_NET_WM_PID") or [0])[0]
            title = x.text(window)
            if title is None and not pid:
                if depth < 2:
                    for child in x.children(window):
                        visit(child, depth + 1)
                return
            attrs = x.attributes(window)
            minimized = hidden in x.cardinals(window, "_NET_WM_STATE") or \
                (x.cardinals(window, "WM_STATE") or [0])[0] == _X_ICONIC_STATE
            if pid and pid not in names:
                path = host.process_path(pid)
                names[pid] = host.normalize(path.name) if path else ""
            found.append(Window(int(window), int(pid), names.get(pid, ""), title or "",
                                bool(attrs and (attrs.map_state == _X_IS_VIEWABLE or minimized)), minimized))

        for top in x.children(x.lib.XDefaultRootWindow(x.display)):
            visit(top, 1)
    return found


def bgrx_to_rgba(data: bytes, width: int, height: int, stride: int, msb_first: bool = False) -> bytes:
    """32-bit X pixels (B, G, R, X in memory on a little-endian server) to RGBA with full alpha."""
    rows = b"".join(data[y * stride:y * stride + 4 * width] for y in range(height)) if stride != 4 * width else data[:4 * width * height]
    out = bytearray(rows)
    if msb_first:  # X, R, G, B in memory
        out[0::4], out[1::4], out[2::4] = rows[1::4], rows[2::4], rows[3::4]
    else:
        out[0::4], out[2::4] = rows[2::4], rows[0::4]
    out[3::4] = b"\xff" * (width * height)
    return bytes(out)


def _x11_capture(window: int) -> tuple[int, int, bytes]:
    with _XDisplay() as x:
        attrs = x.attributes(window)
        if attrs is None:
            raise OSError(0, "the window is gone")
        if attrs.map_state != _X_IS_VIEWABLE or attrs.width <= 0 or attrs.height <= 0:
            raise OSError(0, "the window is not shown (unmapped or minimized?)")
        image = x.lib.XGetImage(x.display, window, 0, 0, attrs.width, attrs.height, _X_ALL_PLANES, _X_ZPIXMAP)
        if not image:
            raise OSError(0, "XGetImage failed")
        try:
            img = image.contents
            if img.bits_per_pixel != 32:
                raise OSError(0, f"unsupported X pixel format: {img.bits_per_pixel} bits per pixel")
            data = ctypes.string_at(img.data, img.bytes_per_line * img.height)
            return img.width, img.height, bgrx_to_rgba(data, img.width, img.height, img.bytes_per_line,
                                                       img.byte_order != _X_LSB_FIRST)
        finally:
            x.lib.XDestroyImage(image)


def is_blank(rgba: bytes, width: int = 0, skip_top_rows: int = 0, every_pixel: bool = False) -> bool:
    """True when every sampled pixel has the same colour (a black, grey or empty capture).

    `skip_top_rows` (with the image's `width`) leaves out a band at the top, such as the VR View's
    own toolbar, which vrmonitor draws over the mirror even when the mirror is empty.
    `every_pixel` looks at all of them: in a small image the samples can miss a line of text.
    """
    start = 4 * width * skip_top_rows if width else 0
    body = rgba[start:]
    step = max(1, len(body) // 4 // 50_000)
    stride = 1 if every_pixel else 97 * step
    return len(set(body[i:i + 3] for i in range(0, len(body), 4 * stride))) <= 1


# The VR View's toolbar (menu, "dock", "full screen") covers about the top 6% of the window;
# 10% leaves a margin for display scaling.
VR_VIEW_TOOLBAR_SHARE = 0.10


def vr_view_is_blank(rgba: bytes, width: int, height: int) -> bool:
    """Whether the VR View shows nothing below its toolbar: the empty grey it shows while the
    headset is not tracking, or black."""
    return is_blank(rgba, width, int(height * VR_VIEW_TOOLBAR_SHARE + 0.5))
