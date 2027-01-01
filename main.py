"""설치기 타이머: 키를 누르면 타이머가 (재)시작되고, 0초가 되면 소리와 글자로 알려준다.

키 입력은 Raw Input 과 키 상태 조회(GetAsyncKeyState)로 감지만 한다. 훅을 걸지 않으므로
키를 막거나 늦출 수 없고, 키를 대신 입력하는 코드도 없다.
"""

import base64
import ctypes
import hashlib
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import winsound
from ctypes import wintypes
from tkinter import font as tkfont
from tkinter import colorchooser, messagebox, ttk

import arrange
import theme as look
import updater
from effects import CATEGORIES, DEFAULT_EFFECT, NAMES, effect_path
from live import LiveView

APP_DIR = updater.APP_DIR
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
SOUND_DIR = os.path.join(APP_DIR, "sounds")
ICON_PATH = os.path.join(updater.RES_DIR, "icon.ico")
GUIDE_PATH = os.path.join(updater.RES_DIR, "guide_app.png")  # guide.png 을 창 크기에 맞게 줄인 것
LOG_PATH = os.path.join(APP_DIR, "overlay.log")  # 글자가 안 보일 때 원인 확인용
TARGET_WND_TITLE = "MapleStory"
DEFAULT_COLOR = "#ffe14d"  # 게임 화면에 띄우는 글자 색
VOICE_RATE = 1  # 말 속도 (-10 ~ 10)
UPDATE_EVERY = 60 * 60 * 1000  # 새 버전 확인 간격 (ms)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# =========================================================
# Raw Input (감지 전용)
# =========================================================

WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100  # 다른 창이 활성이어도 수신
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 1
RI_KEY_E0 = 2
HWND_MESSAGE = -3
INPUT_CLASS = "VineLabSkillTimerInput"  # 실행 중인 앱을 찾는 데도 쓴다

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", wintypes.USHORT),
        ("Flags", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("VKey", wintypes.USHORT),
        ("Message", wintypes.UINT),
        ("ExtraInformation", wintypes.ULONG),
    ]


class RAWINPUT(ctypes.Structure):
    _fields_ = [
        ("header", RAWINPUTHEADER),
        ("keyboard", RAWKEYBOARD),
        ("_pad", ctypes.c_byte * 64),
    ]


kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT
]
user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
    ctypes.POINTER(wintypes.UINT), wintypes.UINT,
]
user32.GetRawInputData.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [
    wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
]
user32.FindWindowExW.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
shell32.ShellExecuteW.argtypes = [
    wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
    wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int,
]
shell32.ShellExecuteW.restype = ctypes.c_ssize_t


class KeyListener(threading.Thread):
    """키를 새로 누를 때마다 on_press(key_id) 호출. 꾹 누를 때의 자동 반복은 무시."""

    # 떼는 신호를 놓쳐도 이 시간이 지나면 새로 누른 것으로 본다 (자동 반복 최대 지연 1초)
    REPEAT_GAP = 1.1

    def __init__(self, on_press):
        super().__init__(daemon=True)
        self.on_press = on_press
        self.error = None
        self.ready = threading.Event()
        self._last_down = {}

    def run(self):
        try:
            self._setup()
        except OSError as e:
            self.error = e
            return
        finally:
            self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    def _setup(self):
        self._proc = WNDPROC(self._wndproc)  # GC 방지용 참조
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = INPUT_CLASS
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())
        hwnd = user32.CreateWindowExW(
            0, wc.lpszClassName, None, 0, 0, 0, 0, 0,
            HWND_MESSAGE, None, wc.hInstance, None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        dev = RAWINPUTDEVICE(0x01, 0x06, RIDEV_INPUTSINK, hwnd)  # 키보드
        if not user32.RegisterRawInputDevices(
            ctypes.byref(dev), 1, ctypes.sizeof(dev)
        ):
            raise ctypes.WinError(ctypes.get_last_error())

    def _wndproc(self, hwnd, message, wparam, lparam):
        if message == WM_INPUT:
            try:
                self._handle(lparam)
            except Exception as e:
                if sys.stderr:
                    print(f"[ERROR] 키 처리: {e!r}", file=sys.stderr)
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _handle(self, lparam):
        raw = RAWINPUT()
        size = wintypes.UINT(ctypes.sizeof(raw))
        got = user32.GetRawInputData(
            lparam, RID_INPUT, ctypes.byref(raw), ctypes.byref(size),
            ctypes.sizeof(RAWINPUTHEADER),
        )
        if got == 0xFFFFFFFF or raw.header.dwType != RIM_TYPEKEYBOARD:
            return
        kb = raw.keyboard
        if kb.VKey == 0 or kb.VKey >= 0xFF:
            return
        key = make_key_id(kb.VKey, kb.MakeCode, bool(kb.Flags & RI_KEY_E0))
        if kb.Flags & RI_KEY_BREAK:
            self._last_down.pop(key, None)
            return
        now = time.monotonic()
        last = self._last_down.get(key)
        self._last_down[key] = now
        if last is None or now - last > self.REPEAT_GAP:
            self.on_press(key)


class KeyPoller(threading.Thread):
    """키 상태를 10ms 마다 조회. Raw Input 이 막힌 환경을 위한 두 번째 감지 경로.

    같은 누름이 양쪽에서 잡혀도 타이머가 몇 ms 차이로 다시 맞춰질 뿐이라 문제없다.
    """

    # 마우스 옆 버튼(5, 6) + 키보드. 좌우 구분 없는 Shift/Ctrl/Alt(0x10~0x12)는 제외
    ALL_KEYS = [5, 6] + [k for k in range(0x08, 0xE0) if k not in (0x10, 0x11, 0x12)]

    def __init__(self, on_press, wanted_keys):
        super().__init__(daemon=True)
        self.on_press = on_press
        self.wanted_keys = wanted_keys

    def run(self):
        down = {}
        while True:
            time.sleep(0.01)
            now = {k: bool(user32.GetAsyncKeyState(k) & 0x8000)
                   for k in self.wanted_keys()}
            for key, pressed in now.items():
                # 방금 조회를 시작한 키는 기준 상태만 기록한다
                if pressed and down.get(key) is False:
                    self.on_press(key)
            down = now


# =========================================================
# 키 이름
# =========================================================


def make_key_id(vk, scan, e0):
    """좌우 Shift/Ctrl/Alt 를 구분한 VK 코드."""
    if vk == 0x10:
        return 0xA1 if scan == 0x36 else 0xA0
    if vk == 0x11:
        return 0xA3 if e0 else 0xA2
    if vk == 0x12:
        return 0xA5 if e0 else 0xA4
    return vk


KEY_NAMES = {
    0x05: "마우스 뒤로", 0x06: "마우스 앞으로",
    0x08: "Backspace", 0x09: "Tab", 0x0C: "Num5 (꺼짐)", 0x0D: "Enter",
    0x13: "Pause", 0x14: "CapsLock", 0x15: "한/영", 0x19: "한자", 0x1B: "Esc",
    0x20: "Space", 0x21: "PgUp", 0x22: "PgDn", 0x23: "End", 0x24: "Home",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓", 0x2C: "PrtSc", 0x2D: "Ins",
    0x2E: "Del", 0x5B: "왼쪽 Win", 0x5C: "오른쪽 Win", 0x5D: "메뉴",
    0x6A: "Num*", 0x6B: "Num+", 0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/",
    0x90: "NumLock", 0x91: "ScrLk",
    0xA0: "왼쪽 Shift", 0xA1: "오른쪽 Shift", 0xA2: "왼쪽 Ctrl",
    0xA3: "오른쪽 Ctrl", 0xA4: "왼쪽 Alt", 0xA5: "오른쪽 Alt",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}


def key_name(key):
    if key is None:
        return "키 지정"
    if key in KEY_NAMES:
        return KEY_NAMES[key]
    if 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A:
        return chr(key)
    if 0x60 <= key <= 0x69:
        return f"Num{key - 0x60}"
    if 0x70 <= key <= 0x87:
        return f"F{key - 0x6F}"
    return f"키 {key}"


def is_maple_active():
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 256)
    return buf.value == TARGET_WND_TITLE


def is_exclusive_fullscreen():
    """전체 화면 독점 모드(D3D)인지. 이때는 다른 창을 게임 위에 띄울 수 없다."""
    state = ctypes.c_int()
    shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value == 3  # QUNS_RUNNING_D3D_FULL_SCREEN


def maple_hwnd():
    """메이플 게임 창. 따로 띄운 채팅창도 제목이 같아서, 제목 표시줄이 있고 큰 창을 고른다."""
    found, hwnd = [], None
    while True:
        hwnd = user32.FindWindowExW(None, hwnd, None, TARGET_WND_TITLE)
        if not hwnd:
            break
        if user32.IsWindowVisible(hwnd):
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            titled = user32.GetWindowLongW(hwnd, -16) & 0xC00000 == 0xC00000
            found.append((titled, (r.right - r.left) * (r.bottom - r.top), hwnd))
    return max(found)[2] if found else None


def maple_rect():
    """메이플 창의 게임 화면 영역 (x, y, 너비, 높이). 없거나 최소화면 None."""
    hwnd = maple_hwnd()
    if not hwnd or user32.IsIconic(hwnd):
        return None
    rect, origin = wintypes.RECT(), wintypes.POINT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    if rect.right <= 0 or rect.bottom <= 0:
        return None
    return origin.x, origin.y, rect.right, rect.bottom


# =========================================================
# 음성
# =========================================================

# 작업 목록은 환경 변수(JSON)로 넘긴다. 입력한 이름이 명령으로 해석될 일이 없다.
SYNTH_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
try {
    Add-Type -AssemblyName System.Speech
    $job = $env:SKILL_TIMER_JOB | ConvertFrom-Json
    $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $v = $s.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1
    if (-not $v) { throw 'Windows 한국어 음성이 설치되어 있지 않습니다.' }
    $s.SelectVoice($v.VoiceInfo.Name)
    $s.Rate = $job.rate
    $s.Volume = 100
    foreach ($i in $job.items) {
        $s.SetOutputToWaveFile($i.path)
        $s.Speak([string]$i.text)
        $s.SetOutputToNull()
    }
    $s.Dispose()
} catch {
    [Console]::Out.Write($_.Exception.Message)
    exit 1
}
"""


# 바탕 화면 바로가기에 단축키를 넣는다. Windows 가 이 키를 보고 앱을 켜 준다.
SHORTCUT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
try {
    $job = $env:SKILL_TIMER_JOB | ConvertFrom-Json
    $folder = $job.folder
    if (-not $folder) { $folder = [Environment]::GetFolderPath('Desktop') }
    $path = Join-Path $folder ($job.name + '.lnk')
    if (-not $job.hotkey -and -not (Test-Path -LiteralPath $path)) { exit 0 }
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $link.TargetPath = $job.target
    $link.Arguments = $job.arguments
    $link.WorkingDirectory = $job.cwd
    $link.IconLocation = $job.icon
    $link.Hotkey = $job.hotkey
    $link.Save()
} catch {
    [Console]::Out.Write($_.Exception.Message)
    exit 1
}
"""


def set_launch_key(letter, folder=""):
    """Ctrl+Alt+letter 로 앱을 켜는 바로가기를 만든다. None 이면 단축키만 뺀다."""
    target, arguments, icon = sys.executable, "", sys.executable
    if not updater.FROZEN:
        target = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        arguments, icon = f'"{os.path.abspath(__file__)}"', ICON_PATH
    run_powershell(SHORTCUT_SCRIPT, {
        "name": "설치기 타이머", "folder": folder, "target": target,
        "arguments": arguments, "cwd": APP_DIR, "icon": icon + ",0",
        "hotkey": f"CTRL+ALT+{letter}" if letter else "",
    }, 30)


def run_powershell(script, job, timeout):
    """실패하면 RuntimeError."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-EncodedCommand", encoded],
            env={**os.environ, "SKILL_TIMER_JOB": json.dumps(job)},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(str(e)) from e
    if r.returncode != 0:
        message = r.stdout.decode("utf-8", "replace").strip()
        raise RuntimeError(message or f"PowerShell 오류 코드 {r.returncode}")


def sound_path(text):
    digest = hashlib.sha1(f"{VOICE_RATE}|{text}".encode("utf-8")).hexdigest()[:16]
    return os.path.join(SOUND_DIR, f"{digest}.wav")


def synthesize(texts):
    """아직 없는 음성만 만든다. 실패하면 RuntimeError."""
    missing = [t for t in dict.fromkeys(texts) if not os.path.exists(sound_path(t))]
    if not missing:
        return
    os.makedirs(SOUND_DIR, exist_ok=True)
    # 임시 이름으로 만든 뒤 바꿔서, 중간에 실패한 파일이 완성본으로 남지 않게 한다
    items = [{"text": t, "path": sound_path(t) + ".tmp"} for t in missing]
    try:
        run_powershell(SYNTH_SCRIPT, {"rate": VOICE_RATE, "items": items}, 120)
        for item in items:
            os.replace(item["path"], item["path"][: -len(".tmp")])
    except OSError as e:
        raise RuntimeError(str(e)) from e
    finally:
        for item in items:
            if os.path.exists(item["path"]):
                os.remove(item["path"])


class Player(threading.Thread):
    """소리를 차례로 재생. 동시에 끝난 타이머도 서로 끊지 않는다."""

    def __init__(self):
        super().__init__(daemon=True)
        self._queue = queue.Queue()
        self._playing = False

    def idle(self):
        """재생 중이거나 기다리는 소리가 없으면 True. 반복 알림이 쌓이지 않게 쓴다."""
        return not self._playing and self._queue.empty()

    def play(self, path):
        self._queue.put(path)

    def play_skill(self, skill):
        """효과음 → 음성 순서. 재생할 소리가 있으면 True."""
        paths = []
        if skill["effect_on"]:
            paths.append(effect_path(skill["effect"]))
        if skill["voice"]:
            paths.append(sound_path(skill["name"]))
        paths = [p for p in paths if os.path.exists(p)]
        for path in paths:
            self.play(path)
        return bool(paths)

    def clear(self):
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass

    def run(self):
        while True:
            path = self._queue.get()
            self._playing = True
            try:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
            except RuntimeError:
                winsound.MessageBeep()
            finally:
                self._playing = self._queue.qsize() > 0


# =========================================================
# 타이머 (UI 와 별도 스레드: 창을 끌고 있어도 제때 울린다)
# =========================================================


class Engine(threading.Thread):
    """스킬별 타이머. 0초가 되면 on_done(스킬, 처음인지)를 부른다.

    반복 알림이 켜져 있으면(repeat() 가 True) 그 키를 다시 누를 때까지
    REPEAT_SECONDS 마다 on_done 을 다시 부르고, 키를 누르거나 dismiss 하면
    on_answered(스킬)을 부른다.
    """

    REPEAT_SECONDS = 2.5

    def __init__(self, on_done, on_answered, repeat):
        super().__init__(daemon=True)
        self._on_done = on_done
        self._on_answered = on_answered
        self._repeat = repeat
        self._lock = threading.Lock()
        self._skills = []
        self._deadlines = []
        self._rings = []  # 반복 알림 중이면 다음에 울릴 시각
        self._maple_only = True
        self.running = False

    def start_timers(self, skills, maple_only):
        with self._lock:
            self._skills = [dict(s) for s in skills]
            self._deadlines = [None] * len(skills)
            self._rings = [None] * len(skills)
            self._maple_only = maple_only
            self.running = True

    def stop_timers(self):
        with self._lock:
            self.running = False
            self._deadlines = [None] * len(self._skills)
            self._rings = [None] * len(self._skills)

    def on_key(self, key):
        with self._lock:
            if not self.running:
                return
            hits = [i for i, s in enumerate(self._skills) if s["key"] == key]
            if not hits or (self._maple_only and not is_maple_active()):
                return
            now = time.monotonic()
            for i in hits:
                self._deadlines[i] = now + self._skills[i]["seconds"]
                if self._rings[i] is not None:
                    self._rings[i] = None
                    self._on_answered(self._skills[i])

    def dismiss(self, index):
        """반복 알림을 끄고 대기 상태로 되돌린다. 알림 중이 아니었으면 False."""
        with self._lock:
            if index >= len(self._rings) or self._rings[index] is None:
                return False
            self._rings[index] = None
            self._deadlines[index] = None
            self._on_answered(self._skills[index])
            return True

    def ringing(self):
        """스킬별로 반복 알림 중인지."""
        with self._lock:
            return [r is not None for r in self._rings]

    def keys(self):
        with self._lock:
            return {s["key"] for s in self._skills} if self.running else ()

    def remaining(self):
        """스킬별 남은 초. 돌고 있지 않으면 None."""
        now = time.monotonic()
        with self._lock:
            return [None if d is None else max(0.0, d - now) for d in self._deadlines]

    def durations(self):
        with self._lock:
            return [s["seconds"] for s in self._skills]

    def run(self):
        while True:
            time.sleep(0.02)
            now = time.monotonic()
            with self._lock:
                for i, d in enumerate(self._deadlines):
                    if d is not None and now >= d:
                        self._deadlines[i] = None
                        if self._repeat():
                            self._rings[i] = now + self.REPEAT_SECONDS
                        self._on_done(self._skills[i], True)
                    elif self._rings[i] is not None and now >= self._rings[i]:
                        if not self._repeat():  # 반복을 껐으면 멈춘다
                            self._rings[i] = None
                            self._on_answered(self._skills[i])
                            continue
                        self._rings[i] = now + self.REPEAT_SECONDS
                        self._on_done(self._skills[i], False)


# =========================================================
# 시각효과 (메이플 창 위에 글자 표시)
# =========================================================


class Overlay:
    """클릭이 통과하고 포커스를 뺏지 않는 투명 창에 스킬 이름을 띄운다."""

    TEXT_HEIGHT = 0.20  # 게임 창 높이 대비 글자 높이
    SHOW_SECONDS = 1.6
    FADE_SECONDS = 0.4
    CLEAR = "#010101"  # 이 색은 투명하게 처리된다 (외곽선과 비슷해야 테두리가 깨끗함)
    HIDDEN = (-32000, -32000, 1, 1)

    def __init__(self, root):
        self.set_color(DEFAULT_COLOR)
        self.messages = []  # [(이름, 사라질 시각)]
        self._log_at = None
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.geometry("1x1+-32000+-32000")
        self.win.configure(bg=self.CLEAR)
        self.win.attributes("-topmost", True, "-transparentcolor", self.CLEAR)
        self.canvas = tk.Canvas(self.win, bg=self.CLEAR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.font = tkfont.Font(root=root, family="맑은 고딕", weight="bold", size=-10)
        self.win.update_idletasks()
        self.hwnd = user32.GetAncestor(self.win.winfo_id(), 2)  # GA_ROOT
        # LAYERED | TRANSPARENT(클릭 통과) | TOOLWINDOW | NOACTIVATE
        style = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(
            self.hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000
        )

    def set_color(self, color):
        # 투명 처리용 색과 겹치면 글자가 사라지므로 검정으로 바꾼다
        self.color = "#000000" if color == self.CLEAR else color
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        # 어두운 글자는 검은 테두리에 묻히므로 흰 테두리를 쓴다
        dark = 0.299 * r + 0.587 * g + 0.114 * b < 70
        self.outline = "#ffffff" if dark else "#000000"

    def show(self, name, hold=False):
        """메이플 창이 없으면 False. hold 면 drop(name) 할 때까지 남긴다."""
        if maple_rect() is None:
            return False
        self.messages = [m for m in self.messages if m[0] != name]
        until = math.inf if hold else time.monotonic() + self.SHOW_SECONDS
        self.messages.append((name, until))
        self._draw()
        self._log_at = time.monotonic() + 0.3
        return True

    def clear(self):
        if self.messages:
            self.messages = []
            self._hide()

    def drop(self, name):
        """남겨 둔 글자 하나를 내린다."""
        alive = [m for m in self.messages if m[0] != name]
        if len(alive) == len(self.messages):
            return
        self.messages = alive
        if alive:
            self._draw()
        else:
            self._hide()

    def release(self):
        """남겨 둔 글자를 모두 보통 글자처럼 곧 사라지게 한다 (반복을 껐을 때)."""
        until = time.monotonic() + self.SHOW_SECONDS
        self.messages = [(n, min(t, until)) for n, t in self.messages]

    def update(self):
        if not self.messages:
            return
        now = time.monotonic()
        alive = [m for m in self.messages if m[1] > now]
        if len(alive) != len(self.messages):
            self.messages = alive
            if not alive:
                self._hide()
                return
            self._draw()
        self._raise()  # 게임이 자기를 맨 위로 다시 올려도 가려지지 않게
        if self._log_at and now >= self._log_at:
            self._log_at = None
            self._write_log()
        left = max(m[1] for m in alive) - now
        self.win.attributes("-alpha", min(1.0, left / self.FADE_SECONDS))

    def _hide(self):
        self.canvas.delete("all")
        self._move(self.HIDDEN)

    def _draw(self):
        rect = maple_rect()
        if rect is None:
            self.messages = []
            self._hide()
            return
        x, y, w, h = rect
        names = [m[0] for m in self.messages]
        # 기본은 창 높이의 20%. 창 밖으로 넘칠 때만 줄인다
        size = max(8, round(h * self.TEXT_HEIGHT))
        self.font.configure(size=-size)
        widest = max(self.font.measure(n) for n in names)
        fit = min(1.0, w * 0.96 / max(1, widest), h * 0.96 / (size * 1.15 * len(names)))
        if fit < 1.0:
            size = max(8, int(size * fit))
            self.font.configure(size=-size)

        self._move((x, y, w, h))
        self.win.attributes("-alpha", 1.0)
        self.canvas.delete("all")
        edge = max(2, size // 24)
        line = size * 1.15
        top = h / 2 - line * (len(names) - 1) / 2
        for i, name in enumerate(names):
            cy = top + line * i
            for dx in (-edge, 0, edge):
                for dy in (-edge, 0, edge):
                    if dx or dy:
                        self.canvas.create_text(
                            w / 2 + dx, cy + dy, text=name,
                            font=self.font, fill=self.outline,
                        )
            self.canvas.create_text(
                w / 2, cy, text=name, font=self.font, fill=self.color
            )

    def _move(self, place):
        # Tk 는 위치 변경을 나중에 처리하다가 빠뜨릴 때가 있어(글자 창이 화면 밖에
        # 남음), 바로 처리시킨 뒤 Windows 에 위치를 직접 지정한다
        x, y, w, h = self.place = place
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.update_idletasks()
        self._raise()

    def _raise(self):
        # 정해진 위치에서 TOPMOST 끼리의 맨 앞으로 (NOACTIVATE)
        user32.SetWindowPos(self.hwnd, -1, *self.place, 0x10)

    def _write_log(self):
        """메이플 창 상태와, 글자보다 위에 있는 창의 종류를 남긴다."""
        def describe(hwnd):
            cls = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, cls, 128)
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
            ex = user32.GetWindowLongW(hwnd, -20) & 0xFFFFFFFF
            return (f"{cls.value} ({r.left},{r.top})-({r.right},{r.bottom}) "
                    f"style={style:#x} ex={ex:#x}")

        game = maple_hwnd()
        lines = [
            time.strftime("%Y-%m-%d %H:%M:%S"),
            f"독점 전체 화면: {is_exclusive_fullscreen()} / "
            f"관리자: {bool(shell32.IsUserAnAdmin())} / 메이플 영역: {maple_rect()}",
            f"메이플: {describe(game) if game else '없음'}",
            f"글자 창: {describe(self.hwnd)}",
        ]
        above, hwnd = [], user32.GetWindow(self.hwnd, 3)  # GW_HWNDPREV
        while hwnd and len(above) < 50:
            if user32.IsWindowVisible(hwnd):
                above.append(f"  위에 있는 창: {describe(hwnd)}")
            hwnd = user32.GetWindow(hwnd, 3)
        try:
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                f.write("\n".join(lines + above) + "\n")
        except OSError:
            pass


# =========================================================
# 설정 파일
# =========================================================



def new_skill(name=""):
    return {
        "key": None, "name": name, "seconds": None,
        "voice": True, "effect_on": False, "effect": DEFAULT_EFFECT,
    }


FIRST_PRESET = "기본 프리셋"
PRESET_NAME_MAX = 16

# 창 배치. on: 시작할 때 자동으로 배치할지, maple·timer: 놓을 귀퉁이
# free: 자동 배치를 안 쓸 때의 감지 중 창 사각형
# custom: 자동으로 정한 자리(auto)를 손으로 고쳤을 때 {"auto": 사각형, "rect": 고친 사각형}
DEFAULT_LAYOUT = {"on": False, "maple": "lt", "timer": "lb", "free": None, "custom": None}
# 감지 중 화면. top: 항상 위에, opacity: 불투명한 정도 (%)
DEFAULT_DISPLAY = {"top": True, "opacity": 100}
OPACITY_LEAST = 20  # 이보다 흐리면 창을 찾기 어렵다

# 처음 켰을 때: 카드는 예시 이름으로 채워 두지만, 저장된 스킬은 아직 없다
DEFAULT_CONFIG = {
    "maple_only": True,
    "sound": "on",
    "visual": "on",
    "text_color": DEFAULT_COLOR,
    "layout": DEFAULT_LAYOUT,
    "display": DEFAULT_DISPLAY,
    "hotkey": None,  # 시작/정지 키
    "launch_key": None,  # 바로가기에 지정한 Ctrl+Alt+글자
    "presets": [{"name": FIRST_PRESET, "skills": []}],
    "preset": 0,
    "skills": [new_skill(n) for n in ("야누스", "에르다 파운틴", "메일스트롬")],
}


def read_skills(items):
    return [
        {
            "key": int(s["key"]), "name": str(s["name"]),
            "seconds": float(s["seconds"]),
            # 아래는 예전 버전 설정에는 없는 값
            "voice": bool(s.get("voice", True)),
            "effect_on": bool(s.get("effect_on", False)),
            "effect": s["effect"] if s.get("effect") in NAMES else DEFAULT_EFFECT,
        }
        for s in items
    ]


MODES = ("on", "repeat", "off")  # 버튼을 누를 때마다 이 순서로 바뀐다
MODE_NAMES = {"on": "켜짐", "repeat": "반복", "off": "꺼짐"}


def read_mode(data, name):
    """소리·시각효과의 켜짐/반복/꺼짐. 예전 설정에는 켜짐/꺼짐(sound_on)만 있다."""
    mode = data.get(f"{name}_mode")
    if mode in MODES:
        return mode
    return "on" if data.get(f"{name}_on", True) else "off"


def read_layout(data):
    """창 배치 설정. 없거나 잘못된 값은 기본값으로 바꾼다."""
    layout = dict(DEFAULT_LAYOUT)
    if not isinstance(data, dict):
        return layout

    def numbers(value, count):
        return (isinstance(value, list) and len(value) == count
                and all(type(n) is int and abs(n) < 100000 for n in value))

    layout["on"] = data.get("on") is True
    maple, timer = data.get("maple"), data.get("timer")
    if maple in arrange.CORNERS and timer in arrange.CORNERS and maple != timer:
        layout["maple"], layout["timer"] = maple, timer
    if numbers(data.get("free"), 4):
        layout["free"] = data["free"]
    custom = data.get("custom")
    if isinstance(custom, dict) and all(numbers(custom.get(k), 4) for k in ("auto", "rect")):
        layout["custom"] = {k: custom[k] for k in ("auto", "rect")}
    return layout


def read_display(data):
    display = dict(DEFAULT_DISPLAY)
    if isinstance(data, dict):
        display["top"] = data.get("top") is not False
        if type(data.get("opacity")) is int:
            display["opacity"] = max(OPACITY_LEAST, min(100, data["opacity"]))
    return display


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if "presets" in data:
            presets = [
                {"name": str(p["name"])[:PRESET_NAME_MAX] or FIRST_PRESET,
                 "skills": read_skills(p["skills"])}
                for p in data["presets"]
            ]
        else:  # 프리셋이 없던 예전 버전 설정
            presets = [{"name": FIRST_PRESET, "skills": read_skills(data["skills"])}]
        if not presets:
            presets = [{"name": FIRST_PRESET, "skills": []}]
        current = data.get("preset", 0)
        if not isinstance(current, int) or not 0 <= current < len(presets):
            current = 0
        color = str(data.get("text_color", "")).lower()
        return {
            "maple_only": bool(data["maple_only"]),
            "sound": read_mode(data, "sound"),
            "visual": read_mode(data, "visual"),
            "text_color": color if re.fullmatch("#[0-9a-f]{6}", color) else DEFAULT_COLOR,
            "layout": read_layout(data.get("layout")),
            "display": read_display(data.get("display")),
            "hotkey": data["hotkey"] if type(data.get("hotkey")) is int else None,
            "launch_key": data["launch_key"] if re.fullmatch(
                "[A-Z]", str(data.get("launch_key"))) else None,
            "presets": presets,
            "preset": current,
            "skills": presets[current]["skills"],
        }, True
    except FileNotFoundError:
        return DEFAULT_CONFIG, False
    except (OSError, ValueError, KeyError, TypeError) as e:
        messagebox.showwarning("설정", f"설정 파일을 읽지 못해 기본값으로 엽니다.\n{e}")
        return DEFAULT_CONFIG, False


def save_config(config):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# =========================================================
# UI
# =========================================================


CARD_COLUMNS = 2  # 처음 창 크기에서 카드를 한 줄에 몇 장 놓을지. 창을 넓히면 늘어난다
CARD_WIDTH = 424
LIVE_SIZE = (900, 300)  # 자동 배치를 안 쓸 때 감지 중 창의 첫 크기
# 메이플은 창 모드 해상도가 모니터와 같으면 테두리 없이 화면을 꽉 채운다
FULLSCREEN_HELP = "전체 화면에서는 가려집니다. 메이플을 창 모드 + 모니터와 같은 해상도로 바꿔 주세요."
OVER_SIZE = (420, 300)  # 전체 화면 게임 위에 띄울 때의 첫 크기
LIVE_LEAST = (260, 96)  # 감지 중 창을 줄일 수 있는 한계


class Row:
    """스킬 카드 한 장. 설정할 때만 보이고, 감지 중에는 LiveView 가 대신한다."""

    def __init__(self, app, skill):
        self.app = app
        theme = self.theme = app.theme
        px = theme.px
        self.key = skill["key"]
        self.name = tk.StringVar(value=skill["name"])
        sec = skill["seconds"]
        self.seconds = tk.StringVar(value="" if sec is None else f"{sec:g}")
        card = self.card = ttk.Frame(
            app.table, style="Card.TFrame", padding=(px(16), px(14), px(16), px(14))
        )
        card.columnconfigure(0, weight=1)

        top = tk.Frame(card, bg=look.CARD)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, minsize=px(100))
        top.columnconfigure(1, weight=1)
        self.key_btn = ttk.Button(
            top, text=key_name(self.key), width=1, style="Key.TButton",
            command=lambda: app.capture_key(self.set_key),
        )
        self.key_btn.grid(row=0, column=0, sticky="ew")
        self.name_entry = ttk.Entry(
            top, textvariable=self.name, width=1, font=theme.font(12, "bold")
        )
        self.name_entry.grid(row=0, column=1, sticky="ew", padx=(px(10), 0))
        self.hint = ttk.Label(top, text="스킬 이름 (읽어줄 말)", style="Hint.TLabel")
        self.hint.bind("<Button-1>", lambda e: self.name_entry.focus_set())

        middle = tk.Frame(card, bg=look.CARD)
        middle.grid(row=1, column=0, sticky="ew", pady=px(12))
        self.sec_entry = ttk.Entry(
            middle, textvariable=self.seconds, width=6, justify="center",
            font=theme.font(11),
        )
        self.sec_entry.pack(side="left")
        ttk.Label(middle, text="초 뒤 알림", style="Card.TLabel").pack(
            side="left", padx=(px(8), 0)
        )
        self.effect_on = tk.BooleanVar(value=skill["effect_on"])
        self.effect_chk = ttk.Checkbutton(
            middle, text="  효과음", variable=self.effect_on, command=self.effect_changed,
            style="Card.TCheckbutton",
        )
        self.effect_chk.pack(side="right")
        self.voice = tk.BooleanVar(value=skill["voice"])
        self.voice_chk = ttk.Checkbutton(
            middle, text="  보이스", variable=self.voice, command=app.mark_dirty,
            style="Card.TCheckbutton",
        )
        self.voice_chk.pack(side="right", padx=(0, px(18)))

        low = tk.Frame(card, bg=look.CARD)
        low.grid(row=2, column=0, sticky="ew")
        low.columnconfigure(0, weight=1)
        self.effect = skill["effect"]
        self.effect_btn = ttk.Button(
            low, text=NAMES[self.effect], width=1, style="Card.TButton",
            command=lambda: app.pick_effect(self),
        )
        self.effect_btn.grid(row=0, column=0, sticky="ew")
        self.play_btn = ttk.Button(
            low, text="미리보기", width=9, style="Card.TButton",
            command=lambda: app.preview(self),
        )
        self.play_btn.grid(row=0, column=1, padx=px(8))
        self.del_btn = ttk.Button(
            low, text="삭제", width=5, style="Ghost.TButton",
            command=lambda: app.remove_row(self),
        )
        self.del_btn.grid(row=0, column=2)

        self.name.trace_add("write", lambda *_: (self.show_hint(), app.mark_dirty()))
        self.seconds.trace_add("write", lambda *_: app.mark_dirty())
        self.show_hint()
        self.show_effect()

    def set_key(self, key):
        if key == self.app.hotkey:
            self.app.status.set(f"{key_name(key)}은(는) 시작/정지 단축키로 쓰고 있습니다.")
            return
        self.key = key
        self.key_btn.configure(text=key_name(key))
        self.app.mark_dirty()

    def show_effect(self):
        self.effect_btn.configure(
            text=NAMES[self.effect],
            style="Card.TButton" if self.effect_on.get() else "Dim.TButton",
        )

    def effect_changed(self):
        self.show_effect()
        self.app.mark_dirty()

    def show_hint(self):
        """이름이 비어 있을 때만 안내 글자를 보여준다."""
        if self.name.get():
            self.hint.place_forget()
        else:
            self.hint.place(
                in_=self.name_entry, x=self.theme.px(11), rely=0.5, anchor="w"
            )

    def place(self, index):
        self.app.put_card(self.card, index)

    def destroy(self):
        self.card.destroy()


class EffectPicker:
    """효과음 고르기 창. 누르면 바로 들려준다."""

    def __init__(self, app, row):
        self.app = app
        self.row = row
        win = self.win = tk.Toplevel(app.root)
        win.title("효과음 고르기")
        win.transient(app.root)
        win.resizable(False, False)
        win.configure(bg=look.BG)
        px = app.theme.px
        win.geometry(f"+{app.root.winfo_rootx() + 60}+{app.root.winfo_rooty() + 20}")
        ttk.Label(win, text="효과음 고르기", style="Big.TLabel").pack(
            anchor="w", padx=px(20), pady=(px(18), 0)
        )
        ttk.Label(
            win, text="누르면 들려줍니다. 마음에 들면 선택을 누르세요.",
            style="Status.TLabel",
        ).pack(anchor="w", padx=px(20), pady=(px(4), px(14)))
        body = ttk.Frame(win)
        body.pack(padx=px(20))
        bar = ttk.Scrollbar(body)
        self.tree = ttk.Treeview(
            body, show="tree", selectmode="browse", height=15, yscrollcommand=bar.set
        )
        bar.configure(command=self.tree.yview)
        self.tree.column("#0", width=px(360))
        self.tree.pack(side="left")
        bar.pack(side="right", fill="y", padx=(px(6), 0))
        for n, (category, items) in enumerate(CATEGORIES.items()):
            node = self.tree.insert(
                "", "end", iid=f"category{n}", text=f"{category}  {len(items)}개"
            )
            for effect_id, name in items:
                self.tree.insert(node, "end", iid=effect_id, text=name)
        self.tree.see(row.effect)
        self.tree.selection_set(row.effect)
        self.tree.focus(row.effect)
        self.heard = row.effect  # 처음 선택 표시로는 소리를 내지 않는다
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.choose())
        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=px(20), pady=px(18))
        ttk.Button(
            buttons, text="다시 듣기", command=self.listen, style="Tool.TButton"
        ).pack(side="left", fill="y")
        ttk.Button(
            buttons, text="취소", command=win.destroy, style="Tool.TButton"
        ).pack(side="right", fill="y")
        ttk.Button(
            buttons, text="선택", command=self.choose, style="Start.TButton"
        ).pack(side="right", padx=(0, px(8)))
        app.theme.dark_title_bar(win)
        win.grab_set()
        self.tree.focus_set()

    def on_select(self, _event):
        effect_id = self.selected()
        if effect_id and effect_id != self.heard:
            self.listen()
        self.heard = effect_id

    def selected(self):
        chosen = self.tree.selection()
        return chosen[0] if chosen and chosen[0] in NAMES else None

    def listen(self):
        effect_id = self.selected()
        if effect_id:
            self.app.player.clear()
            self.app.player.play(effect_path(effect_id))

    def choose(self):
        effect_id = self.selected()
        if not effect_id:
            return
        self.row.effect = effect_id
        self.row.effect_on.set(True)
        self.row.show_effect()
        self.win.destroy()
        self.app.mark_dirty()


class GuideWindow:
    """사용 가이드 그림을 스크롤해서 보는 창."""

    def __init__(self, root, theme):
        self.image = tk.PhotoImage(master=root, file=GUIDE_PATH)
        win = self.win = tk.Toplevel(root)
        win.title("사용 가이드")
        win.configure(bg=look.BG)
        width, height = self.image.width(), self.image.height()
        shown = min(height, win.winfo_screenheight() - 140)
        bar = ttk.Scrollbar(win)
        bar.pack(side="right", fill="y")
        canvas = tk.Canvas(
            win, width=width, height=shown, highlightthickness=0, bg=look.BG,
            scrollregion=(0, 0, width, height), yscrollincrement=40,
            yscrollcommand=bar.set,
        )
        canvas.pack(side="left", fill="both", expand=True)
        canvas.create_image(0, 0, image=self.image, anchor="nw")
        bar.configure(command=canvas.yview)
        x = max(0, (win.winfo_screenwidth() - width) // 2)
        win.geometry(f"+{x}+30")
        win.resizable(False, True)
        win.maxsize(win.winfo_screenwidth(), height)
        win.bind(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(-3 if e.delta > 0 else 3, "units"),
        )
        for key, amount, unit in (
            ("<Up>", -1, "units"), ("<Down>", 1, "units"),
            ("<Prior>", -1, "pages"), ("<Next>", 1, "pages"),
        ):
            win.bind(key, lambda e, a=amount, u=unit: canvas.yview_scroll(a, u))
        win.bind("<Escape>", lambda e: win.destroy())
        self.canvas = canvas
        theme.dark_title_bar(win)
        win.focus_set()


class NameDialog:
    """프리셋 이름을 받는 창. 확인하면 result 에 (이름, 복사 여부)가 들어간다."""

    def __init__(self, app, title, initial, taken, ask_copy=False):
        self.taken = taken  # 다른 프리셋들이 쓰는 이름
        self.result = None
        win = self.win = tk.Toplevel(app.root)
        win.title(title)
        win.transient(app.root)
        win.resizable(False, False)
        win.configure(bg=look.BG)
        px = app.theme.px
        win.geometry(f"+{app.root.winfo_rootx() + 80}+{app.root.winfo_rooty() + 60}")
        ttk.Label(win, text=title, style="Big.TLabel").pack(
            anchor="w", padx=px(24), pady=(px(20), 0)
        )
        ttk.Label(
            win, text=f"캐릭터나 사냥터처럼 알아보기 쉬운 이름 (최대 {PRESET_NAME_MAX}자)",
            style="Status.TLabel",
        ).pack(anchor="w", padx=px(24), pady=(px(4), px(14)))
        self.name = tk.StringVar(value=initial)
        self.name.trace_add("write", lambda *_: self.check())
        entry = ttk.Entry(win, textvariable=self.name, width=28, font=app.theme.font(12, "bold"))
        entry.pack(fill="x", padx=px(24))
        self.error = ttk.Label(win, text="", style="Error.TLabel")
        self.error.pack(anchor="w", padx=px(24), pady=(px(6), 0))
        self.copy = tk.BooleanVar(value=True)
        if ask_copy:
            ttk.Checkbutton(
                win, text="  지금 프리셋의 스킬을 복사해서 시작", variable=self.copy
            ).pack(anchor="w", padx=px(24), pady=(px(8), 0))
        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=px(24), pady=(px(18), px(22)))
        ttk.Button(
            buttons, text="취소", command=win.destroy, style="Tool.TButton", width=8
        ).pack(side="right", fill="y")
        self.ok_btn = ttk.Button(
            buttons, text="확인", command=self.ok, style="Start.TButton", width=10
        )
        self.ok_btn.pack(side="right", padx=(0, px(8)))
        win.bind("<Return>", lambda e: self.ok())
        win.bind("<Escape>", lambda e: win.destroy())
        app.theme.dark_title_bar(win)
        self.check()
        win.grab_set()
        entry.focus_set()
        entry.select_range(0, "end")
        entry.icursor("end")
        win.wait_window()

    def problem(self):
        name = self.name.get().strip()
        if not name:
            return "이름을 입력하세요."
        if len(name) > PRESET_NAME_MAX:
            return f"{PRESET_NAME_MAX}자까지 쓸 수 있습니다. (지금 {len(name)}자)"
        if name in self.taken:
            return "같은 이름의 프리셋이 있습니다."
        return None

    def check(self):
        problem = self.problem()
        # 빈 칸은 방금 지운 것일 수 있으니 빨간 글자 없이 버튼만 막는다
        self.error.configure(text="" if not self.name.get().strip() else problem or "")
        self.ok_btn.configure(state="disabled" if problem else "normal")

    def ok(self):
        if self.problem():
            return
        self.result = (self.name.get().strip(), self.copy.get())
        self.win.destroy()


class LayoutDialog:
    """창 배치, 감지 중 화면, 단축키를 정하는 창. 고르면 바로 적용되고 기억된다."""

    PREVIEW = 300  # 미리보기 그림 너비

    def __init__(self, app):
        self.app = app
        win = self.win = tk.Toplevel(app.root)
        win.title("창·단축키")
        win.transient(app.root)
        win.resizable(False, False)
        win.configure(bg=look.BG)
        px = app.theme.px
        sides = ttk.Frame(win)
        sides.pack(padx=px(24), pady=(px(20), 0))
        left, right = ttk.Frame(sides), ttk.Frame(sides)
        left.pack(side="left", anchor="n")
        right.pack(side="left", anchor="n", padx=(px(36), 0))
        self.build_layout(left, px)
        self.build_display(right, px)
        self.build_hotkeys(right, px)
        ttk.Button(
            win, text="닫기", command=win.destroy, style="Tool.TButton", width=8
        ).pack(anchor="e", padx=px(24), pady=(px(12), px(20)))
        win.bind("<Escape>", lambda e: win.destroy())
        self.refresh()
        app.theme.dark_title_bar(win)
        # 감지 중에는 타이머 창이 귀퉁이에 있어, 화면 가운데에 띄워야 잘리지 않는다
        x, y, w, h = arrange.work_area(app.hwnd())
        win.geometry(f"+{x + (w - win.winfo_reqwidth()) // 2}"
                     f"+{y + (h - win.winfo_reqheight()) // 2}")
        win.focus_set()

    def build_layout(self, side, px):
        app = self.app
        ttk.Label(side, text="창 배치", style="Big.TLabel").pack(anchor="w")
        ttk.Label(
            side, text="메이플은 자리만 옮기고, 타이머는 남는 공간에 맞춥니다.",
            style="Status.TLabel",
        ).pack(anchor="w", pady=(px(4), px(14)))
        self.preview = tk.Canvas(side, bg=look.FIELD, highlightthickness=0, bd=0)
        self.preview.pack()
        pickers = ttk.Frame(side)
        pickers.pack(fill="x", pady=px(16))
        self.buttons = {}
        for column, (who, title) in enumerate((("maple", "메이플 창"), ("timer", "타이머 창"))):
            box = ttk.Frame(pickers)
            box.grid(row=0, column=column, sticky="ew", padx=(px(20) if column else 0, 0))
            pickers.columnconfigure(column, weight=1, uniform="picker")
            box.columnconfigure((0, 1), weight=1)
            ttk.Label(box, text=title).grid(
                row=0, column=0, columnspan=2, sticky="w", pady=(0, px(6)))
            for i, (corner, label) in enumerate(arrange.CORNERS.items()):
                button = ttk.Button(
                    box, text=label, width=6,
                    command=lambda w=who, c=corner: app.pick_corner(w, c),
                )
                button.grid(row=1 + i // 2, column=i % 2, sticky="ew",
                            padx=(px(6) if i % 2 else 0, 0), pady=(0, px(6)))
                self.buttons[who, corner] = button
        self.auto = tk.BooleanVar()
        ttk.Checkbutton(
            side, text="  시작 버튼을 누르면 자동으로 배치", variable=self.auto,
            command=lambda: app.set_auto_layout(self.auto.get()),
        ).pack(anchor="w")
        self.reset_btn = ttk.Button(
            side, text="타이머 자리·크기 자동으로", command=app.reset_layout,
            style="Tool.TButton",
        )
        self.reset_btn.pack(anchor="w", pady=(px(14), 0))

    def build_display(self, side, px):
        app = self.app
        ttk.Label(side, text="감지 중 화면", style="Big.TLabel").pack(anchor="w")
        ttk.Label(
            side, text="창은 아무 데나 잡고 끌어 옮기세요. 게임을 꽉 찬 화면으로 하려면 "
                       "메이플을 창 모드 + 모니터와 같은 해상도로 두세요.",
            style="Status.TLabel", wraplength=px(300),
        ).pack(anchor="w", pady=(px(4), px(14)))
        self.top = tk.BooleanVar()
        ttk.Checkbutton(
            side, text="  항상 위에 표시", variable=self.top,
            command=lambda: app.set_display(top=self.top.get()),
        ).pack(anchor="w")
        self.clear_label = ttk.Label(side)
        self.clear_label.pack(anchor="w", pady=(px(14), px(6)))
        self.clear = ttk.Scale(
            side, from_=0, to=100 - OPACITY_LEAST, length=px(300), command=self.slide)
        self.clear.pack(anchor="w")

    def slide(self, value):
        opacity = 100 - round(float(value))
        self.clear_label.configure(text=f"투명도 {100 - opacity}%")
        if opacity != self.app.display["opacity"]:
            self.app.set_display(opacity=opacity)

    NO_KEY = "사용 안 함"

    def build_hotkeys(self, side, px):
        app = self.app
        ttk.Label(side, text="단축키", style="Big.TLabel").pack(anchor="w", pady=(px(28), px(10)))
        grid = ttk.Frame(side)
        grid.pack(fill="x")
        ttk.Label(grid, text="시작 / 정지").grid(row=0, column=0, sticky="w")
        self.key_btn = ttk.Button(
            grid, width=12, style="Tool.TButton",
            command=lambda: app.capture_key(app.set_hotkey))
        self.key_btn.grid(row=0, column=1, padx=(px(14), px(6)), sticky="ew")
        self.no_key_btn = ttk.Button(
            grid, text="해제", width=5, style="Quiet.TButton",
            command=lambda: app.set_hotkey(None))
        self.no_key_btn.grid(row=0, column=2)
        ttk.Label(grid, text="프로그램 실행").grid(row=1, column=0, sticky="w")
        self.launch = ttk.Combobox(
            grid, state="readonly", width=12, style="Preset.TCombobox",
            values=[self.NO_KEY, *(f"Ctrl+Alt+{chr(c)}" for c in range(65, 91))])
        self.launch.grid(row=1, column=1, padx=(px(14), px(6)), pady=(px(8), 0), sticky="ew")
        self.launch.bind("<<ComboboxSelected>>", self.launch_picked)
        self.launch.bind("<MouseWheel>", lambda e: "break")
        ttk.Label(
            side, text="프로그램 실행 단축키를 고르면 바탕 화면에 바로가기가 생깁니다.",
            style="Status.TLabel", wraplength=px(300),
        ).pack(anchor="w", pady=(px(10), 0))

    def launch_picked(self, _event):
        chosen = self.launch.get()
        self.launch.selection_clear()
        self.app.set_launch_key(None if chosen == self.NO_KEY else chosen[-1])

    def refresh(self):
        layout = self.app.layout
        for (who, corner), button in self.buttons.items():
            button.configure(style="On.TButton" if layout[who] == corner else "Off.TButton")
        self.auto.set(layout["on"])
        self.top.set(self.app.display["top"])
        clear = 100 - self.app.display["opacity"]
        self.clear_label.configure(text=f"투명도 {clear}%")
        if round(self.clear.get()) != clear:
            self.clear.set(clear)
        hotkey, letter = self.app.hotkey, self.app.launch_key
        self.key_btn.configure(text=key_name(hotkey))
        self.no_key_btn.configure(state="disabled" if hotkey is None else "normal")
        self.launch.set(f"Ctrl+Alt+{letter}" if letter else self.NO_KEY)
        self.reset_btn.configure(state="normal" if layout["custom"] else "disabled")
        # 화면을 줄여 그린 그림
        c, px = self.preview, self.app.theme.px
        c.delete("all")
        area, game, timer = self.app.layout_plan()
        ratio = px(self.PREVIEW) / area[2]
        c.configure(width=px(self.PREVIEW), height=round(area[3] * ratio))
        for (x, y, w, h), text, fill, ink in (
            (game, "메이플", look.RAISED, look.TEXT), (timer, "타이머", look.ACCENT, look.ON_ACCENT),
        ):
            x, y = (x - area[0]) * ratio, (y - area[1]) * ratio
            w, h = w * ratio, h * ratio
            c.create_rectangle(x + 2, y + 2, x + w - 2, y + h - 2, width=0, fill=fill)
            c.create_text(x + w / 2, y + h / 2, text=text, fill=ink,
                          font=self.app.theme.font(9, "bold"))


class App:
    MAX_NOTES = 12  # 업데이트 창이 화면보다 길어지지 않게
    update_notes = ()  # 새 버전에서 바뀐 점

    def __init__(self, root):
        self.root = root
        self.rows = []
        self.saved = None  # 저장된 설정. 바꾼 내용이 있으면 None
        self.on_disk = None  # 파일에 있는 설정
        self.edited = False  # 카드를 고쳤는데 아직 저장하지 않았는지
        self.busy = False
        self.capture = None  # (행, 안내 창)
        self.ui_queue = queue.Queue()  # 다른 스레드 → UI

        self.hotkey = None  # 시작/정지 키
        self.hotkey_at = 0  # 이 시각까지는 시작/정지 키를 무시한다

        self.player = Player()
        self.engine = Engine(
            self._on_done, self._on_answered,
            lambda: "repeat" in (self.options["sound"], self.options["visual"]),
        )
        self.listener = KeyListener(self._on_key)
        self.poller = KeyPoller(
            self._on_key,
            lambda: KeyPoller.ALL_KEYS if self.capture
            else {*self.engine.keys(), *([self.hotkey] if self.hotkey else [])},
        )

        root.title("설치기 타이머")
        theme = self.theme = look.Theme(root)
        px = theme.px
        body = self.body = ttk.Frame(root, padding=(px(20), px(18), px(20), px(20)))
        body.pack(fill="both", expand=True)

        # 위: 지금 상태 + 알림 도구
        head = ttk.Frame(body)
        head.pack(fill="x", pady=(0, px(16)))
        self.guide = None
        self.guide_btn = ttk.Button(
            head, text="?", width=2, command=self.show_guide, style="Tool.TButton"
        )
        self.guide_btn.pack(side="right", padx=(px(8), 0))
        self.color_btn = ttk.Button(
            head, text=" 글자 색", compound="left", width=9,
            command=self.pick_color, style="Tool.TButton",
        )
        self.color_btn.pack(side="right", padx=(px(8), 0))
        self.layout_btn = ttk.Button(
            head, text="창·단축키", width=8, command=self.show_layout, style="Tool.TButton"
        )
        self.layout_btn.pack(side="right", padx=(px(8), 0))
        self.visual_btn = ttk.Button(
            head, width=13, command=lambda: self.toggle_option("visual")
        )
        self.visual_btn.pack(side="right", padx=(px(8), 0))
        self.sound_btn = ttk.Button(
            head, width=9, command=lambda: self.toggle_option("sound")
        )
        self.sound_btn.pack(side="right", padx=(px(12), 0))
        self.state_label = ttk.Label(head, style="Big.TLabel")
        self.state_label.pack(anchor="w")
        self.status = tk.StringVar()
        ttk.Label(
            head, textvariable=self.status, style="Status.TLabel", wraplength=px(355)
        ).pack(anchor="w")

        # 프리셋: 고르기 · 이름 변경 | 새로 만들기 · 삭제
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, px(14)))
        ttk.Label(bar, text="프리셋", style="Status.TLabel").pack(
            side="left", padx=(0, px(10))
        )
        self.preset_box = ttk.Combobox(
            bar, state="readonly", width=18, style="Preset.TCombobox",
            font=theme.font(11, "bold"),
        )
        self.preset_box.pack(side="left", fill="y")
        self.preset_box.bind("<<ComboboxSelected>>", self.preset_picked)
        self.preset_box.bind("<MouseWheel>", lambda e: "break")  # 휠로 실수로 바뀌지 않게
        self.rename_btn = ttk.Button(
            bar, text="이름 변경", command=self.rename_preset, style="Tool.TButton"
        )
        self.rename_btn.pack(side="left", fill="y", padx=(px(8), 0))
        self.delete_btn = ttk.Button(
            bar, text="삭제", command=self.delete_preset, style="Quiet.TButton", width=5
        )
        self.delete_btn.pack(side="right", fill="y")
        self.new_btn = ttk.Button(
            bar, text="+ 새 프리셋", command=self.new_preset, style="Tool.TButton"
        )
        self.new_btn.pack(side="right", fill="y", padx=(0, px(4)))

        # 가운데: 스킬 카드. 화면보다 길어지면 스크롤
        area = self.area = ttk.Frame(body)
        area.pack(fill="both", expand=True)
        self.view = tk.Canvas(area, bg=look.BG, highlightthickness=0, bd=0)
        self.view.pack(side="left", fill="both", expand=True)
        self.view_bar = ttk.Scrollbar(area, command=self.view.yview)
        self.view.configure(yscrollcommand=self.view_bar.set, yscrollincrement=px(20))
        self.table = ttk.Frame(self.view)
        self.columns = CARD_COLUMNS
        self.add_btn = ttk.Button(
            self.table, text="+ 스킬 추가", command=self.add_blank_row,
            style="Add.TButton",
        )
        self.table_item = self.view.create_window(0, 0, window=self.table, anchor="nw")
        self.table.bind("<Configure>", lambda e: self.fit_list())
        self.view.bind("<Configure>", lambda e: self.fit_list())
        area.bind("<Configure>", lambda e: self.fit_columns(e.width))
        root.bind("<MouseWheel>", self.scroll_list)

        # 아래: 감지 조건 + 저장·시작
        actions = ttk.Frame(body)
        # 창이 낮아지면 버튼이 아니라 카드 목록이 줄어들게 먼저 자리를 준다
        actions.pack(side="bottom", fill="x", pady=(px(8), 0), before=area)
        self.start_btn = ttk.Button(
            actions, text="시작", command=self.toggle, style="Start.TButton", width=24
        )
        self.start_btn.pack(side="right", fill="y")
        self.save_btn = ttk.Button(
            actions, text="저장", command=self.save, style="Tool.TButton", width=12
        )
        self.save_btn.pack(side="right", fill="y", padx=(0, px(8)))
        self.maple_only = tk.BooleanVar()
        self.maple_chk = ttk.Checkbutton(
            actions, text="  메이플 창이 활성일 때만 감지",
            variable=self.maple_only, command=self.mark_dirty,
        )
        self.maple_chk.pack(side="left")
        self.update_btn = ttk.Button(actions, width=14, command=self.click_update)
        self.update_btn.pack(side="left", padx=(px(20), 0))
        self.set_update("unknown")
        theme.dark_title_bar(root)
        self.live = LiveView(self, root, self.status)
        self.layout_win = None
        self.placed = None  # 자동으로 놓은 (기준 사각형, 실제로 놓인 사각형)
        self.game_size = None  # 배치할 때의 메이플 창 크기
        self.next_watch = 0

        config, from_file = load_config()
        self.maple_only.set(config["maple_only"])
        self.options = {k: config[k] for k in ("sound", "visual", "text_color")}
        self.layout = dict(config["layout"])
        self.display = dict(config["display"])
        self.hotkey = config["hotkey"]
        self.launch_key = config["launch_key"]
        self.presets = [dict(p) for p in config["presets"]]  # 저장된 내용 기준
        self.current = config["preset"]
        if from_file:
            self.on_disk = config
        self.overlay = Overlay(root)
        self.apply_color()
        self.show_presets()
        for s in config["skills"]:
            self.rows.append(Row(self, s))
        self.layout_rows()
        # 카드 목록을 뺀 나머지의 크기로 정한다. 스크롤 막대가 보이는지에 따라 달라지지 않게
        root.update_idletasks()
        self.edit_least = (
            body.winfo_reqwidth() - area.winfo_reqwidth() + self.view.winfo_reqwidth(),
            body.winfo_reqheight() - area.winfo_reqheight() + px(150),
        )
        self.limit_size()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Configure>", self.window_changed)
        self.edited = not from_file  # 처음 켰을 때의 예시 카드는 아직 저장 전
        if from_file and config["skills"] and all(
            os.path.exists(sound_path(s["name"])) for s in config["skills"] if s["voice"]
        ):
            self.saved = config
            self.status.set("저장된 설정을 불러왔습니다. 시작을 누르세요.")
        else:
            self.status.set("키와 초를 넣고 저장을 누르세요.")

        self.player.start()
        self.engine.start()
        self.listener.start()
        self.listener.ready.wait(5)
        self.poller.start()
        self.refresh_state()
        self.tick()

    # ----- 업데이트 -----

    UPDATE_LOOKS = {
        "unknown": ("업데이트 확인", "Off.TButton"),
        "checking": ("확인 중...", "Off.TButton"),
        "latest": ("최신 버전", "Off.TButton"),
        "available": ("업데이트 있음", "On.TButton"),
        "installing": ("업데이트 중...", "On.TButton"),
    }

    def update_text(self):
        """업데이트할지 물을 때 보여줄 글. 바뀐 점을 알면 함께 적는다."""
        text = "새 버전을 받고 앱을 다시 켭니다."
        if self.saved is None:
            text += "\n저장하지 않은 입력값은 사라집니다."
        notes = self.update_notes
        if notes:
            shown = notes[:self.MAX_NOTES]
            if len(notes) > len(shown):
                shown = [*shown, f"그 밖에 {len(notes) - len(shown)}가지"]
            text = "새로 바뀐 점\n" + "\n".join(f"• {n}" for n in shown) + "\n\n" + text
        return text

    def set_update(self, state):
        self.update_state = state
        text, style = self.UPDATE_LOOKS[state]
        self.update_btn.configure(text=text, style=style)

    def watch_updates(self):
        """켤 때 한 번, 그 뒤로 1시간마다 확인한다. 감지 중에도 확인만은 한다."""
        self.check_update()
        self.root.after(UPDATE_EVERY, self.watch_updates)

    def check_update(self, asked=False):
        """asked: 사용자가 버튼을 눌렀는지. 아니면 실패해도 조용히 넘어간다."""
        if self.update_state in ("checking", "installing"):
            return
        before = self.update_state
        self.set_update("checking")

        def work():
            notes = None
            try:
                latest = updater.latest_version()
                result = "available" if latest > updater.local_version() else "latest"
            except Exception:  # 인터넷 끊김 등. 알고 있던 상태로 되돌린다
                result = None
            if result == "available":
                try:
                    notes = updater.changes(latest)
                except Exception:  # 바뀐 점을 못 받아도 업데이트는 할 수 있다
                    pass
            self.ui_queue.put(("checked", (result, before, asked, notes)))

        threading.Thread(target=work, daemon=True).start()

    def click_update(self):
        if self.update_state in ("checking", "installing"):
            return
        if self.update_state != "available":
            self.check_update(asked=True)
            return
        if self.engine.running or self.busy:
            self.status.set("정지한 뒤에 업데이트할 수 있습니다.")
            return
        if not messagebox.askokcancel("업데이트", self.update_text(), parent=self.root):
            return
        self.set_update("installing")
        self.busy = True
        self.status.set("새 버전을 받는 중...")
        self.refresh_state()

        def work():
            try:
                updater.install()
                self.ui_queue.put(("installed", None))
            except Exception as e:
                self.ui_queue.put(("install_failed", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def restart(self):
        """새 앱이 켜지면서 이 앱을 끈다. 새 앱이 못 켜지면 이 앱이 그대로 남는다."""
        self.status.set("업데이트했습니다. 다시 켜는 중...")
        command = [sys.executable, *sys.argv[1:]]
        if not updater.FROZEN:
            command.insert(1, os.path.abspath(__file__))
        try:
            subprocess.Popen(command, cwd=APP_DIR)
        except OSError:
            self.restart_failed()
        else:
            self.root.after(15000, self.restart_failed)

    def restart_failed(self):
        self.busy = False
        self.set_update("unknown")
        self.refresh_state()
        self.status.set("업데이트했습니다. 앱을 껐다가 다시 켜 주세요.")

    # ----- 행 -----

    def layout_rows(self):
        for i, row in enumerate(self.rows):
            row.place(i)
        self.put_card(self.add_btn, len(self.rows))
        used = len(self.rows) // self.columns + 1
        for line in range(max(self.table.grid_size()[1], used)):
            self.table.rowconfigure(line, minsize=self.theme.px(76) if line < used else 0)
        for col in range(max(self.table.grid_size()[0], self.columns)):
            shown = col < self.columns
            self.table.columnconfigure(
                col, weight=1 if shown else 0, uniform="card" if shown else "")

    def put_card(self, widget, index):
        gap = self.theme.px(12)
        line, col = divmod(index, self.columns)
        widget.grid(
            row=line, column=col, sticky="nswe", pady=(0, gap),
            padx=(gap * col // self.columns, gap - gap * (col + 1) // self.columns),
        )

    def fit_columns(self, width):
        """창 너비에 맞는 카드 열 수. 스크롤 막대가 생겨도 열 수가 바뀌지 않게 바깥 너비로 센다."""
        columns = max(1, (width + self.theme.px(8)) // self.theme.px(CARD_WIDTH))
        if columns != self.columns:
            self.columns = columns
            self.layout_rows()

    def fit_list(self):
        px, height = self.theme.px, self.table.winfo_reqheight()
        room = max(px(160), self.root.winfo_screenheight() - px(320))
        # 손으로 창 크기를 바꾸기 전까지는 이 크기에 맞춰 창이 저절로 커진다
        self.view.configure(width=px(CARD_WIDTH) * CARD_COLUMNS, height=min(height, room))
        width, shown = self.view.winfo_width(), self.view.winfo_height()
        self.view.itemconfigure(self.table_item, width=width)
        self.view.configure(scrollregion=(0, 0, width, max(height, shown)))
        if height > shown > 1:
            self.view_bar.pack(side="right", fill="y", padx=(px(6), 0), before=self.view)
        else:
            self.view_bar.pack_forget()

    def scroll_list(self, event):
        # 효과음·가이드 창에서 굴린 휠은 무시
        if event.widget.winfo_toplevel() is self.root and self.view_bar.winfo_ismapped():
            self.view.yview_scroll(-3 if event.delta > 0 else 3, "units")

    def add_blank_row(self):
        self.rows.append(Row(self, new_skill()))
        self.layout_rows()
        self.root.update_idletasks()
        self.view.yview_moveto(1.0)
        self.mark_dirty()

    def remove_row(self, row):
        self.rows.remove(row)
        row.destroy()
        self.layout_rows()
        self.mark_dirty()

    def mark_dirty(self):
        self.saved = None
        self.edited = True
        self.status.set("바뀐 내용이 있습니다. 저장해야 시작할 수 있습니다.")
        self.refresh_state()

    def refresh_state(self):
        running = self.engine.running
        edit = "disabled" if running or self.busy else "normal"
        for row in self.rows:
            for w in (row.key_btn, row.name_entry, row.sec_entry, row.voice_chk,
                      row.effect_chk, row.effect_btn, row.del_btn):
                w.configure(state=edit)
        for w in (self.add_btn, self.maple_chk, self.save_btn,
                  self.rename_btn, self.new_btn):
            w.configure(state=edit)
        self.preset_box.configure(state="disabled" if edit == "disabled" else "readonly")
        self.delete_btn.configure(
            state="normal" if edit == "normal" and len(self.presets) > 1 else "disabled"
        )
        can_start = self.saved is not None and not self.busy
        if running:
            state = "감지 중"
        elif self.busy:
            state = "업데이트 중" if self.update_state == "installing" else "저장 중"
        else:
            state = "준비됨" if self.saved is not None else "저장 필요"
        # 다음에 눌러야 할 버튼 하나만 강조한다
        need_save = not running and not self.busy and self.saved is None
        self.save_btn.configure(style="Start.TButton" if need_save else "Tool.TButton")
        self.state_label.configure(
            text=state, foreground=look.ACCENT if running else look.TEXT
        )
        self.start_btn.configure(state="normal" if can_start else "disabled")
        for button, label, name in (
            (self.sound_btn, "소리", "sound"), (self.visual_btn, "시각효과", "visual"),
            (self.live.sound_btn, "소리", "sound"),
            (self.live.visual_btn, "시각효과", "visual"),
        ):
            mode = self.options[name]
            button.configure(
                text=f"{label} {MODE_NAMES[mode]}",
                style={"on": "On.TButton", "repeat": "Repeat.TButton",
                       "off": "Off.TButton"}[mode],
            )

    def toggle_option(self, name):
        """소리·시각효과: 켜짐 → 반복 → 꺼짐 순서로 바뀐다.

        감지 중에도 바로 적용되고, 따로 저장을 누르지 않아도 기억한다.
        """
        mode = self.options[name] = MODES[(MODES.index(self.options[name]) + 1) % len(MODES)]
        if self.options["sound"] == "off":
            self.player.clear()
        if self.options["visual"] == "off":
            self.overlay.clear()
        elif self.options["visual"] != "repeat":
            self.overlay.release()  # 남겨 둔 글자는 곧 사라지게
        self.save_options()
        self.refresh_state()
        label = "소리" if name == "sound" else "글자"
        self.status.set({
            "on": f"{label} 켜짐: 0초가 되면 한 번 알립니다.",
            "repeat": f"{label} 반복: 0초가 된 뒤 그 스킬 키를 누르거나 칸을 클릭할 때까지 계속 알립니다.",
            "off": f"{label} 꺼짐: {label}로는 알리지 않습니다.",
        }[mode])

    def save_options(self):
        """소리·글자 색·프리셋 목록처럼 저장 버튼 없이 바로 기억하는 것들."""
        if self.on_disk is None:
            return  # 아직 저장한 적이 없으면 저장 버튼을 누를 때 함께 저장된다
        try:
            config = self.disk_config(self.on_disk["maple_only"])
            save_config(config)
            self.on_disk = config
        except OSError as e:
            self.status.set(f"바뀐 설정을 저장하지 못했습니다: {e}")

    def disk_config(self, maple_only):
        presets = [{"name": p["name"], "skills": list(p["skills"])} for p in self.presets]
        return {
            "maple_only": maple_only, "text_color": self.options["text_color"],
            "sound_mode": self.options["sound"], "visual_mode": self.options["visual"],
            # 예전 버전은 켜짐/꺼짐만 안다
            "sound_on": self.options["sound"] != "off",
            "visual_on": self.options["visual"] != "off",
            "layout": dict(self.layout), "display": dict(self.display),
            "hotkey": self.hotkey, "launch_key": self.launch_key,
            "presets": presets, "preset": self.current,
            # 예전 버전으로 되돌려도 지금 프리셋은 쓸 수 있게 남겨 둔다
            "skills": presets[self.current]["skills"],
        }

    # ----- 프리셋 -----

    def show_presets(self):
        self.preset_box.configure(values=[p["name"] for p in self.presets])
        self.preset_box.current(self.current)
        self.preset_box.selection_clear()

    def preset_picked(self, _event):
        index = self.preset_box.current()
        self.root.focus_set()  # 고른 뒤 드롭다운에 포커스 테두리가 남지 않게
        if index == self.current or not self.settle_edits("프리셋 바꾸기"):
            self.show_presets()
            return
        self.switch_preset(index)

    def settle_edits(self, title):
        """저장하지 않은 카드가 있으면 물어본다. 계속해도 되면 True."""
        if not self.edited:
            return True
        name = self.presets[self.current]["name"]
        answer = messagebox.askyesnocancel(
            title,
            f"'{name}'에 저장하지 않은 내용이 있습니다.\n\n"
            "예: 저장하고 넘어가기\n아니요: 고친 내용 버리기",
            parent=self.root,
        )
        if answer is None:
            return False
        if answer:
            try:
                self.presets[self.current]["skills"] = self.read_rows()
            except ValueError as e:
                messagebox.showwarning(title, f"저장하지 못했습니다.\n{e}", parent=self.root)
                return False
        elif self.on_disk:
            self.maple_only.set(self.on_disk["maple_only"])
        return True

    def switch_preset(self, index, message=None):
        """index 번째 프리셋의 카드를 펼치고, 필요한 음성을 만든다."""
        self.current = index
        self.show_presets()
        for row in self.rows:
            row.destroy()
        skills = self.presets[index]["skills"]
        self.rows = [Row(self, s) for s in skills]
        self.layout_rows()
        self.view.yview_moveto(0)
        self.edited = False
        self.saved = None
        name = self.presets[index]["name"]
        if self.on_disk is None and not any(p["skills"] for p in self.presets):
            # 한 번도 저장하지 않았다면 파일은 저장 버튼을 누를 때 만든다
            self.status.set(f"'{name}' 프리셋입니다. 스킬을 넣고 저장을 누르세요.")
            self.refresh_state()
            return
        config = self.disk_config(self.maple_only.get())
        try:
            save_config(config)
            self.on_disk = config
        except OSError as e:
            self.status.set(f"프리셋을 기억하지 못했습니다: {e}")
        if not skills:
            self.status.set(message or f"'{name}' 프리셋입니다. 스킬을 넣고 저장을 누르세요.")
            self.refresh_state()
            return
        self.prepare(config, message or f"'{name}' 프리셋을 불러왔습니다. 시작을 누르세요.")

    def rename_preset(self):
        name = self.presets[self.current]["name"]
        others = {p["name"] for p in self.presets} - {name}
        dialog = NameDialog(self, "프리셋 이름 변경", name, others)
        if not dialog.result or dialog.result[0] == name:
            return
        self.presets[self.current]["name"] = dialog.result[0]
        self.show_presets()
        self.save_options()
        self.status.set(f"이름을 '{dialog.result[0]}'(으)로 바꿨습니다.")

    def new_preset(self):
        taken = {p["name"] for p in self.presets}
        n = len(self.presets) + 1
        while f"프리셋 {n}" in taken:
            n += 1
        dialog = NameDialog(self, "새 프리셋", f"프리셋 {n}", taken, ask_copy=True)
        if not dialog.result or not self.settle_edits("새 프리셋"):
            return
        name, copy = dialog.result
        skills = list(self.presets[self.current]["skills"]) if copy else []
        self.presets.append({"name": name, "skills": skills})
        self.switch_preset(len(self.presets) - 1, f"'{name}' 프리셋을 만들었습니다." + (
            " 시작을 누르세요." if skills else " 스킬을 넣고 저장을 누르세요."
        ))

    def delete_preset(self):
        if len(self.presets) < 2:
            return
        name = self.presets[self.current]["name"]
        if not messagebox.askyesno(
            "프리셋 삭제",
            f"'{name}' 프리셋과 그 안의 스킬을 지울까요?\n되돌릴 수 없습니다.",
            icon="warning", default="no", parent=self.root,
        ):
            return
        del self.presets[self.current]
        self.switch_preset(
            max(0, self.current - 1), f"'{name}' 프리셋을 지웠습니다."
        )

    def apply_color(self):
        color = self.options["text_color"]
        self.overlay.set_color(color)
        self.color_swatch = self.theme.box(color, look.TEXT, radius=8, size=16)
        self.color_btn.configure(image=self.color_swatch)

    def pick_color(self):
        """글자 색도 소리·시각효과처럼 바로 적용되고 기억된다."""
        _, color = colorchooser.askcolor(
            self.options["text_color"], parent=self.root, title="글자 색 고르기"
        )
        if not color:
            return
        self.options["text_color"] = color.lower()
        self.apply_color()
        self.save_options()
        # 메이플이 떠 있으면 바뀐 색을 바로 보여준다
        self.overlay.show("글자 색")

    key_name = staticmethod(key_name)  # LiveView 가 쓴다

    def show_guide(self):
        if self.guide and self.guide.win.winfo_exists():
            self.guide.win.deiconify()
            self.guide.win.lift()
            self.guide.win.focus_set()
            return
        try:
            self.guide = GuideWindow(self.root, self.theme)
        except tk.TclError as e:
            messagebox.showerror("사용 가이드", f"가이드 그림을 열지 못했습니다.\n{e}")

    def pick_effect(self, row):
        EffectPicker(self, row)

    # ----- 키 지정 -----

    def capture_key(self, apply):
        """누른 키를 받아 apply(키)를 부른다."""
        if self.capture:
            return
        win = tk.Toplevel(self.root)
        win.title("키 지정")
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(bg=look.BG)
        px = self.theme.px
        ttk.Label(win, text="사용할 키를 누르세요", style="Big.TLabel").pack(
            padx=px(48), pady=(px(32), px(4))
        )
        ttk.Label(
            win, text="마우스 옆 버튼도 됩니다. 창을 닫으면 취소됩니다.", style="Status.TLabel"
        ).pack(padx=px(48), pady=(0, px(32)))
        self.theme.dark_title_bar(win)
        win.geometry(f"+{self.root.winfo_rootx() + 80}+{self.root.winfo_rooty() + 60}")
        win.bind("<Key>", lambda e: self.capture_from_window(win, e))
        win.protocol("WM_DELETE_WINDOW", self.end_capture)
        self.capture = (apply, win)
        win.grab_set()
        win.focus_force()

    def capture_from_window(self, win, event):
        """전역 감지가 0.3초 안에 못 잡으면, 창이 직접 받은 키로 지정하고 알려준다."""
        key = {
            "Shift_L": 0xA0, "Shift_R": 0xA1, "Control_L": 0xA2,
            "Control_R": 0xA3, "Alt_L": 0xA4, "Alt_R": 0xA5,
        }.get(event.keysym, event.keycode)

        def fallback():
            if not self.capture or self.capture[1] is not win:
                return
            if key in (0, 0xE5):  # 한글 입력 중이라 어떤 키인지 알 수 없음
                messagebox.showwarning(
                    "키 지정", "한/영 키로 영문으로 바꾼 뒤 다시 눌러 주세요.", parent=win
                )
                return
            self.end_capture(key)
            messagebox.showwarning(
                "키 감지",
                "키는 지정했지만, 이 PC에서 전역 키 감지가 막혀 있습니다.\n"
                "이대로면 게임 중에 타이머가 시작되지 않을 수 있습니다.\n"
                "보안 프로그램이나 게임 보안이 막는 경우일 수 있습니다.",
            )

        self.root.after(300, fallback)
        return "break"

    def set_hotkey(self, key):
        """시작/정지 키를 바꾼다. None 이면 쓰지 않는다."""
        used = {s["key"] for p in self.presets for s in p["skills"]}
        if key is not None and key in used | {row.key for row in self.rows}:
            messagebox.showwarning(
                "단축키", f"{key_name(key)}은(는) 스킬 키로 쓰고 있습니다. 다른 키를 골라 주세요.",
                parent=self.layout_win.win)
            return
        self.hotkey = key
        self.save_options()
        self.refresh_dialog()

    def press_hotkey(self):
        """시작/정지 키를 눌렀다. 다른 프로그램에서 글을 쓰다 눌린 것은 무시한다."""
        in_game = is_maple_active()
        if self.root.grab_current() or not (
                in_game or not self.maple_only.get()
                or user32.GetForegroundWindow() == self.hwnd()):
            return
        if not self.engine.running and (self.saved is None or self.busy):
            self.status.set("저장한 뒤에 시작할 수 있습니다.")
            return
        self.toggle()
        if in_game and not self.engine.running:
            # 커진 설정 화면이 게임을 가리지 않게 게임 뒤로 보낸다 (NOSIZE|NOMOVE|NOACTIVATE)
            user32.SetWindowPos(self.hwnd(), maple_hwnd(), 0, 0, 0, 0, 0x13)

    def set_launch_key(self, letter):
        """앱을 켜는 단축키. 바탕 화면 바로가기를 만드는 동안 창이 멈추지 않게 따로 돌린다."""
        self.status.set("바로가기를 만드는 중..." if letter else "단축키를 빼는 중...")

        def work():
            try:
                set_launch_key(letter)
                self.ui_queue.put(("launch_key", (letter, None)))
            except Exception as e:
                self.ui_queue.put(("launch_key", (letter, str(e))))

        threading.Thread(target=work, daemon=True).start()

    def end_capture(self, key=None):
        apply, win = self.capture
        self.hotkey_at = time.monotonic() + 0.5  # 지정하려고 누른 키로 바로 시작되지 않게
        self.capture = None
        win.destroy()
        if key is not None:
            apply(key)

    def _on_key(self, key):  # 키 감지 스레드
        if self.capture:
            self.ui_queue.put(("key", key))
            return
        if key == self.hotkey:
            # 감지 경로가 둘이라 같은 누름이 두 번 온다. 두 번 바뀌지 않게 잠깐 막는다
            now = time.monotonic()
            if now >= self.hotkey_at:
                self.hotkey_at = now + 0.3
                self.ui_queue.put(("hotkey", None))
            return
        self.engine.on_key(key)

    def _on_done(self, skill, first):  # 타이머 스레드
        """first: 0초가 된 첫 알림. 아니면 키를 누르기 전까지 되풀이하는 알림."""
        sound = self.options["sound"]
        if sound == "repeat" or (first and sound == "on"):
            # 되풀이할 때는 앞 소리가 끝난 뒤에만 넣어 소리가 쌓이지 않게 한다
            if first or self.player.idle():
                self.player.play_skill(skill)
        self.ui_queue.put(("show", (skill["name"], first)))

    def _on_answered(self, skill):  # 반복 알림이 꺼졌다 (키를 눌렀거나 칸을 클릭)
        self.ui_queue.put(("answered", skill["name"]))

    # ----- 저장 / 시작 -----

    def read_rows(self):
        skills = []
        for i, row in enumerate(self.rows, 1):
            name = row.name.get().strip()
            sec_text = row.seconds.get().strip()
            if row.key is None and not name and not sec_text:
                continue  # 빈 줄은 무시
            label = name or f"{i}번째 줄"
            if not name:
                raise ValueError(f"{label}: 스킬 이름을 입력하세요.")
            if row.key is None:
                raise ValueError(f"{label}: 키를 지정하세요. 안 쓰는 줄은 삭제하세요.")
            try:
                seconds = float(sec_text)
            except ValueError:
                seconds = 0
            if not (math.isfinite(seconds) and seconds > 0):
                raise ValueError(f"{label}: 초는 0보다 큰 숫자로 입력하세요.")
            skills.append({
                "key": row.key, "name": name, "seconds": seconds,
                "voice": row.voice.get(), "effect_on": row.effect_on.get(),
                "effect": row.effect,
            })
        if not skills:
            raise ValueError("스킬을 하나 이상 입력하세요.")
        return skills

    def save(self):
        try:
            skills = self.read_rows()
        except ValueError as e:
            messagebox.showwarning("저장", str(e))
            return
        for row in [r for r in self.rows
                    if r.key is None and not r.name.get().strip()]:
            self.rows.remove(row)
            row.destroy()
        self.layout_rows()

        before = self.presets[self.current]["skills"]
        self.presets[self.current]["skills"] = skills
        config = self.disk_config(self.maple_only.get())
        try:
            save_config(config)
        except OSError as e:
            self.presets[self.current]["skills"] = before
            messagebox.showerror("저장", f"저장하지 못했습니다.\n{e}")
            return
        self.on_disk = config
        self.edited = False
        self.prepare(config, "저장했습니다. 시작을 누르세요.")

    def prepare(self, config, message):
        """음성을 만든 뒤 시작할 수 있게 한다. 이미 있으면 바로."""
        skills = config["skills"]
        texts = [s["name"] for s in skills if s["voice"]]
        if all(os.path.exists(sound_path(t)) for t in texts):
            self.saved = config
            self.status.set(message)
            self.refresh_state()
            return
        self.busy = True
        self.status.set("음성을 만드는 중...")
        self.refresh_state()

        def work():
            try:
                synthesize(texts)
                self.ui_queue.put(("saved", (config, message)))
            except Exception as e:
                self.ui_queue.put(("save_failed", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def toggle(self):
        if self.engine.running:
            self.remember_size()
            self.engine.stop_timers()
            self.player.clear()
            self.overlay.clear()
            self.placed = None
            self.live.hide()
            self.apply_display()
            self.body.pack(fill="both", expand=True)
            self.status.set("정지했습니다.")
            self.show_edit_window()
        else:
            skills = self.saved["skills"]
            # 손으로 바꾼 크기인지 아닌지까지 되돌리려고, 저절로 정해진 크기면 비워 둔다
            root = self.root
            root.update_idletasks()
            natural = (root.winfo_reqwidth(), root.winfo_reqheight())
            size = (root.winfo_width(), root.winfo_height())
            self.edit_zoomed = root.state() == "zoomed"
            if not self.edit_zoomed:
                self.edit_size = "" if size == natural else f"{size[0]}x{size[1]}"
            self.engine.start_timers(skills, self.saved["maple_only"])
            root.focus_set()
            self.body.pack_forget()
            self.live.show(skills, self.presets[self.current]["name"])
            self.status.set("스킬 키를 누르면 시작됩니다. 정지는 버튼을 꾹 누르세요.")
            self.apply_display()
            self.arrange_windows()
        self.refresh_state()

    # ----- 창 크기와 배치 -----

    edit_size = ""  # 설정 화면의 창 크기. 비어 있으면 내용에 맞춘다
    edit_zoomed = False

    def hwnd(self):
        return user32.GetAncestor(self.root.winfo_id(), 2)  # GA_ROOT

    def window_rect(self):
        return arrange.visible_rect(self.hwnd())

    def move_window(self, x, y):
        arrange.place(self.hwnd(), (x, y, 0, 0))

    def apply_display(self):
        """항상 위, 투명도, 창 버튼 숨기기. 감지 중에만 적용하고 설정 화면은 보통 창으로 둔다."""
        live = self.engine.running
        top = live and self.display["top"]
        self.root.attributes(
            "-topmost", top, "-alpha", self.display["opacity"] / 100 if live else 1.0)
        # 위에 떠 있는 창을 눌러도 게임이 활성 상태를 잃지 않게 한다
        # NOACTIVATE. 그러면 작업 표시줄에서 빠지므로 APPWINDOW 도 함께 준다
        hwnd, bits = self.hwnd(), 0x08000000 | 0x40000
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, style | bits if top else style & ~bits)
        # 게임 중에 잘못 누르지 않게 최소화·최대화·닫기 버튼을 뺀다 (SYSMENU|MINIMIZEBOX|MAXIMIZEBOX)
        buttons = 0x80000 | 0x20000 | 0x10000
        style = user32.GetWindowLongW(hwnd, -16)
        user32.SetWindowLongW(hwnd, -16, style & ~buttons if live else style | buttons)
        # 바뀐 테두리를 바로 그린다 (NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)

    def set_display(self, **changes):
        self.display.update(changes)
        self.apply_display()
        self.save_soon()

    def save_soon(self):
        """끄는 동안 계속 쓰지 않고, 손을 멈추면 바로 저장한다."""
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
        self.save_timer = self.root.after(300, self.save_now)

    save_timer = None

    def save_now(self):
        self.save_timer = None
        self.remember_size()
        self.save_options()

    def window_changed(self, event):
        if event.widget is self.root and self.placed and self.window_rect() != self.placed[1]:
            self.save_soon()

    def limit_size(self):
        """화면마다 줄일 수 있는 한계가 다르다. 설정 화면은 버튼이 잘리지 않는 크기까지."""
        px, root = self.theme.px, self.root
        if self.engine.running:
            root.minsize(px(LIVE_LEAST[0]), px(LIVE_LEAST[1]))
        else:
            root.minsize(*self.edit_least)

    def show_edit_window(self):
        """설정 화면 크기로 되돌린다. 자동 배치를 쓰면 고른 귀퉁이에 붙인 채로 커진다."""
        root = self.root
        if user32.IsIconic(self.hwnd()):
            user32.ShowWindow(self.hwnd(), 4)  # 최소화된 채로는 크기를 되돌릴 수 없다
        elif root.state() == "zoomed":
            root.state("normal")
        self.limit_size()
        root.geometry(self.edit_size)
        root.update_idletasks()
        hwnd = self.hwnd()
        rect, area = arrange.visible_rect(hwnd), arrange.work_area(hwnd)
        if self.layout["on"]:
            rect = arrange.corner_rect(self.layout["timer"], rect[2:], area)
        else:  # 귀퉁이에 있던 작은 창이 커지면서 화면 밖으로 나가지 않게
            rect = (max(area[0], min(rect[0], area[0] + area[2] - rect[2])),
                    max(area[1], min(rect[1], area[1] + area[3] - rect[3])), *rect[2:])
        arrange.place(hwnd, rect)
        if self.edit_zoomed:
            root.state("zoomed")

    def game_window(self):
        """(창, 보이는 사각형). 없거나 최소화면 (None, None)."""
        hwnd = maple_hwnd()
        if not hwnd or user32.IsIconic(hwnd):
            return None, None
        return hwnd, arrange.visible_rect(hwnd)

    def layout_plan(self):
        """지금 설정대로 놓았을 때의 (화면, 메이플, 타이머) 사각형. 메이플이 없으면 흔한 크기로."""
        game, rect = self.game_window()
        area = arrange.work_area(game or self.hwnd())
        size = rect[2:] if rect else (1368, 800)
        maple = arrange.corner_rect(self.layout["maple"], size, area)
        timer, _ = self.timer_rect(maple[2:], area)
        return area, maple, timer

    def timer_rect(self, game_size, area):
        """(타이머 사각형, 메이플을 안 가리는지). 손으로 고친 적이 있으면 그 사각형."""
        px, hwnd = self.theme.px, self.hwnd()
        shell = arrange.visible_rect(hwnd)
        least = [px(LIVE_LEAST[0]) + 2, px(LIVE_LEAST[1]) + 32]
        if self.root.state() == "normal":
            least = [px(LIVE_LEAST[0]) + shell[2] - self.root.winfo_width(),
                     px(LIVE_LEAST[1]) + shell[3] - self.root.winfo_height()]
        if game_size[0] > area[2] or game_size[1] > area[3]:
            # 메이플이 화면을 꽉 채웠다: 빈 공간이 없으니 게임 위에 작게 띄운다
            size = [px(n) for n in OVER_SIZE]
            auto, fits = arrange.corner_rect(self.layout["timer"], size, area), False
        else:
            auto, fits = arrange.free_rect(
                self.layout["maple"], self.layout["timer"], game_size, area, least)
        self.auto_rect = list(auto)
        custom = self.layout["custom"]
        # 메이플 크기나 화면이 달라져 자동으로 정한 자리가 바뀌면, 예전에 고친 것은 맞지 않는다
        if custom and custom["auto"] == list(auto):
            return tuple(custom["rect"]), True
        return auto, fits

    def arrange_windows(self):
        """메이플을 귀퉁이로 옮기고, 감지 중이면 타이머를 남은 자리에 맞춘다."""
        root, running = self.root, self.engine.running
        self.placed = None
        if running:
            if user32.IsIconic(self.hwnd()):
                user32.ShowWindow(self.hwnd(), 4)  # 게임에서 포커스를 뺏지 않고 되살린다
            elif root.state() != "normal":
                root.state("normal")
            self.limit_size()
            root.update_idletasks()
        hwnd = self.hwnd()
        if not self.layout["on"]:
            if running:
                x, y, w, h = self.layout["free"] or (
                    *self.window_rect()[:2], *(self.theme.px(n) for n in LIVE_SIZE))
                area = arrange.work_area(hwnd)
                w, h = min(w, area[2]), min(h, area[3])
                self.place_timer(None, (
                    max(area[0], min(x, area[0] + area[2] - w)),
                    max(area[1], min(y, area[1] + area[3] - h)), w, h))
            return
        game, rect = self.game_window()
        area = arrange.work_area(game or hwnd)
        note = None
        self.game_size = rect and rect[2:]
        if game is None:
            note = "메이플 창이 뜨면 그 크기에 맞춰 다시 배치합니다."
        elif rect[2] > area[2] or rect[3] > area[3]:
            if is_exclusive_fullscreen():
                note = FULLSCREEN_HELP
            elif not self.display["top"]:
                note = "메이플이 화면을 꽉 채웁니다. 설정에서 '항상 위에 표시'를 켜 주세요."
            else:
                note = "메이플 위에 띄웠습니다. 끌어서 옮길 수 있습니다."
        elif not arrange.place(game, arrange.corner_rect(self.layout["maple"], rect[2:], area)):
            note = "메이플 창을 옮기지 못했습니다. 관리자 권한으로 켜 주세요."
        if not running:
            if root.state() == "normal":
                arrange.place(hwnd, arrange.corner_rect(
                    self.layout["timer"], arrange.visible_rect(hwnd)[2:], area))
        else:
            timer, fits = self.timer_rect(self.game_size or (1368, 800), area)
            self.place_timer(self.auto_rect, timer)
            if not fits and not note:
                note = "남는 공간이 좁아서 타이머가 메이플을 조금 가립니다."
        if note:
            self.status.set(note)

    def place_timer(self, auto, rect):
        hwnd = self.hwnd()
        arrange.place(hwnd, rect, resize=True)
        self.root.update()  # 크기 변경을 끝낸 뒤의 실제 자리를 기억한다
        self.placed = auto, arrange.visible_rect(hwnd)

    def remember_size(self):
        """감지 중에 손으로 바꾼 타이머 창의 크기와 자리를 기억한다."""
        if not self.placed or self.root.state() != "normal":
            return
        auto, before = self.placed
        rect = arrange.visible_rect(self.hwnd())
        if rect == before:
            return
        self.placed = auto, rect
        if auto is None:
            self.layout["free"] = list(rect)
        else:
            self.layout["custom"] = {"auto": auto, "rect": list(rect)}
        self.save_options()
        self.refresh_dialog()

    def watch_game(self):
        """감지 중에 메이플이 새로 뜨거나 해상도가 바뀌면 다시 배치한다.

        손으로 메이플을 옮긴 것은 그대로 둔다.
        """
        now = time.monotonic()
        if now < self.next_watch:
            return
        self.next_watch = now + 1
        if self.display["top"]:  # 게임이 자기를 맨 위로 다시 올려도 가려지지 않게
            user32.SetWindowPos(self.hwnd(), -1, 0, 0, 0, 0, 0x13)
        if not self.layout["on"]:
            return
        _, rect = self.game_window()
        if rect and rect[2:] != self.game_size:
            self.remember_size()
            self.arrange_windows()

    def show_layout(self):
        if self.layout_win and self.layout_win.win.winfo_exists():
            self.layout_win.win.lift()
            self.layout_win.win.focus_set()
            return
        if self.engine.running:
            self.remember_size()
        self.layout_win = LayoutDialog(self)

    def layout_changed(self, apply=True):
        self.save_options()
        if apply:
            self.arrange_windows()
        self.refresh_dialog()

    def refresh_dialog(self):
        if self.layout_win and self.layout_win.win.winfo_exists():
            self.layout_win.refresh()

    def pick_corner(self, who, corner):
        """귀퉁이를 고르면 자동 배치가 켜진다. 상대가 있던 자리를 고르면 서로 맞바꾼다."""
        layout, other = self.layout, "timer" if who == "maple" else "maple"
        if layout[other] == corner:
            layout[other] = layout[who]
        layout[who] = corner
        layout["on"] = True
        layout["custom"] = None
        self.layout_changed()

    def set_auto_layout(self, on):
        if self.engine.running:
            self.remember_size()
        self.layout["on"] = on
        self.layout_changed(apply=on)
        if not on and self.engine.running:  # 지금 자리는 그대로 두고 크기만 따로 기억한다
            self.placed = None, self.window_rect()
            self.layout["free"] = list(self.window_rect())
            self.save_options()

    def reset_layout(self):
        self.layout["custom"] = None
        self.layout_changed()

    def close(self):
        if self.engine.running:
            self.remember_size()
        self.root.destroy()

    def preview(self, row):
        self.preview_skill({
            "name": row.name.get().strip(), "voice": row.voice.get(),
            "effect_on": row.effect_on.get(), "effect": row.effect,
        })

    def preview_skill(self, skill):
        """소리·시각효과의 켜짐/꺼짐과 상관없이 이 스킬의 알림을 보여준다."""
        name = skill["name"]
        self.player.play_skill(skill)
        notes = []
        if skill["voice"] and not os.path.exists(sound_path(name)):
            notes.append("보이스는 저장한 뒤에 들을 수 있습니다.")
        if name and not self.overlay.show(name):
            notes.append("글자는 메이플 창이 떠 있을 때 표시됩니다.")
        if notes:
            self.status.set(" ".join(notes))

    # ----- 화면 갱신 -----

    def tick(self):
        try:
            self.update_view()
        finally:
            # 한 번 오류가 나도 갱신은 계속. 글자가 떠 있을 때는 더 자주
            self.root.after(15 if self.overlay.messages else 50, self.tick)

    def update_view(self):
        try:
            while True:
                kind, value = self.ui_queue.get_nowait()
                if kind == "key":
                    if self.capture:
                        self.end_capture(value)
                elif kind == "hotkey":
                    self.press_hotkey()
                elif kind == "launch_key":
                    letter, error = value
                    if error:
                        messagebox.showerror("단축키", f"바로가기를 만들지 못했습니다.\n{error}")
                    else:
                        self.launch_key = letter
                        self.save_options()
                        self.status.set(
                            f"바탕 화면에 바로가기를 만들었습니다. Ctrl+Alt+{letter} 로 켭니다."
                            if letter else "실행 단축키를 뺐습니다. 바로가기는 그대로 둡니다.")
                    self.refresh_dialog()
                elif kind == "answered":
                    self.overlay.drop(value)
                elif kind == "show":
                    value, first = value
                    visual = self.options["visual"]
                    if not self.engine.running or visual == "off":
                        continue
                    if not first:
                        # 반복 중: 글자가 내려가 있을 때만 (메이플 창이 늦게 뜬 경우 등) 다시 띄운다
                        if visual == "repeat" and value not in (m[0] for m in self.overlay.messages):
                            self.overlay.show(value, hold=True)
                        continue
                    if not self.overlay.show(value, hold=visual == "repeat"):
                        self.status.set(f"{value}: 메이플 창을 찾지 못해 글자를 못 띄웠습니다.")
                    elif is_exclusive_fullscreen():
                        self.status.set(
                            FULLSCREEN_HELP
                        )
                    elif visual == "repeat":
                        self.status.set(f"{value}: 스킬 키를 누르거나 칸을 클릭할 때까지 글자를 띄워 둡니다.")
                    else:
                        self.status.set(f"{value}: 글자를 띄웠습니다.")
                elif kind == "saved":
                    self.busy = False
                    self.saved, message = value
                    self.status.set(message)
                    self.refresh_state()
                elif kind == "checked":
                    result, before, asked, notes = value
                    if notes is not None:
                        self.update_notes = notes
                    self.set_update(result or before)
                    if asked:
                        self.status.set({
                            "available": "새 버전이 있습니다. 버튼을 한 번 더 누르면 업데이트합니다.",
                            "latest": "최신 버전을 쓰고 있습니다.",
                        }.get(result, "새 버전을 확인하지 못했습니다. 인터넷 연결을 확인하세요."))
                elif kind == "installed":
                    self.restart()
                elif kind == "install_failed":
                    self.busy = False
                    self.set_update("available")
                    self.status.set("업데이트하지 못했습니다. 지금 버전은 그대로 쓸 수 있습니다.")
                    self.refresh_state()
                    messagebox.showerror("업데이트", f"업데이트하지 못했습니다.\n{value}")
                elif kind == "save_failed":
                    self.busy = False
                    self.status.set("음성을 만들지 못했습니다.")
                    self.refresh_state()
                    messagebox.showerror("저장", f"음성을 만들지 못했습니다.\n{value}")
        except queue.Empty:
            pass

        self.overlay.update()
        if self.engine.running:
            self.live.update(self.engine)
            self.watch_game()


def relaunch_as_admin():
    """메이플이 관리자 권한으로 돌면 일반 권한 앱에는 키가 전달되지 않는다."""
    if shell32.IsUserAnAdmin() or "--no-admin" in sys.argv:
        return False
    if updater.FROZEN:
        return shell32.ShellExecuteW(None, "runas", sys.executable, None, APP_DIR, 1) > 32
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(exe):
        exe = sys.executable
    script = os.path.abspath(__file__)
    return shell32.ShellExecuteW(None, "runas", exe, f'"{script}"', APP_DIR, 1) > 32


def close_previous():
    """먼저 켜져 있던 이 앱을 끈다. 못 끄면 False.

    이 앱만 만드는 창 종류로 찾으므로 다른 파이썬 프로그램은 건드리지 않는다.
    """
    pids, hwnd = set(), None
    while True:
        hwnd = user32.FindWindowExW(HWND_MESSAGE, hwnd, INPUT_CLASS, None)
        if not hwnd:
            break
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value and pid.value != os.getpid():
            pids.add(pid.value)
    ok = True
    for pid in pids:
        handle = kernel32.OpenProcess(0x0001 | 0x00100000, False, pid)  # 종료 | 대기
        if not handle:
            ok = False
            continue
        kernel32.TerminateProcess(handle, 0)
        ok = kernel32.WaitForSingleObject(handle, 3000) == 0 and ok
        kernel32.CloseHandle(handle)
    return ok


def main():
    # exe 가 자기 자신을 다시 켤 때, 임시 폴더를 물려받지 않고 새로 풀게 한다
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if relaunch_as_admin():
        return
    closed = close_previous()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 모니터별 배율에서도 위치가 맞게
    except (AttributeError, OSError):
        pass
    threading.Thread(target=updater.clean_old_exe, daemon=True).start()
    root = tk.Tk()
    try:
        root.iconbitmap(default=ICON_PATH)
    except tk.TclError:
        pass  # 아이콘이 없어도 앱은 켠다
    app = App(root)
    if not shell32.IsUserAnAdmin():
        app.status.set("관리자 권한이 아니라서 게임 중 키 감지가 안 될 수 있습니다.")
    if not closed:
        app.status.set("먼저 켜져 있던 창을 끄지 못했습니다. 직접 닫아 주세요.")
    app.watch_updates()
    root.mainloop()


if __name__ == "__main__":
    main()
