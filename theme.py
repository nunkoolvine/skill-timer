"""앱의 색, 글꼴, 위젯 모양.

둥근 모서리는 투명도가 있는 작은 PNG 를 직접 만들어 ttk 에 입힌다.
추가 설치 없이 Python 기본 기능만 쓴다.
"""

import base64
import ctypes
import struct
import zlib
from tkinter import PhotoImage, ttk

BG = "#12211f"  # 창 바탕
CARD = "#1b302c"  # 스킬 카드
FIELD = "#132522"  # 입력칸
RAISED = "#29443e"  # 보통 버튼
HOVER = "#34554e"
LINE = "#3b5c54"
TEXT = "#ecf5f1"
MUTED = "#97b0a8"
FAINT = "#5f7a72"
ACCENT = "#ff8a4c"  # 단풍색
ACCENT_HOVER = "#ffa06c"
ON_ACCENT = "#1d0f06"
TINT = "#3d3a2c"  # 켜진 버튼 바탕
URGENT = "#ffd84d"  # 5초 이하

FAMILY = "맑은 고딕"
WINDOW_WIDTH = 960  # 배율 100% 에서 앱 창이 차지하는 너비 (스크롤 막대·여유 포함)


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


class Theme:
    def __init__(self, root):
        self.root = root
        # 배율이 높은 작은 화면에서는 창이 들어갈 만큼만 키운다
        self.scale = min(
            root.winfo_fpixels("1i") / 96, root.winfo_screenwidth() / WINDOW_WIDTH
        )
        self._images = []  # Tk 이미지는 참조가 사라지면 지워진다
        root.configure(bg=BG)
        self._style()

    def px(self, n):
        return max(1, round(n * self.scale))

    def font(self, size, weight="normal"):
        # 음수는 픽셀 크기. 글자도 위젯과 같은 배율로 맞춘다
        return (FAMILY, -max(1, round(size * 96 / 72 * self.scale)), weight)

    # ----- 그림 -----

    def _png(self, w, h, pixel, stretch=(0, 0)):
        """pixel(x, y) 로 그린 그림. stretch 만큼 가운데 줄을 반복해 넓힌다."""
        wide, tall = stretch
        cx = w // 2 * 4
        lines = []
        for y in range(h):
            line = bytearray()
            for x in range(w):
                line.extend(min(255, max(0, round(v))) for v in pixel(x + 0.5, y + 0.5))
            line = b"\0" + line[:cx] + line[cx:cx + 4] * wide + line[cx:]
            lines.extend([line] * (tall + 1 if y == h // 2 else 1))
        rows = b"".join(lines)
        w, h = w + wide, h + tall

        def chunk(kind, data):
            body = kind + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )
        image = PhotoImage(master=self.root, data=base64.b64encode(png), format="png")
        self._images.append(image)
        return image

    @staticmethod
    def _cover(x, y, left, top, right, bottom, r):
        """둥근 사각형이 이 픽셀을 덮는 정도 (0~1)."""
        qx = abs(x - (left + right) / 2) - (right - left) / 2 + r
        qy = abs(y - (top + bottom) / 2) - (bottom - top) / 2 + r
        outside = (max(qx, 0) ** 2 + max(qy, 0) ** 2) ** 0.5
        distance = outside + min(max(qx, qy), 0) - r
        return min(1.0, max(0.0, 0.5 - distance))

    def box(self, fill, border=None, radius=8, lip=None, size=None,
            stretch=(240, 60)):
        """둥근 상자. lip 을 주면 아래쪽에 키캡 같은 두께가 생긴다."""
        r = self.px(radius)
        depth = self.px(3) if lip else 0
        # Tk 는 가운데 조각을 이어 붙여 늘린다. 조각이 작으면 수천 번 그려서 몹시
        # 느려지므로 stretch 로 넉넉히 넓혀 둔다
        w, h = 2 * r + 8, 2 * r + 8 + depth
        if size:
            w = h = self.px(size)
            r = min(r, w // 2)
            stretch = (0, 0)
        line = self.px(1)
        face, edge = _rgb(fill), _rgb(border or fill)
        under = _rgb(lip) if lip else None

        def pixel(x, y):
            outer = self._cover(x, y, 0, 0, w, h - depth, r)
            inner = self._cover(x, y, line, line, w - line, h - depth - line, r - line)
            color = _mix(edge, face, inner)
            if not under:
                return (*color, 255 * outer)
            whole = self._cover(x, y, 0, 0, w, h, r)
            return (*_mix(under, color, outer), 255 * max(whole, outer))

        return self._png(w, h, pixel, stretch)

    def switch(self, track, knob, on):
        w, h = self.px(36), self.px(20)
        gap = self.px(3)
        size = h - 2 * gap
        left = w - gap - size if on else gap

        def pixel(x, y):
            body = self._cover(x, y, 0, 0, w, h, h / 2)
            dot = self._cover(x, y, left, gap, left + size, gap + size, size / 2)
            return (*_mix(_rgb(track), _rgb(knob), dot), 255 * body)

        return self._png(w, h, pixel)

    def chevron(self, color, w=10, h=6):
        """아래를 가리키는 작은 삼각형 (드롭다운 표시)."""
        w, h = self.px(w), self.px(h)
        rgb = _rgb(color)
        steps = 4  # 가장자리를 부드럽게: 픽셀을 4x4 로 나눠 덮는 비율을 센다

        def pixel(x, y):
            inside = 0
            for i in range(steps):
                for j in range(steps):
                    sx = x - 0.5 + (i + 0.5) / steps
                    sy = y - 0.5 + (j + 0.5) / steps
                    half = w / 2 * (1 - sy / h)  # 위는 넓고 아래로 갈수록 좁다
                    inside += 0 <= sy <= h and abs(sx - w / 2) <= half
            return (*rgb, 255 * inside / steps ** 2)

        return self._png(w, h, pixel)

    # ----- 스타일 -----

    def _element(self, style, name, default, *states, radius=8, pad=(12, 7), lip=False):
        edge = self.px(radius) + 1
        bottom = edge + (self.px(3) if lip else 0)
        x, y = self.px(pad[0]), self.px(pad[1])
        style.element_create(
            name, "image", default, *states, border=(edge, edge, edge, bottom),
            width=2 * edge, height=edge + bottom,  # 넓힌 그림 크기가 최소 크기가 되지 않게
            padding=(x, y, x, y + (self.px(3) if lip else 0)), sticky="nswe",
        )

    def _button(self, style, name, parent, normal, hover, disabled,
                font, pad=(12, 7), radius=8, lip=None):
        """normal/hover/disabled = (바탕, 테두리, 글자색)"""
        def image(spec, focus=False):
            return self.box(spec[0], ACCENT if focus else spec[1], radius, lip=lip)

        self._element(
            style, f"{name}.face", image(normal),
            ("disabled", image(disabled)), ("pressed", image(normal)),
            ("active", image(hover)), ("focus", image(normal, True)),
            radius=radius, pad=pad, lip=bool(lip),
        )
        style.layout(name, [(f"{name}.face", {"sticky": "nswe", "children": [
            ("Button.label", {"sticky": "nswe"})]})])
        style.configure(
            name, background=parent, foreground=normal[2], font=font, anchor="center"
        )
        style.map(
            name, background=[], foreground=[("disabled", disabled[2]), ("active", hover[2])]
        )

    def _style(self):
        style = self.style = ttk.Style(self.root)
        style.theme_use("clam")
        body, small = self.font(10), self.font(9)
        style.configure(".", background=BG, foreground=TEXT, font=body, borderwidth=0)

        style.configure("TFrame", background=BG)
        style.element_create(
            "Card.face", "image", self.box(CARD, radius=12, stretch=(440, 160)),
            border=self.px(12) + 1, width=1, height=1, sticky="nswe",
        )
        style.layout("Card.TFrame", [("Card.face", {"sticky": "nswe"})])
        style.configure("Card.TFrame", background=BG)

        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Card.TLabel", background=CARD, foreground=MUTED, font=small)
        style.configure("Hint.TLabel", background=FIELD, foreground=FAINT, font=body)
        style.configure("Status.TLabel", foreground=MUTED, font=body)
        style.configure("Big.TLabel", font=self.font(15, "bold"))
        # Blink: 반복 알림이 깜빡일 때 꺼진 쪽 (크기는 Urgent 와 같게)
        for name, color in (("Idle", FAINT), ("Run", ACCENT), ("Urgent", URGENT),
                            ("Blink", FAINT)):
            style.configure(
                f"{name}.Time.TLabel", background=CARD, foreground=color,
                font=self.font(22 if name != "Idle" else 11, "bold"),
            )

        # 버튼
        soft = ((RAISED, RAISED, TEXT), (HOVER, HOVER, TEXT))
        self._button(style, "TButton", BG, *soft, (CARD, CARD, FAINT), body)
        self._button(style, "Card.TButton", CARD, *soft, (CARD, LINE, MUTED), small,
                     pad=(8, 5))
        # 효과음을 꺼 둔 카드의 효과음 이름: 흐리지만 눌러서 고를 수 있다
        self._button(style, "Dim.TButton", CARD, (CARD, RAISED, FAINT),
                     (HOVER, HOVER, TEXT), (CARD, RAISED, FAINT), small, pad=(8, 5))
        self._button(style, "Ghost.TButton", CARD, (CARD, CARD, MUTED),
                     (HOVER, HOVER, TEXT), (CARD, CARD, FAINT), small, pad=(4, 5))
        self._button(style, "Key.TButton", CARD, ("#e6efe9", "#ffffff", "#1a2b27"),
                     ("#ffffff", "#ffffff", "#1a2b27"), ("#b9c9c2", "#c6d4ce", "#1a2b27"),
                     self.font(10, "bold"), pad=(6, 4), radius=7, lip="#8fa59c")
        self._button(style, "Start.TButton", BG, (ACCENT, ACCENT, ON_ACCENT),
                     (ACCENT_HOVER, ACCENT_HOVER, ON_ACCENT), (CARD, CARD, FAINT),
                     self.font(12, "bold"), pad=(12, 10), radius=10)
        self._button(style, "Stop.TButton", BG, (TEXT, TEXT, BG), ("#ffffff", "#ffffff", BG),
                     (CARD, CARD, FAINT), self.font(12, "bold"), pad=(12, 10), radius=10)
        self._button(style, "Tool.TButton", BG, *soft, (CARD, CARD, FAINT), body,
                     pad=(12, 10), radius=10)
        self._button(style, "On.TButton", BG, (TINT, ACCENT, ACCENT_HOVER),
                     ("#4b4533", ACCENT_HOVER, ACCENT_HOVER), (CARD, CARD, FAINT), body,
                     pad=(12, 10), radius=10)
        # 반복: 켜짐보다 한 단계 센 상태라 단풍색으로 꽉 채운다
        self._button(style, "Repeat.TButton", BG, (ACCENT, ACCENT, ON_ACCENT),
                     (ACCENT_HOVER, ACCENT_HOVER, ON_ACCENT), (CARD, CARD, FAINT),
                     body, pad=(12, 10), radius=10)  # 굵게 하면 버튼 폭이 바뀐다
        self._button(style, "Off.TButton", BG, (BG, LINE, MUTED), (CARD, LINE, TEXT),
                     (CARD, CARD, FAINT), body, pad=(12, 10), radius=10)

        # 바탕에 묻히는 버튼 (프리셋 삭제처럼 자주 안 쓰는 것)
        self._button(style, "Quiet.TButton", BG, (BG, BG, MUTED), (CARD, CARD, TEXT),
                     (BG, BG, RAISED), body, pad=(10, 10), radius=10)

        # 빈 자리처럼 보이는 추가 칸
        self._button(style, "Add.TButton", BG, (BG, RAISED, MUTED), (CARD, LINE, TEXT),
                     (BG, CARD, RAISED), self.font(11), radius=12)

        # 입력칸: 감지 중(disabled)에는 칸 없이 글자만 보인다
        self._element(
            style, "Field.face", self.box(FIELD, LINE),
            ("disabled", self.box(CARD)), ("focus", self.box(FIELD, ACCENT)),
            pad=(9, 6),
        )
        style.layout("TEntry", [("Field.face", {"sticky": "nswe", "children": [
            ("Entry.textarea", {"sticky": "nswe"})]})])
        style.configure("TEntry", background=CARD, foreground=TEXT, insertcolor=ACCENT,
                        selectbackground=ACCENT, selectforeground=ON_ACCENT)
        style.map("TEntry", background=[], foreground=[("disabled", TEXT)],
                  selectbackground=[], selectforeground=[])

        # 프리셋 드롭다운: 입력칸과 같은 상자에 ▾ 표시. 감지 중에는 고를 수 없다
        style.element_create(
            "Preset.arrow", "image", self.chevron(MUTED),
            ("disabled", self.chevron(FAINT)), ("active", self.chevron(TEXT)),
            sticky="", padding=(self.px(10), 0, self.px(4), 0),
        )
        style.layout("Preset.TCombobox", [("Field.face", {"sticky": "nswe", "children": [
            ("Preset.arrow", {"side": "right", "sticky": ""}),
            ("Combobox.textarea", {"sticky": "nswe"})]})])
        style.configure("Preset.TCombobox", background=BG, foreground=TEXT,
                        padding=(self.px(4), self.px(4)), selectforeground=TEXT)
        # 고른 이름이 선택 영역처럼 칠해지지 않게 한다
        style.map("Preset.TCombobox", background=[], foreground=[("disabled", TEXT)],
                  fieldbackground=[], selectforeground=[],
                  selectbackground=[("disabled", CARD), ("!disabled", FIELD)])
        # 펼쳤을 때 나오는 목록
        for option, value in (
            ("background", CARD), ("foreground", TEXT), ("selectBackground", ACCENT),
            ("selectForeground", ON_ACCENT), ("borderWidth", 0), ("relief", "flat"),
            ("highlightThickness", 0), ("activeStyle", "none"), ("font", self.font(11)),
        ):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

        style.configure("Error.TLabel", foreground=URGENT, font=small)

        # 스위치
        style.element_create(
            "Switch.face", "image", self.switch(LINE, MUTED, False),
            ("selected", "disabled", self.switch("#8a5a3b", CARD, True)),
            ("disabled", self.switch(RAISED, FAINT, False)),
            ("selected", self.switch(ACCENT, "#ffffff", True)),
            ("focus", self.switch(HOVER, TEXT, False)), sticky="",
        )
        for name, parent in (("TCheckbutton", BG), ("Card.TCheckbutton", CARD)):
            style.layout(name, [
                ("Switch.face", {"side": "left", "sticky": ""}),
                ("Checkbutton.label", {"side": "left", "sticky": "nswe"}),
            ])
            style.configure(name, background=parent, foreground=TEXT, font=small)
            style.map(name, background=[], foreground=[("disabled", MUTED)])

        # 스크롤 막대, 목록
        thumb = self.box(LINE, radius=4, stretch=(0, 200))
        thumb_on = self.box(FAINT, radius=4, stretch=(0, 200))
        style.element_create("Slim.thumb", "image", thumb, ("active", thumb_on),
                             border=self.px(4) + 1,
                             width=self.px(9), height=self.px(24), sticky="nswe")
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "sticky": "ns", "children": [
                ("Slim.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Vertical.TScrollbar", troughcolor=BG, background=BG,
                        bordercolor=BG, lightcolor=BG, darkcolor=BG)
        style.map("Vertical.TScrollbar", background=[])
        style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                        rowheight=self.px(30), bordercolor=CARD, lightcolor=CARD,
                        darkcolor=CARD, indicatorsize=self.px(10))
        style.map("Treeview", background=[("selected", ACCENT)],
                  foreground=[("selected", ON_ACCENT)], bordercolor=[], lightcolor=[])

    def dark_title_bar(self, window):
        """제목 표시줄도 바탕색에 맞춘다. (지원하지 않는 Windows 에서는 그대로)"""
        window.update_idletasks()
        try:
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            r, g, b = _rgb(BG)
            for attribute, value in ((20, 1), (35, r | g << 8 | b << 16)):
                v = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd), attribute, ctypes.byref(v), ctypes.sizeof(v)
                )
        except (AttributeError, OSError):
            pass
