"""감지 중 화면. 창 크기에 맞춰 스킬 칸의 배치와 보여줄 정보를 스스로 고른다.

고르는 기준은 하나다: 남은 초 숫자가 가장 크게 보이는 배치. 게임을 하면서 곁눈으로 보는
화면이라 숫자 크기가 가장 중요하다. 자리가 모자라면 덜 급한 정보부터 뺀다.
    세부 정보(전체 초, 알림 종류), 키, 상태 안내 문구
이름, 남은 초, 막대는 끝까지 남긴다.
"""

import math
import time
import tkinter as tk
from collections import namedtuple
from tkinter import font as tkfont
from tkinter import ttk

import theme as look
from effects import NAMES

DIGITS = 2.75  # "110.0" 의 너비 / 글자 크기
URGENT_SECONDS = 5

# kind: "card" 는 이름 아래에 큰 숫자, "line" 은 이름 옆에 숫자. 크기 단위는 배율 100% 의 픽셀
Plan = namedtuple("Plan", "columns lines width height kind number name key details")


def tile_plan(w, h, labels, floor):
    """w x h 칸 하나에 정보를 담는 가장 좋은 방법. (점수, kind, 숫자, 이름, 키, 세부)

    labels: 스킬마다 (이름 너비, 키 너비) / 글자 크기
    """
    best = None
    inner = w - 24
    for kind, share in (("card", 0.11), ("line", 0.3)):
        largest = max(floor, min(20, h * share))
        # 이름 글자를 조금 줄여서 키까지 보여줄 수 있으면 그쪽이 낫다
        for name in {largest, max(floor, largest * 0.8), max(floor, largest * 0.65)}:
            for key in (True, False):
                for details in (True, False):
                    if kind == "card":
                        tall = h - 20 - name * 1.5 - 10 - (18 if details else 0)
                        number = min(tall / 1.2, inner / DIGITS, 110)
                        room = inner
                    else:
                        tall = h - 16
                        number = min(tall / 1.2, inner * 0.42 / DIGITS, 64)
                        if details and name * 1.4 + 16 > tall:
                            continue
                        room = inner - number * DIGITS - 10
                    # 이름이 가장 심하게 잘리는 칸 기준
                    fit = min(
                        (room - (key_em * name * 0.9 + 22 if key else 0)) / (name_em * name)
                        for name_em, key_em in labels
                    )
                    if number < floor or fit < 0.3:
                        continue
                    score = number * min(1, fit) ** 2 * (name / 20) ** 0.2
                    # 정보를 하나 더 보여줄 수 있으면 숫자가 조금 작아지는 것은 괜찮다
                    score *= (1.3 if details else 1) * (1.25 if key else 1)
                    if best is None or score > best[0]:
                        best = score, kind, number, name, key, details
    return best


def choose_plan(labels, w, h, gap=8):
    """스킬들을 w x h 에 놓는 가장 좋은 배치. 너무 좁으면 None."""
    for floor in (12, 9):  # 글자가 12 픽셀보다 작아지는 배치는 다른 방법이 없을 때만
        plan = _choose(labels, w, h, gap, floor)
        if plan:
            return plan
    return None


def _choose(labels, w, h, gap, floor):
    best, count = None, len(labels)
    for columns in range(1, count + 1):
        lines = -(-count // columns)
        tile_w = (w - gap * (columns - 1)) / columns
        tile_h = (h - gap * (lines - 1)) / lines
        tile = tile_plan(tile_w, tile_h, labels, floor)
        if tile and (best is None or tile[0] > best[0]):
            _, kind, number, name, key, details = tile
            best = tile[0], Plan(
                columns, lines, tile_w, tile_h, kind, number, name, key, details
            )
    return best and best[1]


def controls_form(w, h):
    """조작부를 놓을 곳. 납작한 창은 왼쪽(높이를 아낀다), 나머지는 위."""
    return "side" if w >= 640 and h < 300 and w >= h * 2.6 else "top"


def round_box(canvas, x1, y1, x2, y2, r, fill):
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    points = []
    for cx, cy, start in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0),
                          (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for step in range(7):
            a = math.radians(start + step * 15)
            points += (cx + r * math.cos(a), cy + r * math.sin(a))
    return canvas.create_polygon(points, fill=fill, width=0)


class HoldButton(tk.Canvas):
    """꾹 눌러야 눌리는 버튼. 누르는 동안 게이지가 차고, 다 차면 command 를 부른다.

    게임 중에 잘못 눌러 타이머가 멈추지 않게 한다. 차기 전에 떼거나 벗어나면 취소된다.
    """

    SECONDS = 1.0

    def __init__(self, parent, theme, text, command):
        super().__init__(parent, width=theme.px(78), height=theme.px(41), bg=look.BG,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.theme, self.text, self.command = theme, text, command
        self.since = None  # 누르기 시작한 시각
        self.job = None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", self.press)
        for event in ("<ButtonRelease-1>", "<Leave>", "<Unmap>"):
            self.bind(event, lambda e: self.cancel())

    def press(self, _event):
        self.cancel()
        self.since = time.monotonic()
        self.step()

    def step(self):
        if time.monotonic() - self.since >= self.SECONDS:
            self.cancel()
            self.command()
            return
        self.draw()
        self.job = self.after(15, self.step)

    def cancel(self):
        if self.job:
            self.after_cancel(self.job)
        self.since = self.job = None
        self.draw()

    def draw(self):
        self.delete("all")
        w, h, r = self.winfo_width(), self.winfo_height(), self.theme.px(10)
        if w < 10 or h < 10:
            return
        round_box(self, 0, 0, w - 1, h - 1, r, look.TEXT)
        if self.since is not None:
            part = min(1, (time.monotonic() - self.since) / self.SECONDS)
            if part * w > 2:
                round_box(self, 0, 0, part * (w - 1), h - 1, r, look.ACCENT)
        self.create_text(w / 2, h / 2, text=self.text, fill=look.BG,
                         font=self.theme.font(12, "bold"))


class LiveView:
    def __init__(self, app, parent, status):
        self.app = app
        self.theme = theme = app.theme
        self.skills = []
        self.tiles = []
        self.form = None
        self.controls_shown = None
        self.pending = None
        self.dismissed_at = -math.inf  # 칸을 눌러 알림을 끈 시각
        self.frame = ttk.Frame(parent)
        self.controls = ttk.Frame(self.frame)
        self.state = ttk.Label(self.controls, style="Big.TLabel", foreground=look.ACCENT,
                               text="감지 중")
        self.preset = ttk.Label(self.controls, style="Status.TLabel", width=1)
        self.status = ttk.Label(self.controls, style="Status.TLabel", textvariable=status,
                                width=1, anchor="nw")
        self.sound_btn = ttk.Button(
            self.controls, width=9, command=lambda: app.toggle_option("sound"))
        self.visual_btn = ttk.Button(
            self.controls, width=12, command=lambda: app.toggle_option("visual"))
        self.layout_btn = ttk.Button(
            self.controls, text="설정", width=7, style="Tool.TButton",
            command=app.show_layout)
        self.stop_btn = HoldButton(self.controls, theme, "정지", app.toggle)
        self.canvas = tk.Canvas(self.frame, bg=look.BG, highlightthickness=0, bd=0,
                                width=1, height=1)
        self.fonts = {
            name: tkfont.Font(root=app.root, family=look.FAMILY, weight=weight, size=-12)
            for name, weight in (("number", "bold"), ("word", "bold"), ("name", "bold"),
                                 ("key", "bold"), ("small", "normal"))
        }
        self.frame.columnconfigure(1, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self.pad = theme.px(10)
        self.frame.bind("<Configure>", lambda e: self.place_controls(e.width, e.height))
        self.canvas.bind("<Configure>", lambda e: self.redraw_soon())
        # 빈 곳이나 스킬 칸을 잡고 끌면 창이 움직인다
        for widget in (self.frame, self.controls, self.state, self.preset, self.status,
                       self.canvas):
            widget.bind("<Button-1>", self.press)
            widget.bind("<B1-Motion>", self.drag)
            widget.bind("<ButtonRelease-1>", self.release)

    def show(self, skills, preset):
        self.skills = skills
        self.preset.configure(text=preset)
        self.frame.pack(fill="both", expand=True)
        self.redraw_soon()

    def hide(self):
        self.frame.pack_forget()

    # ----- 조작부 -----

    def place_controls(self, w, h):
        scale, pad = self.theme.scale, self.pad
        w, h = w / scale, h / scale
        form = controls_form(w, h)
        # 무엇을 보여줄지만 비교해서, 바뀔 때만 다시 놓는다
        if form == "side":
            shown = (form, h >= 118, h >= 142, h >= 186)
        else:
            shown = (form, w >= 420, w >= 640, h >= 150)
        if shown == self.controls_shown:
            return
        self.controls_shown = shown
        for child in self.controls.winfo_children():
            child.grid_forget()
        for i in range(6):
            self.controls.columnconfigure(i, weight=0, minsize=0)
            self.controls.rowconfigure(i, weight=0)
        self.controls.grid_forget()
        self.canvas.grid_forget()
        small = pad * 3 // 5
        if form == "side":
            _, options, preset, status = shown
            self.controls.grid(row=1, column=0, sticky="ns", padx=(pad, 0), pady=pad)
            self.canvas.grid(row=1, column=1, sticky="nswe", padx=pad, pady=pad)
            self.state.grid(row=0, column=0, columnspan=2, sticky="w")
            if preset:
                self.preset.grid(row=1, column=0, columnspan=2, sticky="ew")
            if status:
                self.status.configure(wraplength=self.theme.px(220))
                self.status.grid(row=2, column=0, columnspan=2, sticky="nsew")
            self.controls.rowconfigure(2, weight=1)
            if options:
                self.sound_btn.grid(row=3, column=0, sticky="ew", pady=(0, small))
                self.visual_btn.grid(row=3, column=1, sticky="ew", padx=(small, 0),
                                     pady=(0, small))
            self.layout_btn.grid(row=4, column=0, sticky="nsew")
            self.stop_btn.grid(row=4, column=1, sticky="nsew", padx=(small, 0))
        else:
            _, options, status, details = shown
            self.controls.grid(row=0, column=0, columnspan=2, sticky="ew", padx=pad,
                               pady=(pad, 0))
            self.canvas.grid(row=1, column=0, columnspan=2, sticky="nswe", padx=pad, pady=pad)
            self.state.grid(row=0, column=0, sticky="w")
            self.controls.columnconfigure(1, weight=1)
            if status:
                self.status.configure(wraplength=0)
                self.status.grid(row=0, column=1, sticky="ew", padx=pad)
            elif details:
                self.preset.grid(row=0, column=1, sticky="ew", padx=pad)
            if options:
                self.sound_btn.grid(row=0, column=2, padx=(small, 0))
                self.visual_btn.grid(row=0, column=3, padx=(small, 0))
            self.layout_btn.grid(row=0, column=4, padx=(small, 0))
            self.stop_btn.grid(row=0, column=5, sticky="ns", padx=(small, 0))

    # ----- 스킬 칸 -----

    def redraw_soon(self):
        """창을 끄는 동안 크기 변경이 몰려와도 한 번만 다시 그린다."""
        if self.pending is None:
            self.pending = self.canvas.after_idle(self.redraw)

    def redraw(self):
        self.pending = None
        c, scale, px = self.canvas, self.theme.scale, self.theme.px
        c.delete("all")
        self.tiles = []
        width, height = c.winfo_width(), c.winfo_height()
        if not self.skills or width < 20 or height < 20:
            return
        name_font, key_font = self.fonts["name"], self.fonts["key"]
        name_font.configure(size=-100)
        labels = [
            (max(100, name_font.measure(s["name"])) / 100,
             name_font.measure(self.app.key_name(s["key"])) / 100)
            for s in self.skills
        ]
        gap = 8
        plan = choose_plan(labels, width / scale, height / scale, gap)
        if plan is None:
            c.create_text(width / 2, height / 2, text="창을 조금 키워 주세요",
                          fill=look.MUTED, font=self.theme.font(10))
            return
        self.plan = plan
        for font, size in (
            ("number", plan.number), ("word", max(12, plan.number * 0.62)),
            ("name", plan.name), ("key", plan.name * 0.9), ("small", 12),
        ):
            self.fonts[font].configure(size=-max(1, round(size * scale)))
        inset = px(12)
        for i, skill in enumerate(self.skills):
            line, column = divmod(i, plan.columns)
            x1 = round(column * (plan.width + gap) * scale)
            y1 = round(line * (plan.height + gap) * scale)
            x2, y2 = round(x1 + plan.width * scale), round(y1 + plan.height * scale)
            left, right = x1 + inset, x2 - inset
            bar_h = px(6 if plan.kind == "card" else 4)
            bar_y = y2 - px(8) - bar_h
            tile = {
                "face": round_box(c, x1, y1, x2, y2, px(10), look.CARD),
                "bar": (left, bar_y, right, bar_y + bar_h), "shown": None,
            }
            c.create_rectangle(*tile["bar"], width=0, fill=look.FIELD)
            tile["fill"] = c.create_rectangle(left, bar_y, left, bar_y + bar_h, width=0)
            details = f"{skill['seconds']:g}초"
            if skill["voice"]:
                details += " · 보이스"
            if skill["effect_on"]:
                details += f" · {NAMES[skill['effect']]}"
            name_h = name_font.metrics("linespace")
            name_end = right
            if plan.kind == "card":
                name_y = y1 + px(9) + name_h / 2
                small_y = bar_y - px(10)
                bottom = small_y - px(8) if plan.details else bar_y
                number_at = ((x1 + x2) / 2, (name_y + name_h / 2 + bottom) / 2)
                anchor, small_x = "center", left
            else:
                middle = (y1 + bar_y) / 2 + px(1)
                name_y = middle - (px(9) if plan.details else 0)
                small_y = name_y + name_h / 2 + px(9)
                number_at = (right, middle)
                name_end = right - self.fonts["number"].measure("110.0") - px(8)
                anchor, small_x = "e", left
            name_x = left
            if plan.key:
                key = self.app.key_name(skill["key"])
                key_w = max(key_font.measure(key) + px(12), name_h)
                round_box(c, left, name_y - name_h / 2, left + key_w, name_y + name_h / 2,
                               px(5), "#e6efe9")
                c.create_text(left + key_w / 2, name_y, text=key, font=key_font,
                              fill="#1a2b27")
                name_x = left + key_w + px(8)
                if plan.kind == "line":
                    small_x = name_x
            tile["name"] = c.create_text(
                name_x, name_y, anchor="w", font=name_font,
                text=self.shorten(skill["name"], name_font, name_end - name_x))
            tile["small"] = c.create_text(
                small_x, small_y, anchor="w", font=self.fonts["small"],
                text=self.shorten(details, self.fonts["small"], name_end - small_x)
                if plan.details else "")
            tile["number"] = c.create_text(*number_at, anchor=anchor)
            self.tiles.append(tile)
        self.update(self.app.engine)

    @staticmethod
    def shorten(text, font, room):
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "…") > room:
            text = text[:-1]
        return text + "…" if text else ""

    def update(self, engine):
        """남은 시간을 그린다. 바뀐 칸만 고친다."""
        blink = int(time.monotonic() * 2) % 2 == 0
        for tile, value, total, ringing in zip(
            self.tiles, engine.remaining(), engine.durations(), engine.ringing()
        ):
            if ringing:
                text, mood, part = "알림", "ring" if blink else "rest", 1
            elif value is None:
                text, mood, part = "대기", "idle", 0
            else:
                text = f"{math.ceil(value * 10) / 10:.1f}"
                mood = "urgent" if value <= URGENT_SECONDS else "run"
                part = min(1, value / total)
            if tile["shown"] == (text, mood):
                continue
            c = self.canvas
            if not tile["shown"] or tile["shown"][1] != mood:
                # 곁눈으로도 보이게, 급하면 숫자만이 아니라 칸 전체의 색이 바뀐다
                face, number, name, small, fill = {
                    "idle": (look.CARD, look.FAINT, look.TEXT, look.MUTED, look.ACCENT),
                    "run": (look.CARD, look.ACCENT, look.TEXT, look.MUTED, look.ACCENT),
                    "urgent": (look.ALERT, look.URGENT, look.TEXT, look.MUTED, look.URGENT),
                    "rest": (look.ALERT, look.URGENT, look.TEXT, look.MUTED, look.URGENT),
                    "ring": (look.URGENT, look.ON_ACCENT, look.ON_ACCENT, look.ON_ACCENT,
                             look.ON_ACCENT),
                }[mood]
                c.itemconfigure(tile["face"], fill=face)
                c.itemconfigure(tile["name"], fill=name)
                c.itemconfigure(tile["small"], fill=small)
                c.itemconfigure(tile["fill"], fill=fill)
                c.itemconfigure(tile["number"], fill=number, font=self.fonts[
                    "number" if value is not None and not ringing else "word"])
            tile["shown"] = (text, mood)
            c.itemconfigure(tile["number"], text=text)
            x1, y1, x2, y2 = tile["bar"]
            c.coords(tile["fill"], x1, y1, x1 + round((x2 - x1) * part), y2)

    def press(self, event):
        self.grip = event.x_root, event.y_root, self.app.window_rect()
        self.dragged = False

    def drag(self, event):
        x, y, rect = self.grip
        dx, dy = event.x_root - x, event.y_root - y
        if self.dragged or max(abs(dx), abs(dy)) > self.theme.px(4):
            self.dragged = True
            self.app.move_window(rect[0] + dx, rect[1] + dy)

    def release(self, event):
        if not self.dragged and event.widget is self.canvas:
            self.click(event)

    def click(self, event):
        """울리는 칸을 누르면 알림을 끄고, 아니면 그 스킬의 알림을 미리 들려준다."""
        plan, scale = getattr(self, "plan", None), self.theme.scale
        if not plan or not self.tiles:
            return
        column = int(event.x / scale / (plan.width + 8))
        line = int(event.y / scale / (plan.height + 8))
        index = line * plan.columns + column
        if column < plan.columns and index < len(self.skills):
            now = time.monotonic()
            if self.app.engine.dismiss(index):
                self.dismissed_at = now
                self.update(self.app.engine)
            elif now - self.dismissed_at > 0.5:  # 끄려고 두 번 눌렀을 때 소리가 나지 않게
                self.app.preview_skill(self.skills[index])
