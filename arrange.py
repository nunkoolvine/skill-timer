"""메이플 창과 타이머 창을 화면 네 귀퉁이에 맞춰 놓는다.

메이플은 위치만 옮기고 크기는 절대 바꾸지 않는다. 타이머는 메이플이 쓰고 남은 자리를 채운다.
사각형은 모두 (x, y, 너비, 높이)이고, 눈에 보이는 테두리 기준이다. Windows 10/11 의 창은
좌우와 아래에 안 보이는 테두리가 있어서, 그대로 붙이면 창 사이가 벌어진다.
"""

import ctypes
from ctypes import wintypes

CORNERS = {"lt": "좌상", "rt": "우상", "lb": "좌하", "rb": "우하"}

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
    ]


user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
]

# ----- 계산 -----


def corner_rect(corner, size, area):
    """area 의 귀퉁이에 붙인 size 크기의 사각형. area 보다 크면 줄인다."""
    x, y, area_w, area_h = area
    w, h = min(size[0], area_w), min(size[1], area_h)
    return (
        x if corner[0] == "l" else x + area_w - w,
        y if corner[1] == "t" else y + area_h - h,
        w, h,
    )


def free_rect(game_corner, timer_corner, game_size, area, least):
    """메이플이 쓰고 남은 자리 중 타이머가 채울 곳. (사각형, 메이플을 안 가리는지)

    위아래로 나란하면 메이플과 같은 너비의 띠, 좌우로 나란하면 같은 높이의 기둥,
    대각선이면 남은 귀퉁이가 된다. least 보다 좁으면 least 만큼은 확보한다.
    """
    w = game_size[0] if game_corner[0] == timer_corner[0] else area[2] - game_size[0]
    h = game_size[1] if game_corner[1] == timer_corner[1] else area[3] - game_size[1]
    size = max(w, least[0]), max(h, least[1])
    return corner_rect(timer_corner, size, area), w >= least[0] and h >= least[1]


# ----- 창 -----


def _window_rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r


def visible_rect(hwnd):
    r = wintypes.RECT()
    # DWMWA_EXTENDED_FRAME_BOUNDS
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)):
        r = _window_rect(hwnd)
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def work_area(hwnd):
    """그 창이 있는 모니터에서 작업 표시줄을 뺀 영역."""
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    r = info.rcWork
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def place(hwnd, rect, resize=False):
    """보이는 테두리가 rect 에 오게 옮긴다. resize 가 아니면 크기는 그대로. 실패하면 False."""
    outer, (x, y, w, h) = _window_rect(hwnd), visible_rect(hwnd)
    left, top = x - outer.left, y - outer.top
    right, bottom = outer.right - x - w, outer.bottom - y - h
    # NOZORDER | NOACTIVATE | ASYNCWINDOWPOS(상대 창이 멈춰 있어도 기다리지 않는다)
    flags = 0x4 | 0x10 | 0x4000 | (0 if resize else 0x1)
    return bool(user32.SetWindowPos(
        hwnd, None, rect[0] - left, rect[1] - top,
        rect[2] + left + right, rect[3] + top + bottom, flags,
    ))
