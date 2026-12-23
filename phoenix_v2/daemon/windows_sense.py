"""Native Windows 11 OS Sense & Screen-Capture Exclusion Module (0 VRAM, pure Win32/WinRT).

Brings native OS connections inspired by Dynamic-Island-for-Windows directly into PHOENIX v2:
  1. WDA_EXCLUDEFROMCAPTURE (0x11): hides Phoenix's Dynamic Island window from ALL screen
     captures (mss, MirageDriver, Liquid-Fusion-VL-2B) while staying 100% visible to the user.
  2. Fullscreen / Gaming / Presentation Detection: SHQueryUserNotificationState + foreground
     monitor coverage check so Phoenix never steals focus during games, lectures, or videos.
  3. Windows 11 Do Not Disturb (Focus Assist) Detection: ntdll.NtQueryWnfStateData on
     kWnfQuietHoursActiveProfileChanged (0xD83063EA3BF1C75).
  4. Bluetooth Device Battery %: SetupAPI PKEY_Bluetooth_Battery on BTHENUM devnodes
     (exact same property Windows Settings displays for classic headphones/earbuds/controllers).
  5. Privacy-Safe Clipboard Inspection: respects ExcludeClipboardContentFromMonitorProcessing,
     Clipboard Viewer Ignore, and CanIncludeInClipboardHistory == 0 (never reads passwords).
  6. Multi-App Media Control (SMTC when winrt.windows.media.control is installed, with instant
     hardware media-key fallback).
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes as wt
import os
from typing import Any, Optional

IS_WINDOWS = os.name == "nt"

# Win32 constants
WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

# Windows Notification Facility (WNF) Focus Assist / Do Not Disturb state name
K_WNF_QUIET_HOURS_ACTIVE_PROFILE_CHANGED = 0xD83063EA3BF1C75

# SetupAPI constants for Bluetooth battery %
DIGCF_PRESENT = 0x00000002
DIGCF_ALLCLASSES = 0x00000004
SPDRP_DEVICEDESC = 0x00000000
SPDRP_FRIENDLYNAME = 0x0000000C
DEVPROP_TYPE_BYTE = 0x00000003
DEVPROP_TYPE_UINT32 = 0x00000007
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_SHELL_IGNORE_CLASSES = frozenset({
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "windows.ui.core.corewindow",
})


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _DEVPROPKEY(ctypes.Structure):
    _fields_ = [
        ("fmtid", _GUID),
        ("pid", ctypes.c_uint32),
    ]


class _SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("ClassGuid", _GUID),
        ("DevInst", ctypes.c_uint32),
        ("Reserved", ctypes.c_void_p),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", ctypes.c_uint32),
    ]


# PKEY_Bluetooth_Battery = {104ea319-6ee2-4701-bd47-8ddbf425bbe5}, pid=2
_PKEY_BLUETOOTH_BATTERY = _DEVPROPKEY(
    fmtid=_GUID(
        0x104EA319,
        0x6EE2,
        0x4701,
        (ctypes.c_ubyte * 8)(0xBD, 0x47, 0x8D, 0xDB, 0xF4, 0x25, 0xBB, 0xE5),
    ),
    pid=2,
)


def exclude_window_from_capture(hwnd: int) -> bool:
    """Apply WDA_EXCLUDEFROMCAPTURE so screen captures & vision models never see this window."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
        user32.SetWindowDisplayAffinity.restype = wt.BOOL
        ok = bool(user32.SetWindowDisplayAffinity(wt.HWND(int(hwnd)), wt.DWORD(WDA_EXCLUDEFROMCAPTURE)))
        return ok
    except Exception:
        return False


def get_window_display_affinity(hwnd: int) -> int:
    """Query current Win32 display affinity flags for `hwnd` (0x11 == excluded from capture)."""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        user32 = ctypes.windll.user32
        user32.GetWindowDisplayAffinity.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user32.GetWindowDisplayAffinity.restype = wt.BOOL
        val = wt.DWORD(0)
        if user32.GetWindowDisplayAffinity(wt.HWND(int(hwnd)), ctypes.byref(val)):
            return int(val.value)
    except Exception:
        pass
    return 0


def restore_window_capture(hwnd: int) -> bool:
    """Restore normal screen-capture visibility (WDA_NONE) for `hwnd`."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
        user32.SetWindowDisplayAffinity.restype = wt.BOOL
        return bool(user32.SetWindowDisplayAffinity(wt.HWND(int(hwnd)), wt.DWORD(WDA_NONE)))
    except Exception:
        return False


def ensure_self_windows_excluded() -> list[int]:
    """Enforce WDA_EXCLUDEFROMCAPTURE on every visible top-level window owned by the current process."""
    if not IS_WINDOWS:
        return []
    modified: list[int] = []
    my_pid = os.getpid()
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) == my_pid and user32.IsWindowVisible(hwnd):
                if get_window_display_affinity(hwnd) != WDA_EXCLUDEFROMCAPTURE:
                    if exclude_window_from_capture(hwnd):
                        modified.append(int(hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return modified


class exclude_self_windows_during_capture:
    """Context manager: hides Phoenix windows ONLY during vision/OCR capture so user screenshots still work."""

    def __init__(self, settle_s: float = 0.04) -> None:
        self._settle_s = settle_s
        self._modified: list[int] = []

    def __enter__(self) -> "exclude_self_windows_during_capture":
        self._modified = ensure_self_windows_excluded()
        if self._modified and self._settle_s > 0:
            import time

            time.sleep(self._settle_s)
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        for hwnd in self._modified:
            restore_window_capture(hwnd)
        self._modified.clear()


def is_do_not_disturb() -> bool:
    """Query Windows 11 Do Not Disturb / Focus Assist via ntdll.NtQueryWnfStateData."""
    if not IS_WINDOWS:
        return False
    try:
        ntdll = ctypes.windll.ntdll
        ntdll.NtQueryWnfStateData.argtypes = [
            ctypes.POINTER(ctypes.c_uint64),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        ntdll.NtQueryWnfStateData.restype = ctypes.c_long

        state_name = ctypes.c_uint64(K_WNF_QUIET_HOURS_ACTIVE_PROFILE_CHANGED)
        change_stamp = ctypes.c_uint32(0)
        buf = (ctypes.c_ubyte * 128)()
        buf_size = ctypes.c_uint32(ctypes.sizeof(buf))

        status = ntdll.NtQueryWnfStateData(
            ctypes.byref(state_name),
            None,
            None,
            ctypes.byref(change_stamp),
            ctypes.byref(buf),
            ctypes.byref(buf_size),
        )
        if status != 0 or buf_size.value == 0:
            return False
        raw = bytes(buf[: buf_size.value])
        # Profile payload is a UTF-16LE string (e.g. "Microsoft.QuietMoments.PriorityOnly" / "AlarmsOnly")
        # or a non-zero profile byte when DND is active; empty / "Off" / all-zero means DND is off.
        try:
            decoded = raw.decode("utf-16le", errors="ignore").rstrip("\x00").strip().lower()
        except Exception:
            decoded = ""
        if decoded:
            if any(k in decoded for k in ("priority", "alarms", "quiet", "dnd", "game", "fullscreen")):
                return True
            if decoded in ("off", "none", "unrestricted"):
                return False
        # Fallback: first 4-byte integer non-zero
        if len(raw) >= 4:
            first_u32 = int.from_bytes(raw[:4], "little")
            return first_u32 in (1, 2)
        return False
    except Exception:
        return False


def is_fullscreen_or_busy() -> tuple[bool, str]:
    """Detect D3D fullscreen games, presentation mode, or borderless fullscreen apps."""
    if not IS_WINDOWS:
        return (False, "non_windows")
    try:
        shell32 = ctypes.windll.shell32
        state = ctypes.c_int(0)
        if shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0:
            if state.value == QUNS_RUNNING_D3D_FULL_SCREEN:
                return (True, "d3d_fullscreen")
            if state.value == QUNS_PRESENTATION_MODE:
                return (True, "presentation_mode")
    except Exception:
        pass

    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return (False, "no_foreground")

        # Ignore our own process windows
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == os.getpid():
            return (False, "self_foreground")

        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        if cls_buf.value.strip().lower() in _SHELL_IGNORE_CLASSES:
            return (False, "shell_window")

        win_rect = wt.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(win_rect)):
            return (False, "no_rect")

        hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return (False, "no_monitor")
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return (False, "no_monitor_info")

        m = mi.rcMonitor
        covers_monitor = (
            win_rect.left <= m.left + 2
            and win_rect.top <= m.top + 2
            and win_rect.right >= m.right - 2
            and win_rect.bottom >= m.bottom - 2
        )
        if covers_monitor:
            # Distinguish borderless fullscreen from a normal maximized window with caption/border
            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            if (style & WS_CAPTION) != WS_CAPTION:
                return (True, "borderless_fullscreen")
    except Exception:
        pass

    return (False, "normal")


def should_defer_focus_steal() -> tuple[bool, str]:
    """Return (True, reason) when Phoenix should NOT steal foreground focus (DND or fullscreen)."""
    if is_do_not_disturb():
        return (True, "do_not_disturb")
    fs, reason = is_fullscreen_or_busy()
    if fs:
        return (True, reason)
    return (False, "ok")


def get_bluetooth_batteries() -> list[dict[str, Any]]:
    """Read connected Bluetooth device battery % via SetupAPI PKEY_Bluetooth_Battery."""
    if not IS_WINDOWS:
        return []
    devices: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        setupapi = ctypes.windll.setupapi
        setupapi.SetupDiGetClassDevsW.argtypes = [
            ctypes.c_void_p,
            wt.LPCWSTR,
            wt.HWND,
            wt.DWORD,
        ]
        setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setupapi.SetupDiEnumDeviceInfo.argtypes = [
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(_SP_DEVINFO_DATA),
        ]
        setupapi.SetupDiEnumDeviceInfo.restype = wt.BOOL
        setupapi.SetupDiGetDevicePropertyW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            ctypes.POINTER(_DEVPROPKEY),
            ctypes.POINTER(wt.DWORD),
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(wt.DWORD),
            wt.DWORD,
        ]
        setupapi.SetupDiGetDevicePropertyW.restype = wt.BOOL
        setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            wt.DWORD,
            ctypes.POINTER(wt.DWORD),
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(wt.DWORD),
        ]
        setupapi.SetupDiGetDeviceRegistryPropertyW.restype = wt.BOOL
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        setupapi.SetupDiDestroyDeviceInfoList.restype = wt.BOOL

        hdev = setupapi.SetupDiGetClassDevsW(None, "BTHENUM", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
        if not hdev or hdev == INVALID_HANDLE_VALUE:
            return []

        try:
            idx = 0
            dev_info = _SP_DEVINFO_DATA()
            dev_info.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
            while setupapi.SetupDiEnumDeviceInfo(hdev, idx, ctypes.byref(dev_info)):
                idx += 1
                prop_type = wt.DWORD(0)
                batt_buf = (ctypes.c_ubyte * 16)()
                req_size = wt.DWORD(0)
                ok = setupapi.SetupDiGetDevicePropertyW(
                    hdev,
                    ctypes.byref(dev_info),
                    ctypes.byref(_PKEY_BLUETOOTH_BATTERY),
                    ctypes.byref(prop_type),
                    ctypes.byref(batt_buf),
                    ctypes.sizeof(batt_buf),
                    ctypes.byref(req_size),
                    0,
                )
                if not ok or req_size.value == 0:
                    continue
                if prop_type.value == DEVPROP_TYPE_BYTE:
                    pct = int(batt_buf[0])
                elif prop_type.value == DEVPROP_TYPE_UINT32 and req_size.value >= 4:
                    pct = int.from_bytes(bytes(batt_buf[:4]), "little")
                else:
                    pct = int(batt_buf[0])
                if not (0 <= pct <= 100):
                    continue

                name = ""
                for prop_id in (SPDRP_FRIENDLYNAME, SPDRP_DEVICEDESC):
                    nbuf = ctypes.create_unicode_buffer(256)
                    if setupapi.SetupDiGetDeviceRegistryPropertyW(
                        hdev,
                        ctypes.byref(dev_info),
                        prop_id,
                        None,
                        nbuf,
                        ctypes.sizeof(nbuf),
                        None,
                    ):
                        name = nbuf.value.strip()
                        if name:
                            break
                name = name or f"Bluetooth Device #{idx}"
                key = name.lower()
                if key not in seen:
                    seen.add(key)
                    devices.append({"name": name, "battery_percent": pct})
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(hdev)
    except Exception:
        pass
    return devices


def is_clipboard_sensitive() -> bool:
    """Return True if the current clipboard item is marked private by a password manager."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        for fmt_name in (
            "ExcludeClipboardContentFromMonitorProcessing",
            "Clipboard Viewer Ignore",
        ):
            fmt = user32.RegisterClipboardFormatW(fmt_name)
            if fmt and user32.IsClipboardFormatAvailable(fmt):
                return True
        can_hist_fmt = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
        if can_hist_fmt and user32.IsClipboardFormatAvailable(can_hist_fmt):
            if user32.OpenClipboard(None):
                try:
                    handle = user32.GetClipboardData(can_hist_fmt)
                    if handle:
                        kernel32 = ctypes.windll.kernel32
                        ptr = kernel32.GlobalLock(handle)
                        if ptr:
                            try:
                                val = ctypes.c_uint32.from_address(ptr).value
                                if val == 0:
                                    return True
                            finally:
                                kernel32.GlobalUnlock(handle)
                finally:
                    user32.CloseClipboard()
    except Exception:
        return True
    return False


def get_now_playing() -> Optional[dict[str, Any]]:
    """Query active Windows media playback via WinRT SMTC (returns None if unavailable/idle)."""
    if not IS_WINDOWS:
        return None
    try:
        from winrt.windows.media.control import (  # type: ignore
            GlobalSystemMediaTransportControlsSessionManager as SMTCManager,
        )
    except ImportError:
        return None

    async def _query() -> Optional[dict[str, Any]]:
        mgr = await SMTCManager.request_async()
        session = mgr.get_current_session()
        if session is None:
            return None
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        return {
            "app_id": str(getattr(session, "source_app_user_model_id", "") or ""),
            "title": str(getattr(props, "title", "") or ""),
            "artist": str(getattr(props, "artist", "") or ""),
            "album": str(getattr(props, "album_title", "") or ""),
            "status": str(getattr(info, "playback_status", "") or ""),
        }

    try:
        return asyncio.run(_query())
    except Exception:
        return None


def control_media(action: str, app_hint: Optional[str] = None) -> tuple[bool, str]:
    """Targeted SMTC media control when available, with instant hardware media-key fallback."""
    act = (action or "").strip().lower()
    if IS_WINDOWS:
        try:
            from winrt.windows.media.control import (  # type: ignore
                GlobalSystemMediaTransportControlsSessionManager as SMTCManager,
            )

            async def _run() -> tuple[bool, str]:
                mgr = await SMTCManager.request_async()
                target = None
                if app_hint:
                    hint = app_hint.lower()
                    for s in mgr.get_sessions():
                        aid = str(getattr(s, "source_app_user_model_id", "") or "").lower()
                        if hint in aid:
                            target = s
                            break
                if target is None:
                    target = mgr.get_current_session()
                if target is None:
                    return (False, "no_active_smtc_session")
                if act in ("pause",):
                    ok = await target.try_pause_async()
                elif act in ("play", "resume"):
                    ok = await target.try_play_async()
                elif act in ("toggle", "playpause"):
                    ok = await target.try_toggle_play_pause_async()
                elif act in ("next", "nexttrack", "skip"):
                    ok = await target.try_skip_next_async()
                elif act in ("prev", "previous", "prevtrack"):
                    ok = await target.try_skip_previous_async()
                else:
                    return (False, f"unsupported_smtc_action:{act}")
                aid = str(getattr(target, "source_app_user_model_id", "") or "media")
                return (bool(ok), f"SMTC {act} -> {aid}")

            ok, msg = asyncio.run(_run())
            if ok:
                return (True, msg)
        except ImportError:
            pass
        except Exception:
            pass

    return (False, "fallback_to_media_key")


# ---------------------------------------------------------------------------
# Pure-Win32 Hardware Controls: Volume, Mute, Mic Mute, Brightness, Battery
# ---------------------------------------------------------------------------

# COM GUIDs for Windows Core Audio (IAudioEndpointVolume)
_CLSID_MMDeviceEnumerator = _GUID(
    0xBCDE0395, 0xE52F, 0x467C,
    (ctypes.c_ubyte * 8)(0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E),
)
_IID_IMMDeviceEnumerator = _GUID(
    0xA95664D2, 0x9614, 0x4F35,
    (ctypes.c_ubyte * 8)(0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6),
)
_IID_IAudioEndpointVolume = _GUID(
    0x5CDF2C82, 0x841E, 0x4546,
    (ctypes.c_ubyte * 8)(0x97, 0x22, 0x0C, 0xF7, 0x40, 0x78, 0x22, 0x9A),
)


def _with_endpoint_volume(flow: int, fn: Any) -> Any:
    """Acquire Windows Core Audio IAudioEndpointVolume (flow=0 render/speakers, flow=1 capture/mic)."""
    if not IS_WINDOWS:
        return None
    ole32 = ctypes.windll.ole32
    co_inited = ole32.CoInitializeEx(None, 0) in (0, 1)  # COINIT_MULTITHREADED
    enum_ptr = ctypes.c_void_p()
    dev_ptr = ctypes.c_void_p()
    vol_ptr = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_MMDeviceEnumerator),
            None,
            23,  # CLSCTX_ALL
            ctypes.byref(_IID_IMMDeviceEnumerator),
            ctypes.byref(enum_ptr),
        )
        if hr != 0 or not enum_ptr.value:
            return None

        # IMMDeviceEnumerator::GetDefaultAudioEndpoint is vtable index 4
        enum_vtbl = ctypes.cast(ctypes.cast(enum_ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        get_default = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(enum_vtbl[4])
        if get_default(enum_ptr, int(flow), 0, ctypes.byref(dev_ptr)) != 0 or not dev_ptr.value:
            return None

        # IMMDevice::Activate is vtable index 3
        dev_vtbl = ctypes.cast(ctypes.cast(dev_ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        activate = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), wt.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(dev_vtbl[3])
        if activate(dev_ptr, ctypes.byref(_IID_IAudioEndpointVolume), 23, None, ctypes.byref(vol_ptr)) != 0 or not vol_ptr.value:
            return None

        vol_vtbl = ctypes.cast(ctypes.cast(vol_ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return fn(vol_ptr, vol_vtbl)
    except Exception:
        return None
    finally:
        for ptr in (vol_ptr, dev_ptr, enum_ptr):
            if ptr.value:
                try:
                    vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
                    release(ptr)
                except Exception:
                    pass
        if co_inited:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def get_volume() -> Optional[int]:
    """Return master speaker volume (0..100) via Windows Core Audio."""
    def _read(vol_ptr: Any, vol_vtbl: Any) -> Optional[int]:
        # GetMasterVolumeLevelScalar is vtable index 9
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vol_vtbl[9])
        level = ctypes.c_float(0.0)
        if fn(vol_ptr, ctypes.byref(level)) == 0:
            return max(0, min(100, int(round(level.value * 100.0))))
        return None

    return _with_endpoint_volume(0, _read)


def set_volume(percent: int) -> tuple[bool, str]:
    """Set master speaker volume to exact percentage (0..100) via Windows Core Audio."""
    pct = max(0, min(100, int(percent)))

    def _write(vol_ptr: Any, vol_vtbl: Any) -> bool:
        # SetMasterVolumeLevelScalar is vtable index 7
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)(vol_vtbl[7])
        return fn(vol_ptr, ctypes.c_float(pct / 100.0), None) == 0

    ok = bool(_with_endpoint_volume(0, _write))
    return (ok, f"Volume set to {pct}%." if ok else "Could not change system volume.")


def adjust_volume(delta: int) -> tuple[bool, str]:
    """Adjust master speaker volume by relative delta (e.g. +10 or -15)."""
    cur = get_volume()
    if cur is None:
        return (False, "Could not read current volume.")
    return set_volume(max(0, min(100, cur + int(delta))))


def set_mute(muted: Optional[bool] = None, capture: bool = False) -> tuple[bool, str]:
    """Mute, unmute, or toggle (muted=None) speakers (capture=False) or microphone (capture=True)."""
    flow = 1 if capture else 0
    label = "Microphone" if capture else "Volume"

    def _op(vol_ptr: Any, vol_vtbl: Any) -> Optional[bool]:
        # SetMute = vtable index 14, GetMute = vtable index 15
        get_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wt.BOOL))(vol_vtbl[15])
        set_m = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.BOOL, ctypes.c_void_p)(vol_vtbl[14])
        if muted is None:
            cur = wt.BOOL(0)
            if get_m(vol_ptr, ctypes.byref(cur)) != 0:
                return None
            target = not bool(cur.value)
        else:
            target = bool(muted)
        if set_m(vol_ptr, wt.BOOL(1 if target else 0), None) == 0:
            return target
        return None

    res = _with_endpoint_volume(flow, _op)
    if res is None:
        return (False, f"Could not toggle {label.lower()} mute.")
    return (True, f"{label} {'muted' if res else 'unmuted'}.")


def get_brightness() -> Optional[int]:
    """Read current laptop display brightness (0..100) via \\\\.\\LCD IOCTL or WMI fallback."""
    if not IS_WINDOWS:
        return None
    # 1. Fast native \\.\LCD IOCTL_VIDEO_QUERY_DISPLAY_BRIGHTNESS (0x230498)
    try:
        kernel32 = ctypes.windll.kernel32
        h = kernel32.CreateFileW(r"\\.\LCD", 0x80000000, 3, None, 3, 0, None)
        if h and h != INVALID_HANDLE_VALUE:
            try:
                out_buf = (ctypes.c_ubyte * 4)()
                got = wt.DWORD(0)
                if kernel32.DeviceIoControl(h, 0x230498, None, 0, ctypes.byref(out_buf), 4, ctypes.byref(got), None) and got.value >= 3:
                    # DISPLAY_BRIGHTNESS: byte 0 = ucDisplayPolicy, byte 1 = ucACBrightness, byte 2 = ucDCBrightness
                    policy = out_buf[0]
                    val = int(out_buf[2] if policy == 2 else out_buf[1])
                    if 0 <= val <= 100:
                        return val
            finally:
                kernel32.CloseHandle(h)
    except Exception:
        pass

    # 2. PowerShell WMI fallback
    try:
        import subprocess

        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness",
            ],
            stderr=subprocess.DEVNULL,
            timeout=4,
            text=True,
        ).strip()
        if out.isdigit():
            return max(0, min(100, int(out)))
    except Exception:
        pass
    return None


def set_brightness(percent: int) -> tuple[bool, str]:
    """Set laptop display brightness (0..100) via \\\\.\\LCD IOCTL or WMI fallback."""
    if not IS_WINDOWS:
        return (False, "Brightness control requires Windows.")
    pct = max(0, min(100, int(percent)))
    # 1. Fast native \\.\LCD IOCTL_VIDEO_SET_DISPLAY_BRIGHTNESS (0x23049C)
    try:
        kernel32 = ctypes.windll.kernel32
        h = kernel32.CreateFileW(r"\\.\LCD", 0xC0000000, 3, None, 3, 0, None)
        if h and h != INVALID_HANDLE_VALUE:
            try:
                in_buf = (ctypes.c_ubyte * 3)(3, pct, pct)  # DISPLAYPOLICY_BOTH = 3
                got = wt.DWORD(0)
                if kernel32.DeviceIoControl(h, 0x23049C, ctypes.byref(in_buf), 3, None, 0, ctypes.byref(got), None):
                    return (True, f"Brightness set to {pct}%.")
            finally:
                kernel32.CloseHandle(h)
    except Exception:
        pass

    # 2. PowerShell WMI fallback
    try:
        import subprocess

        cmd = (
            f"$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods; "
            f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Brightness={pct}; Timeout=1}} | Out-Null"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=5)
        if res.returncode == 0:
            return (True, f"Brightness set to {pct}%.")
    except Exception:
        pass
    return (False, "Could not change display brightness on this monitor.")


def adjust_brightness(delta: int) -> tuple[bool, str]:
    """Adjust laptop display brightness by relative delta (e.g. +15 or -20)."""
    cur = get_brightness()
    if cur is None:
        return (False, "Could not read current display brightness.")
    return set_brightness(max(0, min(100, cur + int(delta))))


def get_battery_status() -> dict[str, Any]:
    """Read laptop battery % and AC charging status via GetSystemPowerStatus."""
    class _SPS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", wt.DWORD),
            ("BatteryFullLifeTime", wt.DWORD),
        ]

    if not IS_WINDOWS:
        return {"percent": None, "charging": False}
    try:
        sps = _SPS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
            pct = None if sps.BatteryLifePercent == 255 else int(sps.BatteryLifePercent)
            return {
                "percent": pct,
                "charging": sps.ACLineStatus == 1,
                "battery_saver": bool(sps.SystemStatusFlag),
            }
    except Exception:
        pass
    return {"percent": None, "charging": False}


def lock_workstation() -> tuple[bool, str]:
    """Lock the Windows workstation."""
    if not IS_WINDOWS:
        return (False, "Lock requires Windows.")
    try:
        ok = bool(ctypes.windll.user32.LockWorkStation())
        return (ok, "Locked your PC." if ok else "Could not lock workstation.")
    except Exception as exc:
        return (False, f"Lock failed: {exc}")


def take_screenshot_file() -> tuple[bool, str]:
    """Capture clean screenshot (excluding Phoenix windows) into phoenix_v2/data/screenshots/."""
    try:
        import time
        from pathlib import Path
        import mss  # type: ignore
        from PIL import Image  # type: ignore
        from phoenix_v2.config import DATA_DIR

        out_dir = DATA_DIR / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"phoenix_shot_{time.strftime('%Y%m%d_%H%M%S')}.png"
        with exclude_self_windows_during_capture():
            with mss.mss() as sct:
                raw = sct.grab(sct.monitors[1])
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        img.save(out_path, format="PNG")
        return (True, f"Saved screenshot to {out_path}")
    except Exception as exc:
        return (False, f"Screenshot failed: {exc}")


def get_system_ram_gb() -> tuple[float, float, float]:
    """Return (used_gb, avail_gb, total_gb) via Win32 GlobalMemoryStatusEx."""
    if not IS_WINDOWS:
        return (0.0, 0.0, 0.0)
    try:
        class _MEMSTAT(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = _MEMSTAT()
        st.dwLength = ctypes.sizeof(_MEMSTAT)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            gb = 1024.0 ** 3
            tot = st.ullTotalPhys / gb
            avail = st.ullAvailPhys / gb
            return (tot - avail, avail, tot)
    except Exception:
        pass
    return (0.0, 0.0, 0.0)


def trim_background_ram(
    skip_foreground: bool = True,
    skip_names: tuple[str, ...] = ("llama-server.exe", "dwm.exe", "csrss.exe", "smss.exe", "wininit.exe"),
) -> dict[str, Any]:
    """Trim idle working sets of background Windows processes via psapi.EmptyWorkingSet.

    Keeps all apps open and running while moving cold pages into Windows Memory Compression / Standby.
    Skips the active foreground window and llama-server.exe so active work never stutters.
    """
    import gc

    used0, avail0, tot = get_system_ram_gb()
    if not IS_WINDOWS:
        return {"trimmed_procs": 0, "used_before_gb": 0.0, "used_after_gb": 0.0, "avail_after_gb": 0.0, "total_gb": 0.0}

    gc.collect()
    trimmed = 0
    try:
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        user32 = ctypes.windll.user32

        fg_pid = 0
        if skip_foreground:
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                pid_c = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_c))
                fg_pid = int(pid_c.value)

        pids = (ctypes.c_ulong * 2048)()
        cb_needed = ctypes.c_ulong(0)
        if psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(cb_needed)):
            count = min(2048, cb_needed.value // ctypes.sizeof(ctypes.c_ulong))
            skip_set = {s.lower() for s in skip_names}
            name_buf = ctypes.create_unicode_buffer(512)
            # PROCESS_QUERY_LIMITED_INFORMATION (0x1000) | PROCESS_SET_QUOTA (0x0100)
            access = 0x1000 | 0x0100
            for i in range(count):
                pid = int(pids[i])
                if pid <= 4 or (skip_foreground and pid == fg_pid):
                    continue
                h = kernel32.OpenProcess(access, False, pid)
                if not h:
                    continue
                try:
                    sz = ctypes.c_ulong(512)
                    exe_name = ""
                    if kernel32.QueryFullProcessImageNameW(h, 0, name_buf, ctypes.byref(sz)):
                        exe_name = name_buf.value.rsplit("\\", 1)[-1].lower()
                    if exe_name in skip_set:
                        continue
                    if psapi.EmptyWorkingSet(h):
                        trimmed += 1
                finally:
                    kernel32.CloseHandle(h)
    except Exception:
        pass

    used1, avail1, _ = get_system_ram_gb()
    return {
        "trimmed_procs": trimmed,
        "used_before_gb": round(used0, 2),
        "used_after_gb": round(used1, 2),
        "avail_after_gb": round(avail1, 2),
        "total_gb": round(tot, 2),
        "freed_gb": round(max(0.0, used0 - used1), 2),
    }


def get_foreground_window_info() -> dict[str, Any]:
    """Return active foreground window title, process name, PID, and self-window flag (0 VRAM)."""
    empty = {"hwnd": 0, "pid": 0, "title": "", "process_name": "", "is_self": False}
    if not IS_WINDOWS:
        return empty
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd:
            return empty

        pid_c = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_c))
        pid = int(pid_c.value)
        is_self = pid == os.getpid()

        length = int(user32.GetWindowTextLengthW(hwnd) or 0)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()

        proc_name = ""
        if pid > 4:
            # PROCESS_QUERY_LIMITED_INFORMATION (0x1000)
            h = kernel32.OpenProcess(0x1000, False, pid)
            if h:
                try:
                    nbuf = ctypes.create_unicode_buffer(512)
                    sz = ctypes.c_ulong(512)
                    if kernel32.QueryFullProcessImageNameW(h, 0, nbuf, ctypes.byref(sz)):
                        proc_name = nbuf.value.rsplit("\\", 1)[-1].lower()
                finally:
                    kernel32.CloseHandle(h)
        return {
            "hwnd": hwnd,
            "pid": pid,
            "title": title,
            "process_name": proc_name,
            "is_self": is_self,
        }
    except Exception:
        return empty


def _window_info_for_hwnd(hwnd: int) -> dict[str, Any]:
    """Extract pid, title, process_name, rect, and is_self for a given HWND."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    pid_c = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_c))
    pid = int(pid_c.value)
    is_self = pid == os.getpid()

    length = int(user32.GetWindowTextLengthW(hwnd) or 0)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()

    proc_name = ""
    if pid > 4:
        h = kernel32.OpenProcess(0x1000, False, pid)
        if h:
            try:
                nbuf = ctypes.create_unicode_buffer(512)
                sz = ctypes.c_ulong(512)
                if kernel32.QueryFullProcessImageNameW(h, 0, nbuf, ctypes.byref(sz)):
                    proc_name = nbuf.value.rsplit("\\", 1)[-1].lower()
            finally:
                kernel32.CloseHandle(h)

    rect = wt.RECT()
    rect_tuple = (0, 0, 0, 0)
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        rect_tuple = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

    return {
        "hwnd": int(hwnd),
        "pid": pid,
        "title": title,
        "process_name": proc_name,
        "rect": rect_tuple,
        "is_self": is_self,
    }


def get_top_user_window_info(skip_self: bool = True) -> dict[str, Any]:
    """Return the topmost visible non-minimized user app window in Z-order (skipping Phoenix itself)."""
    empty = {"hwnd": 0, "pid": 0, "title": "", "process_name": "", "rect": (0, 0, 0, 0), "is_self": False}
    if not IS_WINDOWS:
        return empty
    try:
        user32 = ctypes.windll.user32
        _IGNORE_TITLES = {
            "program manager",
            "windows input experience",
            "msctfime ui",
            "default ime",
            "task switching",
            "nvidia geforce overlay",
            "microsoft text input application",
        }
        _IGNORE_PROCS = {
            "applicationframehost.exe",
            "shellexperiencehost.exe",
            "searchhost.exe",
            "startmenuexperiencehost.exe",
            "textinputhost.exe",
            "lockapp.exe",
            "rtss.exe",
        }
        found: list[dict[str, Any]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            info = _window_info_for_hwnd(hwnd)
            if skip_self and info["is_self"]:
                return True
            title_low = info["title"].lower()
            if not title_low or title_low in _IGNORE_TITLES:
                return True
            if info["process_name"] in _IGNORE_PROCS:
                return True
            l, t, r, b = info["rect"]
            if (r - l) < 220 or (b - t) < 140:
                return True
            found.append(info)
            return False  # stop at topmost real app window

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return found[0] if found else get_foreground_window_info()
    except Exception:
        return get_foreground_window_info()


def find_window_rect_by_process(process_substr: str) -> Optional[tuple[int, tuple[int, int, int, int]]]:
    """Find the topmost visible window matching process_substr and return (hwnd, (l, t, r, b))."""
    if not IS_WINDOWS or not process_substr:
        return None
    needle = process_substr.strip().lower()
    try:
        user32 = ctypes.windll.user32
        found: list[tuple[int, tuple[int, int, int, int]]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            info = _window_info_for_hwnd(hwnd)
            if needle in info["process_name"] or needle in info["title"].lower():
                l, t, r, b = info["rect"]
                if (r - l) >= 300 and (b - t) >= 200:
                    found.append((info["hwnd"], info["rect"]))
                    return False
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return found[0] if found else None
    except Exception:
        return None


def play_gentle_chime(kind: str = "break") -> bool:
    """Play a soft, non-blocking Windows chime for break/water/focus reminders."""
    if not IS_WINDOWS:
        return False
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return False
    try:
        import winsound

        k = (kind or "break").strip().lower()
        if k == "alert":
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        elif k == "water":
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        else:
            winsound.MessageBeep(winsound.MB_OK)
        return True
    except Exception:
        return False


def get_system_snapshot() -> dict[str, Any]:
    """Compact live snapshot of Windows 11 awareness signals (0 VRAM)."""
    fs, fs_reason = is_fullscreen_or_busy()
    return {
        "do_not_disturb": is_do_not_disturb(),
        "fullscreen_or_busy": fs,
        "fullscreen_reason": fs_reason,
        "volume_percent": get_volume(),
        "brightness_percent": get_brightness(),
        "battery": get_battery_status(),
        "bluetooth_batteries": get_bluetooth_batteries(),
        "now_playing": get_now_playing(),
    }
