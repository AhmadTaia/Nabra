"""Floating status pill at the bottom of the screen: a native layered window with anti-aliased numpy rendering.

Sits at the screen bottom while the taskbar is hidden and glides just above it when it shows (like Wispr Flow).
Click-through and never takes focus, so pastes still land in your app. Idle costs nothing: frames are only
redrawn while something moves.
"""
import collections, colorsys, ctypes, ctypes.wintypes as wt, math, time
import numpy as np

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # draw at real pixels: no blurry upscaling on 125%/150% displays
except OSError:
    pass
S = user32.GetDpiForSystem() / 96

# shared with the audio threads: mode is "idle", "recording" or "working"; notes is True while the notetaker runs
state = {"mode": "idle", "notes": False, "ask": False, "levels": collections.deque([0.0] * 6, maxlen=6), "bands": np.zeros(3)}
BANDS = ((80, 300), (300, 1500), (1500, 5000))  # Hz: voice body, vowels, consonants -> slow, medium, fast waves


def feed(chunk, rate=16000):
    """Called with each ~50 ms of mic audio: loudness plus how the voice's energy splits across BANDS."""
    if not len(chunk):
        return
    state["levels"].append(float(np.sqrt(np.mean(chunk ** 2))))
    power = np.abs(np.fft.rfft(chunk)) ** 2
    hz = np.fft.rfftfreq(len(chunk), 1 / rate)
    energy = np.array([power[(hz >= lo) & (hz < hi)].sum() for lo, hi in BANDS])
    state["bands"] = energy / energy.sum() if energy.sum() > 0 else np.zeros(3)

W, H = int(150 * S), int(48 * S)
BG, RIM, RED = np.array([8, 8, 12.]), np.array([62, 56, 78.]), np.array([255, 69, 58.])
# Gemini-style glow, in purple: three hues drift around the edge so the light seems to flow
VIOLET, MAGENTA, INDIGO = np.array([150, 80, 255.]), np.array([225, 95, 255.]), np.array([95, 110, 255.])
NOTES_HUES = (np.array([255, 70, 165.]), np.array([255, 150, 215.]), np.array([175, 70, 255.]))  # notetaker: hot pink to purple
ASK_HUES = (np.array([150, 80, 255.]), np.array([60, 140, 255.]), np.array([40, 190, 255.]))  # AI helper: purple to blue
HUES = {"dictate": (VIOLET, MAGENTA, INDIGO), "notes": NOTES_HUES, "ask": ASK_HUES}  # set_colors() swaps in picks


def hues(color):
    """One picked colour ("#rrggbb") -> three drifting hues: itself, a lighter neighbour, a deeper neighbour."""
    h, l, s = colorsys.rgb_to_hls(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    return tuple(np.array(colorsys.hls_to_rgb((h + dh) % 1, min(max(l + dl, 0), 1), s)) * 255
                 for dh, dl in ((0, 0), (0.06, 0.12), (-0.07, -0.06)))


def set_colors(colors, defaults):
    for mode, color in colors.items():
        if color.lower() != defaults[mode]:  # the default keeps the hand-tuned original hues
            HUES[mode] = hues(color)
SIZES = {"idle": (19, 5.5), "recording": (30, 16), "working": (44, 14), "notes": (26, 13)}  # half w/h, 96-dpi px
MARGIN = 10  # gap between the pill and the screen bottom / taskbar, 96-dpi px

_py, _px = np.mgrid[0:H, 0:W].astype(np.float32)
_px -= W / 2 - 0.5
_py -= H / 2 - 0.5


def render(hw, hh, mode, t, level, notes, bands=(0.0, 0.0, 0.0), ask=False):
    """One premultiplied BGRA frame. hw/hh are the pill's half-width/half-height in device pixels.
    bands: smoothed low/mid/high voice energy (0-1) that tints the glow while listening. The shape stays a capsule."""
    d = np.hypot(np.maximum(np.abs(_px) - (hw - hh), 0), _py) - hh  # signed distance to the capsule edge
    cover = np.clip(0.5 - d, 0, 1)                                   # 1-px soft edge = anti-aliasing
    inner = np.clip(-d - 1.0 * S + 0.5, 0, 1)                        # inside the 1-px rim
    rgb = RIM + (BG - RIM) * inner[..., None]
    if mode == "idle":
        # resting look: soft top sheen + a faint purple ember along the bottom, hinting at the active glow
        sheen = np.clip(1 - (_py + hh) / (hh * 1.2), 0, 1) * 26
        ember = np.exp(-(_px / (hw * 0.55)) ** 2) * np.clip((_py + hh * 0.2) / (hh * 1.2), 0, 1)
        rgb = rgb + (sheen[..., None] + (HUES["dictate"][0] - BG) * 0.5 * ember[..., None]) * inner[..., None]
    else:
        # light pours in from every edge; its depth ripples around the rim and swells with your voice
        # smooth fields across the pill (angle-based ones made a pinwheel seam in the middle)
        u, v = _px / hw, _py / hh
        flow = (0.5 * np.sin(u * 4 + t * 2.3) + 0.3 * np.sin(v * 3 - t * 3.1 + 1.0)
                + 0.2 * np.sin((u + v) * 3 + t * 1.4 + 2.0))
        if mode == "working":  # transcribing: calm breathing
            depth = hh * 0.3 * (1 + 0.25 * math.sin(t * 3)) * (1 + 0.35 * flow)
        else:                  # listening (dictation or notes): always moving, deeper when you talk
            depth = hh * (0.32 + 0.38 * level) * (1 + (0.45 + 0.25 * level) * flow)
        glow = np.exp(np.minimum(d, 0) / np.maximum(depth, 0.5))    # 1 at the edge, fading toward the middle
        hue1 = (0.5 + 0.5 * np.sin(u * 2.2 + v * 1.3 + t * 0.9))[..., None]
        hue2 = (0.5 + 0.5 * np.sin(v * 2.0 + u * 1.1 - t * 1.3 + 2.0))[..., None]
        violet, magenta, indigo = HUES["ask" if ask else "notes" if mode == "notes" else "dictate"]
        color = violet + (magenta - violet) * hue1
        color = color + (indigo - color) * hue2 * 0.6
        pitch = float(bands[2] - bands[0])  # brighter magenta for higher sounds, deeper indigo for low ones
        color = color + (magenta - color) * max(pitch, 0) * 0.5 * level + (indigo - color) * max(-pitch, 0) * 0.4 * level
        # a soft light that drifts through the middle, like Gemini's
        bx, by = hw * 0.45 * math.sin(t * 0.9), hh * 0.35 * math.sin(t * 1.3 + 1)
        blob = np.exp(-((_px - bx) / (hw * 0.55)) ** 2 - ((_py - by) / (hh * 0.8)) ** 2) * (0.25 + 0.35 * level)
        light = np.clip(glow * 0.95 + blob, 0, 1)
        rgb = rgb + (color - rgb) * (light * inner)[..., None]
        if mode == "working":
            # Release pulse, then a travelling wave of five rounded lights.
            pulse = math.exp(-t * 7)
            sweep = np.exp(-((u - 1.25 * math.sin(t * 4 - 1.1)) / 0.38) ** 2)
            shine = (0.34 * pulse + 0.32 * sweep * glow) * inner
            rgb += (255 - rgb) * shine[..., None]
            for i in range(-2, 3):
                crest = (0.5 + 0.5 * math.cos(8 * t - i * 0.86)) ** 3
                height = hh * (0.06 + 0.34 * crest)
                dx = _px - i * min(hw * 0.19, 7 * S)
                dist = np.hypot(dx, np.maximum(abs(_py) - height, 0))
                bar = np.clip(1.55 * S + 0.5 - dist, 0, 1) * inner
                rgb += (255 - rgb) * (bar * (0.72 + 0.28 * crest))[..., None]
    if notes:  # small red dot at the left end while the notetaker records
        r = min(2.5 * S, hh * 0.55)
        dot = np.clip(0.5 - (np.hypot(_px + hw - max(hh, 3.5 * S), _py) - r), 0, 1) * inner
        rgb = rgb + (RED - rgb) * dot[..., None]
    alpha = cover * 0.95
    out = np.empty((H, W, 4), np.uint8)
    out[..., :3] = (np.clip(rgb, 0, 255) * alpha[..., None])[..., ::-1]
    out[..., 3] = alpha * 255
    return out


# ---------------- Win32 plumbing ----------------

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.GetDC.restype = gdi32.CreateCompatibleDC.restype = gdi32.CreateDIBSection.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.c_void_p, wt.DWORD]
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]


_tray, _tray_top, _sliding_away = None, 0, False


def floor_y():
    """Where the pill should rest: the screen bottom, or the top of the taskbar while it is showing."""
    global _tray
    screen_h = user32.GetSystemMetrics(1)
    tb = wt.RECT()
    if not (_tray and user32.GetWindowRect(_tray, ctypes.byref(tb))):  # cached; re-found if Explorer restarts
        _tray = user32.FindWindowW("Shell_TrayWnd", None)
        if not (_tray and user32.GetWindowRect(_tray, ctypes.byref(tb))):
            return screen_h
    global _tray_top, _sliding_away
    if tb.top != _tray_top:  # remember the last direction, so a frame where it doesn't move causes no jitter
        _sliding_away, _tray_top = tb.top > _tray_top, tb.top
    if screen_h / 2 < tb.top < screen_h - 4 * S:  # hidden leaves only a 2-px sliver
        # sliding up: aim where it will END UP, so the pill leads and never touches it;
        # sliding down: ride its real edge, so the pill (eased, so slightly behind) never drops into it
        return tb.top if _sliding_away else screen_h - (tb.bottom - tb.top)
    return screen_h  # hidden


class Pill:
    def __init__(self):
        self._proc = WNDPROC(self._wndproc)  # keep a reference: ctypes callbacks die if garbage-collected
        hinst = kernel32.GetModuleHandleW(None)
        user32.RegisterClassW(ctypes.byref(WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName="NabraPill")))
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20  # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE | TRANSPARENT
        self.hw, self.hh = SIZES["idle"][0] * S, SIZES["idle"][1] * S
        self.floor = floor_y()
        self.bottom = self.floor - MARGIN * S  # pill's lower edge, eased toward its target every frame
        self.pos = wt.POINT((user32.GetSystemMetrics(0) - W) // 2, int(self.bottom - self.hh - H / 2))
        self.hwnd = user32.CreateWindowExW(ex, "NabraPill", "Nabra", 0x80000000, self.pos.x, self.pos.y, W, H,
                                           None, None, hinst, None)
        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=W, biHeight=-H, biPlanes=1, biBitCount=32)
        self.bits = ctypes.c_void_p()
        gdi32.SelectObject(self.mem_dc, gdi32.CreateDIBSection(self.mem_dc, ctypes.byref(bmi), 0,
                                                               ctypes.byref(self.bits), None, 0))
        self.level, self.last, self.ticks = 0.0, None, 0
        self.vel, self.bands = 0.0, np.zeros(3)
        user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == 0x0113:  # WM_TIMER
            self._tick()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _tick(self):
        mode, notes = state["mode"], state["notes"]
        shown = mode if mode != "idle" else ("notes" if notes else "idle")  # notes animate like listening
        self.ticks += 1
        if self.ticks % 30 == 0:  # other always-on-top windows can cover it; reclaim the top (HWND_TOPMOST)
            user32.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
        self.floor = floor_y()  # every frame: ride along with the taskbar's own slide animation
        # a curve so a normal speaking voice (~0.01-0.03 RMS) already moves it a lot, not just shouting
        target = min(1.0, (max(state["levels"]) / 0.03) ** 0.6)
        # damped spring (not plain easing): pulses with the voice, overshoots a touch, then settles
        self.vel += (target - self.level) * 0.16 - self.vel * 0.4
        self.level = max(0.0, self.level + self.vel)
        self.bands += (np.sqrt(state["bands"]) - self.bands) * 0.2  # sqrt: quieter bands still show
        tw, th = SIZES[shown]
        swell = 1 + (0.1 * self.level if shown in ("recording", "notes") else 0)  # grows a little as you talk
        self.hw += (tw * S * swell - self.hw) * 0.12  # gentle easing at 60 fps: smooth grow/shrink
        self.hh += (th * S * swell - self.hh) * 0.12
        # smooth ease toward the final spot: ~90% there in 8 frames (~130 ms), quicker than the taskbar's slide
        self.bottom += (self.floor - MARGIN * S - self.bottom) * 0.25
        self.pos.y = int(self.bottom - self.hh - H / 2)  # grow upward from the bottom edge
        key = (shown, state["ask"], round(self.hw, 1), round(self.hh, 1), self.pos.y)
        if shown == "idle" and key == self.last:
            return  # nothing moves: skip the redraw entirely
        phase = time.monotonic()
        if shown == "working":
            if not self.last or self.last[0] != shown:
                self.release = phase
            phase -= self.release
        self.last = key
        frame = render(self.hw, self.hh, shown, phase, self.level, notes, self.bands, state["ask"])
        ctypes.memmove(self.bits, frame.ctypes.data, frame.nbytes)
        user32.UpdateLayeredWindow(self.hwnd, ctypes.c_void_p(self.screen_dc), ctypes.byref(self.pos),
                                   ctypes.byref(wt.SIZE(W, H)), ctypes.c_void_p(self.mem_dc),
                                   ctypes.byref(wt.POINT(0, 0)), 0, ctypes.byref(BLENDFUNCTION(0, 0, 255, 1)), 2)

    def run(self):
        user32.SetTimer(self.hwnd, 1, 16, None)  # ~60 fps; idle frames return before drawing, so this stays cheap
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
