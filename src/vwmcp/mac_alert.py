"""Read macOS window metadata without sending an Apple Event to Vectorworks."""

from __future__ import annotations

import ctypes as c
import plistlib
import re
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from functools import lru_cache
from pathlib import Path


def _function(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


@lru_cache(maxsize=None)
def _framework(name):
    return c.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def _mac_windows() -> list[dict]:
    cg = _framework("CoreGraphics")
    cf = _framework("CoreFoundation")
    pointer = c.c_void_p
    release = _function(cf, "CFRelease", None, pointer)
    copy_windows = _function(cg, "CGWindowListCopyWindowInfo", pointer, c.c_uint32, c.c_uint32)
    plist_data = _function(cf, "CFPropertyListCreateData", pointer, pointer, pointer, c.c_long,
                           c.c_ulong, pointer)
    data_size = _function(cf, "CFDataGetLength", c.c_long, pointer)
    data_bytes = _function(cf, "CFDataGetBytePtr", pointer, pointer)
    windows = copy_windows((1 << 0) | (1 << 4), 0)  # On-screen windows, excluding desktop elements.
    if not windows:
        return []
    try:
        data = plist_data(None, windows, 200, 0, None)  # Binary property list format.
        if not data:
            return []
        try:
            return plistlib.loads(c.string_at(data_bytes(data), data_size(data)))
        finally:
            release(data)
    finally:
        release(windows)


def _has_alert_text(pid: int) -> bool:
    # Generic "Vectorworks" dialogs can look identical in CoreGraphics.
    # Accessibility can confirm the text if permission is already granted.
    ax = _framework("ApplicationServices")
    if not _function(ax, "AXIsProcessTrusted", c.c_bool)():
        return False
    cf = _framework("CoreFoundation")
    pointer = c.c_void_p
    use_utf8 = 0x08000100
    app_element = _function(ax, "AXUIElementCreateApplication", pointer, c.c_int)
    timeout = _function(ax, "AXUIElementSetMessagingTimeout", c.c_int, pointer, c.c_float)
    copy_attr = _function(ax, "AXUIElementCopyAttributeValue", c.c_int, pointer, pointer,
                          c.POINTER(pointer))
    make_string = _function(cf, "CFStringCreateWithCString", pointer, pointer, c.c_char_p, c.c_uint32)
    get_string = _function(cf, "CFStringGetCString", c.c_bool, pointer, c.c_char_p, c.c_long, c.c_uint32)
    type_id = _function(cf, "CFGetTypeID", c.c_ulong, pointer)
    string_type = _function(cf, "CFStringGetTypeID", c.c_ulong)()
    array_type = _function(cf, "CFArrayGetTypeID", c.c_ulong)()
    get_count = _function(cf, "CFArrayGetCount", c.c_long, pointer)
    get_at = _function(cf, "CFArrayGetValueAtIndex", pointer, pointer, c.c_long)
    release = _function(cf, "CFRelease", None, pointer)
    deadline = time.monotonic() + 0.3

    def attribute(element, name):
        if time.monotonic() >= deadline:
            return None
        key = make_string(None, name, use_utf8)
        if not key:
            return None
        try:
            value = pointer()
            return value.value if copy_attr(element, key, c.byref(value)) == 0 else None
        finally:
            release(key)

    def strings(element):
        for name in (b"AXTitle", b"AXValue", b"AXDescription"):
            value = attribute(element, name)
            if not value:
                continue
            try:
                buffer = c.create_string_buffer(1024)
                if type_id(value) == string_type and get_string(value, buffer, len(buffer), use_utf8):
                    yield buffer.value.decode("utf-8", "replace").strip().casefold()
            finally:
                release(value)

    def search(element, name, depth):
        elements = attribute(element, name)
        if not elements:
            return False
        try:
            if type_id(elements) != array_type:
                return False
            for index in range(min(get_count(elements), 20)):
                if time.monotonic() >= deadline:
                    return False
                child = get_at(elements, index)
                if not child or timeout(child, 0.05) != 0:
                    continue
                labels = tuple(strings(child))
                if any(text == "script errors" or "a script error has occurred" in text
                       or "refer to the file error output" in text for text in labels):
                    return True
                nested = b"AXChildren"
                if name == b"AXWindows" and labels and "vectorworks" not in labels:
                    nested = b"AXSheets"
                if depth and search(child, nested, depth - 1):
                    return True
            return False
        finally:
            release(elements)

    target = app_element(pid)
    if not target:
        return False
    try:
        if timeout(target, 0.05) != 0:
            return False
        return search(target, b"AXWindows", 2)
    finally:
        release(target)


def _matches_alert(windows: list[dict], app: str, app_pid: Callable[[], int | None],
                   alert_text: Callable[[int], bool]) -> bool:
    generic_dialog_pid = None
    for window in windows:
        owner = window.get("kCGWindowOwnerName")
        title = (window.get("kCGWindowName") or "").strip().casefold()
        if owner not in (app, "Vectorworks") or title not in ("vectorworks", "script errors"):
            continue
        bounds = window.get("kCGWindowBounds", {})
        if (window.get("kCGWindowLayer") not in (0, 8)
                or not 0 < bounds.get("Width", 0) < 700
                or not 0 < bounds.get("Height", 0) <= 300):
            continue
        pid = window.get("kCGWindowOwnerPID")
        if owner != app and (pid is None or pid != app_pid()):
            continue
        if title == "script errors":
            return True
        if pid:
            generic_dialog_pid = pid
    return bool(generic_dialog_pid and alert_text(generic_dialog_pid))


def has_script_error_alert(app: str, app_pid: Callable[[], int | None]) -> bool:
    if sys.platform != "darwin":
        return False
    # Local diagnostics can be unavailable. Keep the existing trigger path.
    with suppress(OSError, AttributeError, ValueError, plistlib.InvalidFileException):
        return _matches_alert(_mac_windows(), app, app_pid, _has_alert_text)
    return False


def read_error_output(app: str, uptime: float) -> str | None:
    """Return the latest bounded error message from the current app session."""
    year = re.search(r"\b20\d{2}$", app)
    if year is None:
        return None
    path = Path.home() / "Library/Application Support/Vectorworks" / year[0] / "Error Output"
    try:
        if path.stat().st_mtime < time.time() - uptime - 2:
            return None
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - 8192))
            tail = stream.read(8192).decode("utf-8", "replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        if line.startswith("Error:"):
            return line.removeprefix("Error:").strip()[:300] or None
    return None
