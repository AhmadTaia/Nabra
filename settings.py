"""Nabra settings window: API key (with a step-by-step guide), shortcuts and modes, bubble colours and sounds,
and where notes are saved. Writes config.json.

Frosted glass like the AI helper's card: a heavily blurred, tinted snapshot of the screen behind it, with a milky
veil, fine grain and a soft glow in the logo's colours. Every control is drawn into that picture (PIL) and redrawn
on hover, press and focus; clicks are matched against the controls' boxes. Tk only draws text and the text fields.
Run it with Nabra Settings.bat (Nabra also opens it on first start, when there is no API key yet).
"""
import colorsys, ctypes, glob, json, math, os, subprocess, sys, threading, time, urllib.error, urllib.request, webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog

import keyboard
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab, ImageTk

import config, effects, pill
from pill import S  # makes the process DPI-aware: sizes below are in real pixels

HERE = os.path.dirname(os.path.abspath(__file__))
for _f in glob.glob(os.path.join(HERE, "fonts", "*.ttf")):  # Geist + Geist Serif, this process only (FR_PRIVATE)
    ctypes.windll.gdi32.AddFontResourceExW(_f, 0x10, 0)


def px(v):
    return int(v * S)


def box(x0, y0, x1, y1):
    return px(x0), px(y0), px(x1), px(y1)


W, H, L, R = px(480), px(640), 28, 452  # L/R: content edges, in 96-dpi px like every layout number below
# the logo's colours: frosted white into silver, graphite controls, a touch of its golden light; near-black text
TEXT, MUTED, FAINT, LINK, ERR, OK = "#1e1f22", "#4f5157", "#80838a", "#8a6d3b", "#b0443a", "#3f7a52"
SILVER = "#80838a"  # the quiet italic "Restarting Nabra…" after Save
BLUE, VIOLET, FOCUS = (104, 196, 240), (138, 126, 246), (150, 154, 164)  # FOCUS: the silver field ring
MODIFIERS = {29, 42, 54, 56, 64, 91, 92}  # Ctrl, Shift, Alt, Win, and the Copilot key's extra 64: never a shortcut
ESC, BACKSPACE = 1, 14  # Esc cancels a key pick; Backspace is Nabra's "erase last dictation" key
KEY_NAMES = {110: "Copilot", 93: "Menu"}  # nicer than keyboard's names for these two
ENV_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
KEY_PAGE = "https://aistudio.google.com/apikey"
TABS = (("start", "Get started"), ("keys", "Shortcuts"), ("look", "Look & sound"), ("notes", "Notes"))
MODES = (("dictate", "Dictate", "Hold the key, talk, let go. Your words are typed where the cursor is."),
         ("notes", "Notetaker", "Press once to record your mic and PC sound, again to save it as a note."),
         ("ask", "AI helper", "Hold its key, ask a question out loud, get an answer card."))
WHEEL_C, WHEEL_R = (L + 92, 302), 86      # colour wheel centre and radius
SLIDER = (240, 310, R, 310)                # brightness slider: x0, y, x1, y
PREVIEW_C = (346, 240)                     # live bubble preview centre
GLIDE_SECONDS = 0.28                       # the glass pill gliding to a new choice
MODE_ICONS = {"dictate": 0xE720, "notes": 0xE8A5, "ask": 0xE721}  # Segoe Fluent Icons: mic, page, magnifier
OPEN_SECONDS = 0.6                         # the entrance: frost fades in, rises and sharpens
CLOSE_SECONDS = 1.0                        # the exit: light sweep, the pane gathers into the orb, it fades
TAB_SECONDS, TAB_SLIDE = 0.26, 22          # tab change: the page slides in this far (96-dpi px) and fades up
SOUND_ICONS = {"classic": 0xEA8F, "soft": 0xE993, "chime": 0xEC4F, "off": 0xE74F}  # bell, low volume, note, mute
RADIUS = 28                                # card corners
SOUNDS = (("classic", "Classic"), ("soft", "Soft"), ("chime", "Chime"), ("off", "Off"))
TARGETS = (("obsidian", "Obsidian"), ("folder", "Folder"), ("notion", "Notion"))
MUSIC_APPS = (("spotify", "Spotify"), ("apple", "Apple Music"), ("youtube", "YouTube Music"))
SIGN_IN = {"spotify": "https://accounts.spotify.com/login?continue=https%3A%2F%2Fopen.spotify.com%2F",
           "apple": "https://music.apple.com/",  # its Sign In button is top right: Apple has no direct sign-in link
           "youtube": "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fmusic.youtube.com%2F"}
STEPS = ((170, "Open Google AI Studio", "Sign in with any Google account."),
         (226, "Click “Create API key”", "Pick any project, or let it make one for you. It's free."),
         (282, "Copy the key and paste it below", "It starts with AIza. It is saved only on this PC."),
         (482, "Press Save", "Nabra starts in the background. Hold your dictate key and talk."))
TAB_TRACK, SAVE = (L, 72, R, 106), (R - 116, 582, R, 618)


def glass(x, y):
    """Frosted glass: heavy blur, the logo's frosted white fading smoothly into silver (top left to bottom right) for
    dark text, a hint of its golden light in the middle, a milky veil, soft white glows, fine grain."""
    raw = ImageGrab.grab((x, y, x + W, y + H))
    bg = raw.filter(ImageFilter.GaussianBlur(40 * S))
    luma = sum(bg.convert("L").getdata()) / (W * H * 255)
    bg = Image.blend(bg.convert("L").convert("RGB"), bg, 0.25)  # mostly neutral: the desktop's colours barely show
    t = (np.linspace(0, 0.35, W)[None, :] + np.linspace(0, 0.65, H)[:, None]) ** 1.3  # diagonal, eased
    top, bottom = np.array([251, 251, 252]), np.array([200, 202, 208])  # frosted white -> silver
    tint = Image.fromarray((top + (bottom - top) * t[..., None]).astype(np.uint8), "RGB")
    img = Image.blend(bg, tint, 0.86 - 0.08 * luma).convert("RGBA")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse((-W // 3, -H // 4, W // 2, H // 3), fill=(255, 255, 255, 34))
    d.ellipse((W // 5, H // 3, W - W // 6, H - H // 4), fill=(255, 226, 170, 26))  # the logo's golden light, faint
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(70 * S)))
    fade = Image.linear_gradient("L").resize((W, H))
    veil = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    veil.putalpha(fade.point(lambda v: 70 - v * 40 // 255))  # milky, a little brighter at the top
    img = Image.alpha_composite(img, veil)
    grain = np.random.default_rng(7).normal(0, 1, (H, W))
    noise = np.zeros((H, W, 4), np.uint8)
    noise[..., :3] = np.where(grain[..., None] > 0, 255, 0)
    noise[..., 3] = np.clip(np.abs(grain) * 5, 0, 14)  # frosted texture, barely visible
    return Image.alpha_composite(img, Image.fromarray(noise, "RGBA")).convert("RGB"), raw


def card_edges():
    """Anti-aliased card shape and rim, drawn 4x and scaled down. Outside this shape the window is see-through
    (effects.KEY), so the rounded corners show the live desktop (a window region would be jagged)."""
    k = 4
    big, r = (W * k, H * k), px(RADIUS) * k
    line = Image.new("L", big)
    ImageDraw.Draw(line).rounded_rectangle((k, k, big[0] - 1 - k, big[1] - 1 - k), r - k, outline=255,
                                           width=max(k, int(1.3 * S * k)))
    fade = Image.linear_gradient("L").resize((W, H)).point(lambda v: 150 - v * 100 // 255)  # lit from above
    rim = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    rim.putalpha(ImageChops.multiply(line.resize((W, H), Image.LANCZOS), fade))
    return effects.rounded_mask(W, H, px(RADIUS)), rim


def hsv_of(color):
    return colorsys.rgb_to_hsv(*(v / 255 for v in rgb(color)))


def hex_of(h, s, v):
    return "#%02x%02x%02x" % tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))


_wheels = {}


def wheel_art(v):
    """The hue (angle) x saturation (distance) wheel at brightness v, with an anti-aliased edge; cached."""
    v = round(v, 2)
    if v not in _wheels:
        rad = px(WHEEL_R)
        d = 2 * rad + 2
        yy, xx = np.mgrid[0:d, 0:d].astype(np.float32) - (d - 1) / 2
        dist = np.hypot(xx, yy)
        h = (np.arctan2(-yy, xx) / (2 * np.pi)) % 1
        sat = np.clip(dist / rad, 0, 1)
        i, f = np.floor(h * 6).astype(int) % 6, h * 6 - np.floor(h * 6)
        lo, down, up, full = v * (1 - sat), v * (1 - f * sat), v * (1 - (1 - f) * sat), np.full_like(sat, v)
        rgb_ = [np.choose(i, c) for c in ([full, down, lo, lo, up, full], [up, full, full, down, lo, lo],
                                          [lo, lo, up, full, full, down])]
        alpha = np.clip(rad - dist + 0.5, 0, 1)
        _wheels[v] = Image.fromarray((np.dstack(rgb_ + [alpha]) * 255).astype(np.uint8), "RGBA")
    return _wheels[v]


ORIGINAL_HUES = dict(pill.HUES)


def bubble_art(mode, color):
    """What Nabra's bubble looks like in this mode and colour: pill.render's own frame, un-premultiplied."""
    pill.HUES[mode] = ORIGINAL_HUES[mode] if color == config.DEFAULTS["colors"][mode] else pill.hues(color)
    frame = pill.render(39 * S, 20 * S, "notes" if mode == "notes" else "recording", 1.3, 0.6, mode == "notes",
                        (0.3, 0.4, 0.3), mode == "ask")
    a = frame[..., 3:4].astype(np.float32) / 255
    rgb_ = np.clip(frame[..., 2::-1].astype(np.float32) / np.maximum(a, 1 / 255), 0, 255)
    return Image.fromarray(np.dstack([rgb_, frame[..., 3:4]]).astype(np.uint8), "RGBA")


def spaced(label):
    """Small caps label with letter spacing (Tk has none): thin spaces between letters, wider between words."""
    return chr(0x2003).join(chr(0x2009).join(word) for word in label.upper().split())


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def segments(y0, y1, n, gap=6, x0=L, x1=R):
    seg = (x1 - x0 - gap * (n - 1)) / n
    return [(x0 + i * (seg + gap), y0, x0 + i * (seg + gap) + seg, y1) for i in range(n)]


TAB_SEGS = segments(75, 103, len(TABS), 4, L + 3, R - 3)
COLOR_TRACK, SOUND_TRACK = (L, 136, R, 194), (L, 430, R, 488)  # glass capsule pickers on the Look & sound tab
COLOR_SEGS = segments(140, 190, len(MODES), 4, L + 4, R - 4)
SOUND_SEGS = segments(434, 484, len(SOUNDS), 4, L + 4, R - 4)
_capsules = {}


def capsule_art(w, h, fill, rim_top, rim_bottom, shadow, tint=(255, 255, 255)):
    """A glass capsule w x h (real px): soft drop shadow, translucent white body a little brighter at the top,
    and a rim lit from above. Drawn 3x and scaled down for smooth edges; cached per size."""
    key = (w, h, fill, rim_top, rim_bottom, shadow, tint)
    if key not in _capsules:
        k, pad = 3, px(8)
        size = ((w + 2 * pad) * k, (h + 2 * pad) * k)
        rect, r = (pad * k, pad * k, (pad + w) * k - 1, (pad + h) * k - 1), h * k // 2
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        fade = Image.linear_gradient("L").resize(size)
        if shadow:
            m = Image.new("L", size)
            ImageDraw.Draw(m).rounded_rectangle((rect[0], rect[1] + px(3) * k, rect[2], rect[3] + px(3) * k), r, fill=shadow)
            dark = Image.new("RGBA", size, (0, 0, 0, 255))
            dark.putalpha(m.filter(ImageFilter.GaussianBlur(px(5) * k)))
            img.alpha_composite(dark)
        body = Image.new("L", size)
        ImageDraw.Draw(body).rounded_rectangle(rect, r, fill=255)
        glassy = Image.new("RGBA", size, (*tint, 0))
        glassy.putalpha(ImageChops.multiply(body, fade.point(lambda v: min(255, int(fill * (1.35 - 0.6 * v / 255))))))
        img.alpha_composite(glassy)
        line = Image.new("L", size)
        ImageDraw.Draw(line).rounded_rectangle(rect, r, outline=255, width=max(k, int(1.2 * S * k)))
        rim = Image.new("RGBA", size, (255, 255, 255, 0))
        rim.putalpha(ImageChops.multiply(line, fade.point(lambda v: rim_top + (rim_bottom - rim_top) * v // 255)))
        img.alpha_composite(rim)
        _capsules[key] = img.resize((size[0] // k, size[1] // k), Image.LANCZOS)
    return _capsules[key]


TOGGLE_W, TOGGLE_H, TOGGLE_PAD = px(50), px(28), px(8)  # track size; PAD leaves room for the soft shadows
_toggles = {}


TOGGLE_SECONDS, TOGGLE_STEPS = 0.24, 24  # slide time; positions are cached in this many steps


def toggle_art(pos, state=None):
    """A white, softly lit switch (no colour): a glassy track with a bright rim and a big oval knob that casts a
    shadow. pos: 0 = off (dim track, knob left) .. 1 = on (bright track, knob right); in between the knob stretches
    like a drop of glass. state: None, "hover" (deeper shadow) or "press" (knob squishes wider).
    Drawn 4x larger and scaled down for smooth edges; cached per step."""
    pos = round(min(max(pos, 0.0), 1.0) * TOGGLE_STEPS) / TOGGLE_STEPS
    if (pos, state) in _toggles:
        return _toggles[pos, state]
    hover = state is not None
    k, w, h, p = 4, TOGGLE_W * 4, TOGGLE_H * 4, TOGGLE_PAD * 4
    size = (w + 2 * p, h + 2 * p)
    img = Image.new("RGBA", size, (0, 0, 0, 0))

    def shape(b, r, blur=0):
        m = Image.new("L", size)
        ImageDraw.Draw(m).rounded_rectangle(b, r, fill=255)
        return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m

    def shaded(top, bottom, mask, alpha):  # vertical gradient fill through a mask
        g = Image.linear_gradient("L").resize(size)
        fill = Image.composite(Image.new("RGBA", size, bottom), Image.new("RGBA", size, top), g)
        fill.putalpha(mask.point(lambda v: v * alpha // 255))
        return fill

    track = (p, p, p + w - 1, p + h - 1)
    shadow = Image.new("RGBA", size, (0, 0, 0, 255))
    shadow.putalpha(shape((p, p + 2 * k, p + w, p + h + 2 * k), h // 2, 3 * k).point(lambda v: v * 50 // 255))
    img.alpha_composite(shadow)
    mix = lambda a, b: tuple(int(x + (y - x) * pos) for x, y in zip(a, b))  # off: warm grey, on: champagne
    img.alpha_composite(shaded(mix((224, 225, 229), (78, 79, 84)), mix((206, 207, 213), (40, 41, 45)),  # on: graphite
                               shape(track, h // 2), 235))
    rim = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(track, h // 2, outline=(255, 255, 255, int(110 + 90 * pos)),
                                          width=int(1.5 * k * S))
    img.alpha_composite(rim)
    inset = 3 * k
    base, kh = int(h * 1.18), h - 2 * inset
    lo, hi = p + inset, p + w - inset  # the knob always stays inside the track
    centre = lo + base / 2 + (hi - lo - base) * pos
    kw = base * (1 + 0.28 * math.sin(math.pi * pos) + (0.1 if state == "press" else 0))  # stretch mid-slide
    kx0 = int(min(max(centre - kw / 2, lo), hi - kw))
    knob = (kx0, p + inset, int(kx0 + kw), p + inset + kh)
    drop = Image.new("RGBA", size, (0, 0, 0, 255))
    drop.putalpha(shape((knob[0], knob[1] + 2 * k, knob[2], knob[3] + 2 * k), kh // 2, (4 if hover else 3) * k)
                  .point(lambda v: v * (110 if hover else 85) // 255))
    img.alpha_composite(drop)
    img.alpha_composite(shaded((255, 255, 255), (242, 242, 245) if not hover else (248, 248, 250), shape(knob, kh // 2), 255))
    edge = Image.new("RGBA", size, (0, 0, 0, 0))
    e = ImageDraw.Draw(edge)
    e.rounded_rectangle(knob, kh // 2, outline=(214, 214, 220, 255), width=int(1.2 * k * S))  # crisp outer edge
    e.rounded_rectangle((knob[0] + 2 * k, knob[1] + 2 * k, knob[2] - 2 * k, knob[3] - 2 * k), kh // 2 - 2 * k,
                        outline=(255, 255, 255, 170), width=int(k * S))  # inner highlight ring
    img.alpha_composite(edge)
    _toggles[pos, state] = img.resize((size[0] // k, size[1] // k), Image.LANCZOS)
    return _toggles[pos, state]


def add_shortcuts():
    """Start menu entries "Nabra" and "Nabra Settings" with the logo, made once if missing: both a search away."""
    folder = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    pythonw = pythonw if os.path.exists(pythonw) else sys.executable
    q = lambda v: "'" + v.replace("'", "''") + "'"  # PowerShell single-quoted string
    script = "".join(
        f"$l=$s.CreateShortcut({q(link)});$l.TargetPath={q(pythonw)};$l.Arguments={q(target)};"
        f"$l.WorkingDirectory={q(HERE)};$l.IconLocation={q(os.path.join(HERE, 'logo.ico') + ',0')};$l.Save();"
        for name, target in (("Nabra", "nabra.py"), ("Nabra Settings", "settings.py"))
        for link in [os.path.join(folder, name + ".lnk")] if not os.path.exists(link))
    if script and os.path.isdir(folder):
        subprocess.run(["powershell", "-NoProfile", "-Command", "$s=New-Object -ComObject WScript.Shell;" + script],
                       timeout=30, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def nabra_running():
    h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "NabraSingleInstance")  # SYNCHRONIZE; nabra.main makes it
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
    return bool(h)


def nabra_busy():
    """True while the notetaker is recording or still writing a note (from nabra.log): a restart would lose it."""
    try:
        path = os.path.join(HERE, "nabra.log")
        with open(path, encoding="utf-8", errors="replace") as f:
            f.seek(max(0, os.path.getsize(path) - 20000))
            lines = f.read().splitlines()
    except OSError:
        return False
    for line in reversed(lines):
        if line.startswith("notetaker ON"):
            return True
        if line.startswith("notetaker OFF"):  # transcribing: a few minutes at most
            return time.time() - os.path.getmtime(path) < 600
        if line.startswith(("note saved", "note too short", "note sent", "Notion upload", "transcription failed")):
            return False
    return False


def restart_nabra():
    """Stop the running Nabra (only the pythonw running nabra.py, not this window) and start it again."""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                    "Where-Object { $_.CommandLine -like '*nabra.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   timeout=30, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(50):  # the old copy's single-instance lock goes when it exits
        if not nabra_running():
            break
        time.sleep(0.1)
    start_nabra()


def start_nabra():
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    subprocess.Popen([pythonw if os.path.exists(pythonw) else sys.executable, os.path.join(HERE, "nabra.py")], cwd=HERE)


def check_key(key):
    """Ask Gemini for its model list with this key: '' if it works, else the reason in plain words."""
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                 headers={"x-goog-api-key": key})
    try:
        urllib.request.urlopen(req, timeout=10).close()
        return ""
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read())["error"]["message"]
        except Exception:
            msg = f"error {e.code}"
        return "Google says this key isn't valid. Copy it again." if "not valid" in msg else msg[:120]
    except OSError:
        return "Couldn't reach Google. Check your internet connection."


class Settings:
    def __init__(self):
        self.cfg, self.listening, self.hover, self.pressed = config.load(), None, None, None
        self.slides = {}  # mode -> (start time, start position) while its toggle slides
        self.drag, self.color_mode = None, "dictate"  # wheel/slider being dragged; the mode whose colour is edited
        self.hsv = {}  # mode -> exact (h, s, v) while editing: re-reading it from the rounded hex makes the marker shake
        self.tab_change = None  # start time while a new tab slides in
        self.music_open = False  # the music app choice, opened by the AI helper's gear
        self.glides, self.animating = {}, False  # picker -> (start time, start x0, start x1) while its pill glides
        self.tab = "start" if not (self.cfg["api_key"] or ENV_KEY) else "keys"
        self.items, self.hits, self.entries = [], [], []  # (item, tab, notion only), (tab, box, action, link), entries
        self.top = top = tk.Tk()
        have = set(tkfont.families(top))
        if "Geist" in have:  # bundled in fonts/
            self.font, self.med, self.semi = "Geist", "Geist Medium", "Geist SemiBold"
            self.brand = "Geist Serif" if "Geist Serif" in have else "Georgia"  # the app's name only
        else:  # fonts/ missing: Windows' own UI font
            self.font, self.med, self.semi, self.brand = "Segoe UI", "Segoe UI Semibold", "Segoe UI Semibold", "Georgia"
        x, y = (top.winfo_screenwidth() - W) // 2, max(0, (top.winfo_screenheight() - H) // 2 - px(20))
        self.base, self.raw = glass(x, y)
        self.mask, self.rim = card_edges()
        self.x, self.y = x, y
        # outside the corners: see-through (the live desktop). The edge's half-covered pixels blend over the desktop as
        # it was at opening; watch_corners() keeps them in step when the wallpaper or a window behind changes
        self.under = Image.composite(self.raw, Image.new("RGB", (W, H), effects.KEY), self.mask.point(lambda v: 255 * (v > 0)))
        c = px(RADIUS) + 3
        self.corners = [(0, 0, c, c), (W - c, 0, W, c), (0, H - c, c, H), (W - c, H - c, W, H)]
        self.base_rim = Image.alpha_composite(self.base.convert("RGBA"), self.rim)  # fixed: made once, not per frame
        pane = self.under.copy()
        pane.paste(self.base_rim.convert("RGB"), (0, 0), self.mask)
        self.pane = pane.convert("RGBA")  # the empty glass with its rim, over the desktop; controls go on top
        top.title("Nabra settings")
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.0)  # open() fades it in
        top.geometry(f"{W}x{H}+{x}+{y}")
        top.update_idletasks()
        self.c = c = tk.Canvas(top, width=W, height=H, highlightthickness=0, bd=0)
        c.pack()
        self.bg = c.create_image(0, 0, anchor="nw")
        effects.see_through(top, c)
        c.bind("<Motion>", self.motion)
        c.bind("<Leave>", lambda e: self.set_hover(None))
        c.bind("<ButtonPress-1>", self.press)
        c.bind("<ButtonRelease-1>", self.release)
        c.bind("<B1-Motion>", lambda e: self.drag and self.drag(e))

        # header, tabs and the Save bar: on every tab
        self.logo_img = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
        self.logo = ImageTk.PhotoImage(self.logo_img.resize((px(40), px(40)), Image.LANCZOS),
                                       master=top)
        c.create_image(px(L - 2), px(18), image=self.logo, anchor="nw")
        self.text(None, L + 48, 36, "Nabra", font=(self.brand, 23, "bold italic"), anchor="w")
        close = self.text(None, R - 6, 37, "✕", font=("Segoe UI", 11), fill=MUTED, anchor="center")
        self.hit(None, (R - 22, 22, R + 10, 52), self.close, close, MUTED)
        self.tab_text = {}
        for (name, title), b in zip(TABS, TAB_SEGS):
            self.tab_text[name] = self.text(None, (b[0] + b[2]) / 2, 89, title, font=(self.med, 10), anchor="center")
            self.hit(None, b, lambda n=name: self.show(n))
        self.status = self.text(None, L, 600, "", font=(self.font, 10), fill=MUTED, anchor="w", width=px(290))
        self.text(None, (SAVE[0] + SAVE[2]) / 2, 600, "Save", font=(self.semi, 11), fill="#fbf7f0", anchor="center")
        self.hit(None, SAVE, self.save)

        self.build_start()
        self.build_keys()
        self.build_look()
        self.build_notes()
        top.bind("<Escape>", lambda e: self.close() if not self.listening else None)
        top.bind("<Return>", lambda e: self.save())
        self.show(self.tab)
        self.open()
        top.after(50, top.focus_force)
        threading.Thread(target=lambda: [toggle_art(i / TOGGLE_STEPS, st) for st in ("hover", None, "press")
                                         for i in range(TOGGLE_STEPS + 1)], daemon=True).start()  # smooth first slide

    # ---- pages ----
    def build_start(self):
        t = "start"
        self.text(t, L, 118, "Nabra turns your voice into text with Google's Gemini. It needs your own free API key, "
                             "and getting one takes about a minute.", fill=MUTED, width=px(R - L))
        for i, (y, title, sub) in enumerate(STEPS, 1):
            self.text(t, L + 13, y + 13, str(i), font=(self.semi, 10), anchor="center")
            self.text(t, L + 40, y + 1, title, font=(self.med, 11))
            self.text(t, L + 40, y + 23, sub, font=(self.font, 9), fill=FAINT, width=px(290 if i == 1 else R - L - 40))
        self.text(t, R - 48, 185, "Open  ↗", font=(self.med, 10), anchor="center")
        self.hit(t, (R - 96, 170, R, 200), lambda: webbrowser.open(KEY_PAGE))
        self.key = self.entry(t, 340, self.cfg["api_key"], secret=True, right=56)
        paste = self.text(t, R - 14, 358, "Paste", font=(self.med, 10), fill=LINK, anchor="e")
        self.hit(t, (R - 56, 340, R, 376), self.paste_key, paste)
        self.text(t, L + 55, 404, "Test key", font=(self.med, 10), anchor="center")
        self.hit(t, (L, 388, L + 110, 420), self.test_key)
        self.key_result = self.text(t, L + 124, 404, "", font=(self.font, 10), fill=MUTED, anchor="w", width=px(300))
        if ENV_KEY and not self.cfg["api_key"]:
            self.text(t, L, 432, "Already set up on this PC: leave the box empty to keep using the "
                                 "GEMINI_API_KEY environment variable.", font=(self.font, 9), fill=FAINT, width=px(R - L))
        self.text(t, L, 538, "The free tier has a daily limit that is plenty for dictation. If Nabra starts beeping "
                             "errors late in the day, the limit was reached; it resets the next day.",
                  font=(self.font, 9), fill=FAINT, width=px(R - L))

    def build_keys(self):
        t = "keys"
        self.key_text = {}
        for i, (mode, title, desc) in enumerate(MODES):
            y = 118 + i * 88
            self.text(t, L + 16, y + 13, title, font=(self.semi, 12))
            self.text(t, L + 16, y + 40, desc, font=(self.font, 9), fill=FAINT, width=px(250))
            self.hit(t, (R - 72, y + 6, R - 12, y + 42), lambda m=mode: self.toggle(m))
            self.key_text[mode] = self.text(t, R - 83, y + 58, self.key_label(mode), font=(self.med, 10),
                                            anchor="center")
            self.hit(t, (R - 150, y + 45, R - 16, y + 71), lambda m=mode: self.pick_key(m))
        icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in tkfont.families(self.top) else "Segoe MDL2 Assets"
        gear = self.text(t, R - 92, 118 + 2 * 88 + 24, chr(0xE713), font=(icons, 13), fill=MUTED, anchor="center")
        self.hit(t, (R - 106, 118 + 2 * 88 + 10, R - 78, 118 + 2 * 88 + 38), self.toggle_music, gear, TEXT)
        self.text(t, L, 392, "Pick keys you don't use for anything else: Nabra hides them from other apps. "
                             "Save restarts Nabra with the new keys.", "hints", font=(self.font, 9), fill=FAINT, width=px(R - L))
        self.text(t, L, 436, "To erase the last dictation, tap Backspace while you hold the dictate key. "
                             "A mode that is switched off leaves its key to your other apps.", "hints",
                  font=(self.font, 9), fill=FAINT, width=px(R - L))
        # the AI helper's music app, behind its gear
        self.text(t, L, 390, spaced("Play songs and Quran in"), "music", font=(self.med, 8), fill=FAINT)
        for (value, title), b in zip(MUSIC_APPS, segments(410, 444, len(MUSIC_APPS))):
            self.text(t, (b[0] + b[2]) / 2, 427, title, "music", font=(self.med, 10), anchor="center")
            self.hit(t, b, lambda v=value: self.set_music(v), when="music")
        self.text(t, L, 456, "Song and Quran cards get a button that opens them there. Picking an app opens its "
                             "sign-in page in your browser.", "music", font=(self.font, 9), fill=FAINT, width=px(R - L))

    def build_look(self):
        t = "look"
        self.text(t, L, 118, spaced("Bubble colour"), font=(self.med, 8), fill=FAINT)
        icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in tkfont.families(self.top) else "Segoe MDL2 Assets"
        self.picker_text = {}  # (picker, value) -> (icon, label) text items, lit when chosen
        for picker, choices, segs, pick in (("color", [(m, title, MODE_ICONS[m]) for m, title, _ in MODES], COLOR_SEGS,
                                             self.pick_color_mode),
                                            ("sound", [(n, title, SOUND_ICONS[n]) for n, title in SOUNDS], SOUND_SEGS,
                                             self.set_sound)):
            for (value, title, icon), b in zip(choices, segs):
                mid, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                self.picker_text[picker, value] = (
                    self.text(t, mid, cy - 8, chr(icon), font=(icons, 13), anchor="center"),
                    self.text(t, mid, cy + 13, title, font=(self.med, 9), anchor="center"))
                self.hit(t, b, lambda v=value, f=pick: f(v))
        self.text(t, SLIDER[0], 284, spaced("Brightness"), font=(self.med, 7), fill=FAINT)
        self.hex_text = self.text(t, SLIDER[0], 332, "", font=(self.med, 10), fill=MUTED)
        reset = self.text(t, R, 332, "Reset", font=(self.med, 10), fill=LINK, anchor="ne")
        self.hit(t, (R - 50, 326, R, 352), self.reset_color, reset)
        self.text(t, SLIDER[0], 360, "Drag on the wheel to pick a colour.", font=(self.font, 9), fill=FAINT)
        self.text(t, L, 410, spaced("Sounds"), font=(self.med, 8), fill=FAINT)
        self.text(t, L, 498, "Nabra beeps when the notetaker starts or stops and when something goes wrong. "
                             "Click a set to hear it.", font=(self.font, 9), fill=FAINT, width=px(R - L))

    def build_notes(self):
        t = "notes"
        self.text(t, L, 118, spaced("Save notes to"), font=(self.med, 8), fill=FAINT)
        for (value, title), b in zip(TARGETS, segments(140, 174, len(TARGETS))):
            self.text(t, (b[0] + b[2]) / 2, 157, title, font=(self.med, 10), anchor="center")
            self.hit(t, b, lambda v=value: self.set_target(v))
        self.text(t, L, 184, "Apple Notes and Samsung Notes have no way for Windows apps to add notes, so they "
                             "aren't offered. Pick a folder instead: a OneDrive folder reaches your phone too.",
                  font=(self.font, 9), fill=FAINT, width=px(R - L))
        self.folder_label = self.text(t, L, 240, "", font=(self.med, 10), fill=MUTED)
        self.folder = self.entry(t, 258, self.cfg["notes_folder"], right=70)
        browse = self.text(t, R - 14, 276, "Browse", font=(self.med, 10), fill=LINK, anchor="e")
        self.hit(t, (R - 70, 258, R, 294), self.browse, browse)
        self.text(t, L, 306, "Notion integration token", font=(self.med, 10), fill=MUTED, notion=True)
        self.token = self.entry(t, 324, self.cfg["notion_token"], secret=True, notion=True)
        self.text(t, L, 370, "Notion page link", font=(self.med, 10), fill=MUTED, notion=True)
        self.page = self.entry(t, 388, self.cfg["notion_page"], notion=True)
        guide = self.text(t, L, 436, "1. Make an integration at notion.so/my-integrations and copy its token.\n"
                                     "2. Open the page for your notes, then ••• → Connections → add it.\n"
                                     "3. Copy the page's link (Share → Copy link) and paste it above.     Open ↗",
                          font=(self.font, 9), fill=LINK, width=px(R - L), notion=True)
        self.hit(t, (L, 432, R, 492), lambda: self.cfg["notes_to"] == "notion" and
                 webbrowser.open("https://www.notion.so/my-integrations"), guide)

    # ---- building blocks ----
    def text(self, tab, x, y, text, notion=False, **kw):
        kw = {"font": (self.font, 10), "fill": TEXT, "anchor": "nw", **kw}
        item = self.c.create_text(px(x), px(y), text=text, **kw)
        self.items.append((item, tab, notion))
        return item

    def entry(self, tab, y, value, secret=False, right=0, notion=False):
        e = tk.Entry(self.top, relief="flat", bd=0, highlightthickness=0, fg=TEXT, insertbackground=TEXT,
                     font=(self.font, 11), show="•" if secret else "", selectbackground="#5a6db8")
        e.insert(0, value)
        e.box = box(L, y, R, y + 36)
        e.window = self.c.create_window(px(L + 14), px(y + 18), window=e, anchor="w", width=px(R - L - 28 - right))
        e.tab, e.notion = tab, notion
        e.bind("<FocusIn>", lambda ev: self.draw())
        e.bind("<FocusOut>", lambda ev: self.draw())
        e.hot = False
        e.bind("<Enter>", lambda ev: (setattr(e, "hot", True), self.draw()))
        e.bind("<Leave>", lambda ev: (setattr(e, "hot", False), self.draw()))
        self.items.append((e.window, tab, notion))
        self.entries.append(e)
        return e

    def hit(self, tab, b, action, link=None, link_fill=LINK, when=False):
        """A clickable box; `link`: a text item that lights up on hover instead of a box; `when`: as in visible()."""
        self.hits.append((tab, box(*b), action, (link, link_fill) if link else None, when))

    def hit_at(self, e):
        return next((h for h in self.hits if self.visible(h[0], h[4]) and h[1][0] <= e.x <= h[1][2]
                     and h[1][1] <= e.y <= h[1][3]), None)

    def motion(self, e):
        h = self.hit_at(e)
        self.c.config(cursor="hand2" if h or self.drag_at(e) else "")
        self.set_hover(h)

    def set_hover(self, h):
        if h is self.hover:
            return
        for old_new in (self.hover, h):
            if old_new and old_new[3]:
                item, fill = old_new[3]
                self.c.itemconfigure(item, fill=TEXT if old_new is h else fill)
        self.hover = h
        self.draw()

    def press(self, e):
        self.drag = self.drag_at(e)
        if self.drag:
            return self.drag(e)
        self.pressed = self.hit_at(e)
        if self.pressed:
            self.draw()

    def release(self, e):
        if self.drag:
            self.drag = None
            return
        h, self.pressed = self.pressed, None
        if h and h is self.hit_at(e) and not self.listening:
            h[2]()
        else:
            self.draw()

    def state(self, b):
        """'press', 'hover' or None for the control with this (96-dpi) box."""
        b = box(*b)
        return ("press" if self.pressed and self.pressed[1] == b else
                "hover" if self.hover and self.hover[1] == b and not self.hover[3] else None)

    def visible(self, tab, notion):
        """notion: False (always), True (Notion notes only), "music" / "hints" (music choice open / closed)."""
        shown = {True: self.cfg["notes_to"] == "notion", "music": self.music_open, "hints": not self.music_open}
        return tab in (None, self.tab) and (not notion or shown[notion])

    # ---- drawing ----
    def shapes(self, layer):
        d = ImageDraw.Draw(layer)

        def panel(b, fill, border, r=12, fill_rgb=(255, 255, 255), border_rgb=(166, 169, 176), width=1):
            d.rounded_rectangle(box(*b), px(r), fill=(*fill_rgb, fill), outline=(*border_rgb, border),
                                width=max(1, px(width)))

        def button(b, selected=False, r=10):
            """Frosted button: lighter when hovered, lighter still when pressed or selected, lit top edge."""
            st = self.state(b)
            fill = 250 if st == "press" else 235 if selected else 200 if st == "hover" else 150
            panel(b, fill, 120 if selected or st else 70, r)
            x0, y0, x1, _ = box(*b)
            d.line((x0 + px(r), y0 + 1, x1 - px(r), y0 + 1), fill=(255, 255, 255, 220))

        panel(TAB_TRACK, 90, 60, 13)  # segmented control track
        for (name, _), b in zip(TABS, TAB_SEGS):
            if name != self.tab and self.state(b):
                panel(b, 130 if self.state(b) == "hover" else 170, 0, 10)
        gx0, gx1 = self.glide_rect("tab", TAB_SEGS, [n for n, _ in TABS].index(self.tab))
        panel((gx0, TAB_SEGS[0][1], gx1, TAB_SEGS[0][3]), 240, 110, 10)
        page = layer  # everything below belongs to the tab: drawn on its own layer so it can slide and fade in
        layer = Image.new("RGBA", page.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for e in self.entries:
            if self.visible(e.tab, e.notion):
                focused = self.top.focus_get() is e
                hover = e.hot or bool(self.hover and self.hover[1][1] == e.box[1])  # field, or its Paste/Browse
                d.rounded_rectangle(e.box, px(12), fill=(255, 255, 255, 235 if focused else 205),  # even colour
                                    outline=(*FOCUS, 230) if focused else (166, 169, 176, 130 if hover else 80),
                                    width=max(2, px(1.6)) if focused else max(1, px(1)))
        if self.tab == "start":
            for y, *_ in STEPS:
                d.ellipse(box(L, y, L + 26, y + 26), fill=(255, 255, 255, 190), outline=(166, 169, 176, 120))
            button((R - 96, 170, R, 200))
            button((L, 388, L + 110, 420))
        elif self.tab == "keys":
            for i, (mode, *_) in enumerate(MODES):
                y = 118 + i * 88
                panel((L, y, R, y + 80), 110, 60, 16)  # card
                art = toggle_art(self.toggle_pos(mode), self.state((R - 72, y + 6, R - 12, y + 42)))
                layer.alpha_composite(art, (px(R - 66) - TOGGLE_PAD, px(y + 10) - TOGGLE_PAD))
                button((R - 150, y + 45, R - 16, y + 71), self.listening == mode)
            if self.music_open:
                for (value, _), b in zip(MUSIC_APPS, segments(410, 444, len(MUSIC_APPS))):
                    button(b, self.cfg["music_app"] == value)
        elif self.tab == "look":
            self.picker(layer, "color", COLOR_TRACK, COLOR_SEGS, [m for m, *_ in MODES].index(self.color_mode))
            self.picker(layer, "sound", SOUND_TRACK, SOUND_SEGS, [n for n, _ in SOUNDS].index(self.cfg["sound"]))
            color = self.cfg["colors"][self.color_mode]
            h, sat, v = self.color_hsv()
            cx, cy, rad = px(WHEEL_C[0]), px(WHEEL_C[1]), px(WHEEL_R)
            d.ellipse((cx - rad - px(5), cy - rad - px(5), cx + rad + px(5), cy + rad + px(5)),
                      fill=(255, 255, 255, 120), outline=(166, 169, 176, 90))  # glass ring around the wheel
            layer.alpha_composite(wheel_art(v), (cx - rad - 1, cy - rad - 1))
            mx, my = cx + math.cos(2 * math.pi * h) * sat * rad, cy - math.sin(2 * math.pi * h) * sat * rad
            d.ellipse((mx - px(10), my - px(9), mx + px(10), my + px(11)), fill=(0, 0, 0, 70))  # marker shadow
            d.ellipse((mx - px(9), my - px(9), mx + px(9), my + px(9)), fill=(*rgb(color), 255),
                      outline=(255, 255, 255, 255), width=max(2, px(2.5)))
            x0, y, x1 = px(SLIDER[0]), px(SLIDER[1]), px(SLIDER[2])
            ramp = Image.composite(Image.new("RGBA", (x1 - x0, px(8)), (*rgb(hex_of(h, sat, 1)), 255)),
                                   Image.new("RGBA", (x1 - x0, px(8)), (0, 0, 0, 255)),
                                   Image.linear_gradient("L").rotate(90).resize((x1 - x0, px(8))))
            track = Image.new("L", ramp.size)
            ImageDraw.Draw(track).rounded_rectangle((0, 0, ramp.width - 1, ramp.height - 1), px(4), fill=255)
            layer.paste(ramp, (x0, y - px(4)), track)
            d.rounded_rectangle((x0, y - px(4), x1, y + px(4)), px(4), outline=(166, 169, 176, 110))
            kx = x0 + (x1 - x0) * (v - 0.2) / 0.8
            d.ellipse((kx - px(10), y - px(9), kx + px(10), y + px(11)), fill=(0, 0, 0, 70))
            d.ellipse((kx - px(9), y - px(9), kx + px(9), y + px(9)), fill=(250, 250, 252, 255),
                      outline=(200, 200, 208, 255), width=max(1, px(1)))
            bubble = bubble_art(self.color_mode, color)
            layer.alpha_composite(bubble, (px(PREVIEW_C[0]) - bubble.width // 2, px(PREVIEW_C[1]) - bubble.height // 2))
        elif self.tab == "notes":
            for (value, _), b in zip(TARGETS, segments(140, 174, len(TARGETS))):
                button(b, self.cfg["notes_to"] == value)
        dx, fade = self.tab_offset()
        if fade < 1:
            layer = layer.transform(layer.size, Image.AFFINE, (1, 0, -px(dx), 0, 1, 0))
            layer.putalpha(layer.getchannel("A").point(lambda a: round(a * fade)))
        page.alpha_composite(layer)
        layer, d = page, ImageDraw.Draw(page)
        st = self.state(SAVE)
        x0, y0, x1, y1 = box(*SAVE)  # primary button: the same smooth glass as the chosen picker pill, a touch brighter
        layer.alpha_composite(capsule_art(x1 - x0, y1 - y0, 255 if st == "press" else 225 if st == "hover" else 200,
                                          120, 30, 70, tint=(38, 39, 43)), (x0 - px(8), y0 - px(8)))  # graphite, like the logo's dark half

    def picker(self, layer, key, track, segs, index):
        """A glass capsule track with a raised glass pill on the chosen item (it glides when the choice changes)."""
        pad = px(8)
        x0, y0, x1, y1 = box(*track)
        layer.alpha_composite(capsule_art(x1 - x0, y1 - y0, 70, 200, 90, 55), (x0 - pad, y0 - pad))
        for b in segs:  # a faint glow under the item the mouse is over
            if self.state(b) and b is not segs[index]:
                bx0, by0, bx1, by1 = box(*b)
                layer.alpha_composite(capsule_art(bx1 - bx0, by1 - by0, 60, 120, 60, 0), (bx0 - pad, by0 - pad))
        gx0, gx1 = self.glide_rect(key, segs, index)
        top, bottom = px(segs[0][1]), px(segs[0][3])
        layer.alpha_composite(capsule_art(px(gx1) - px(gx0), bottom - top, 190, 255, 160, 60), (px(gx0) - pad, top - pad))

    def glide_rect(self, key, segs, index):
        """The chosen pill's x0, x1 (96-dpi): eased from where it was, stretching a little mid-glide."""
        x0, x1 = segs[index][0], segs[index][2]
        if key not in self.glides:
            return x0, x1
        t0, sx0, sx1 = self.glides[key]
        t = min((time.perf_counter() - t0) / GLIDE_SECONDS, 1.0)
        e, stretch = 1 - (1 - t) ** 3, 14 * math.sin(math.pi * t)
        return sx0 + (x0 - sx0) * e - stretch / 2, sx1 + (x1 - sx1) * e + stretch / 2

    def glide(self, key, segs, old_index):
        """Start the pill gliding from wherever it is now (even mid-glide)."""
        self.glides[key] = (time.perf_counter(), *self.glide_rect(key, segs, old_index))
        self.start_animation()

    def tab_offset(self):
        """(x offset, opacity) of the tab's page while it slides in after a tab change."""
        if not self.tab_change:
            return 0, 1.0
        t = min((time.perf_counter() - self.tab_change) / TAB_SECONDS, 1.0)
        e = 1 - (1 - t) ** 3
        return TAB_SLIDE * (1 - e), e

    def color_hsv(self):
        """The edited mode's colour as exact h, s, v: kept while dragging, re-read only if the hex changed."""
        color = self.cfg["colors"][self.color_mode]
        kept = self.hsv.get(self.color_mode)
        return kept if kept and hex_of(*kept) == color else hsv_of(color)

    def close(self):
        """Exit: light sweeps across the glass, then the pane gathers into the middle, rounding and frosting into the
        orb logo, which turns as it forms, then softly shrinks and fades away."""
        if getattr(self, "closing", False):
            return
        self.closing = True
        self.slides, self.glides, self.tab_change = {}, {}, None
        effects.animate_close(self.top, self.c, self.bg, self.mask, self.logo_img, px(RADIUS), S,
                              CLOSE_SECONDS, on_photo=lambda p: setattr(self, "photo", p))

    def start_animation(self):
        if not self.animating:
            self.animating = True
            effects.fine_timer(True)
            self.animate()

    def open(self):
        """Entrance: the pane fades in as soft frost and rises a little into place, the glass sharpening as it settles,
        then the page slides in. Opacity and position are the window's own (Windows draws them: no lag).
        (The exit gathers everything back into the orb.)"""
        self.draw()  # the finished pane, to sharpen into
        self.open_hidden = [i for i in self.c.find_all() if i != self.bg and self.c.itemcget(i, "state") != "hidden"]
        for item in self.open_hidden:  # everything showing now, logo included, comes back when the frost is done
            self.c.itemconfigure(item, state="hidden")
        soft = self.under.copy()
        soft.paste(Image.alpha_composite(self.base_rim, self.layer).convert("RGB").resize((W // 4, H // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
                   .resize((W, H), Image.BILINEAR), (0, 0), self.mask)
        self.opening = (time.perf_counter(), self.composed, soft)
        self.photo = ImageTk.PhotoImage(soft, master=self.top)
        self.c.itemconfigure(self.bg, image=self.photo)
        effects.fine_timer(True)
        self.top.after(1, self.open_frame)

    def open_frame(self):
        t0, card, soft = self.opening
        t = min((time.perf_counter() - t0) / OPEN_SECONDS, 1.0)
        if t >= 1.0:
            effects.fine_timer(False)
            self.opening = None
            self.top.attributes("-alpha", 1.0)
            self.top.geometry(f"+{self.x}+{self.y}")
            for item in self.open_hidden:
                self.c.itemconfigure(item, state="normal")
            self.show()  # text and fields back, the real pane drawn
            self.tab_change = time.perf_counter()  # and the page slides in
            self.top.after(300, self.watch_corners)
            return self.start_animation()
        e = 1 - (1 - t) ** 3  # ease-out cubic: appears quickly, settles gently
        self.top.attributes("-alpha", min(1.0, e * 1.5))
        self.top.geometry(f"+{self.x}+{self.y + round(px(16) * (1 - e))}")
        self.photo = ImageTk.PhotoImage(Image.blend(soft, card, min(1.0, max(0.0, (e - 0.2) / 0.8))), master=self.top)
        self.c.itemconfigure(self.bg, image=self.photo)
        self.top.after(1, self.open_frame)

    def watch_corners(self):
        """Every 0.3 s: re-blend the rounded corners' edge pixels with what is behind the window now. Their see-through
        neighbours show it, so the curve stays smooth on a new wallpaper or window, not tinted by the old one."""
        if getattr(self, "closing", False) or not self.top.winfo_exists():
            return
        if not (self.opening or self.animating):
            x0, y0, changed = self.top.winfo_rootx(), self.top.winfo_rooty(), False
            for box in self.corners:
                try:
                    shot = ImageGrab.grab((x0 + box[0], y0 + box[1], x0 + box[2], y0 + box[3])).convert("RGB")
                except OSError:
                    break
                m = self.mask.crop(box)
                seen = m.point(lambda v: 255 * (v == 0))  # fully see-through: these pixels show the desktop
                # each edge pixel takes the average of the see-through pixels around it (normalised blur)
                num = np.asarray(Image.composite(shot, Image.new("RGB", shot.size), seen).filter(ImageFilter.GaussianBlur(2.5)), float)
                den = np.asarray(seen.filter(ImageFilter.GaussianBlur(2.5)), float)[..., None]
                est = Image.fromarray(np.where(den > 2, num * 255 / np.maximum(den, 1), 0).clip(0, 255).astype(np.uint8))
                edge = m.point(lambda v: 255 * (0 < v < 255))
                old = self.under.crop(box)
                if ImageChops.multiply(ImageChops.difference(est, old).convert("L"), edge).getextrema()[1] <= 6:
                    continue
                under = Image.composite(est, old, edge)
                self.under.paste(under, box)
                pane = under.copy()
                pane.paste(self.base_rim.crop(box).convert("RGB"), (0, 0), m)
                self.pane.paste(pane.convert("RGBA"), box)
                changed = True
            if changed:
                self.draw()
        self.top.after(300, self.watch_corners)

    def draw(self):
        if getattr(self, "opening", None):  # the entrance owns the picture until it is done
            return
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        self.shapes(layer)
        self.layer = layer
        img = Image.alpha_composite(self.pane, layer).convert("RGB")  # controls never reach the rounded edge
        self.composed = img
        self.photo = ImageTk.PhotoImage(img, master=self.top)  # keep a reference: Tk drops collected images
        self.c.itemconfigure(self.bg, image=self.photo)
        for e in self.entries:  # each field takes its box's colour, so it reads as part of the glass
            x0, y0, x1, y1 = e.box
            bg = "#%02x%02x%02x" % img.crop((x0 + px(14), y0 + px(8), x1 - px(14), y1 - px(8))).resize((1, 1)).getpixel((0, 0))
            if bg != getattr(e, "glass_bg", None):  # a Tk call per field per frame slows every animation
                e.glass_bg = bg
                e.configure(bg=bg)

    def show(self, tab=None):
        if tab and tab != self.tab:
            self.glide("tab", TAB_SEGS, [n for n, _ in TABS].index(self.tab))
            self.tab_change = time.perf_counter()
        self.tab = tab or self.tab
        for item, t, notion in self.items:
            self.c.itemconfigure(item, state="normal" if self.visible(t, notion) else "hidden")
        for name, item in self.tab_text.items():
            self.c.itemconfigure(item, fill=TEXT if name == self.tab else MUTED)
        notion, value = self.cfg["notes_to"] == "notion", self.cfg["notes_to"]
        self.c.itemconfigure(self.folder_label, text="Audio and backup folder" if notion else
                             "Notes folder (inside your vault)" if value == "obsidian" else "Notes folder")
        if not self.listening:
            for mode, item in self.key_text.items():
                self.c.itemconfigure(item, text=self.key_label(mode))
        self.c.itemconfigure(self.hex_text, text=self.cfg["colors"][self.color_mode].upper())
        chosen = {("color", self.color_mode), ("sound", self.cfg["sound"])}
        for key, items in self.picker_text.items():
            for item in items:
                self.c.itemconfigure(item, fill=TEXT if key in chosen else MUTED)
        self.draw()

    # ---- actions ----
    def paste_key(self):
        try:
            text = self.top.clipboard_get().strip()
        except tk.TclError:
            return self.say("The clipboard is empty: copy the key in AI Studio first.", ERR)
        self.key.delete(0, "end")
        self.key.insert(0, text)
        self.test_key()

    def test_key(self):
        key = self.key.get().strip() or ENV_KEY
        if not key:
            return self.c.itemconfigure(self.key_result, text="Paste a key first.", fill=ERR)
        self.c.itemconfigure(self.key_result, text="Checking…", fill=MUTED)

        def run():
            problem = check_key(key)
            self.top.after(0, lambda: self.c.itemconfigure(
                self.key_result, text=problem or "✓  The key works.", fill=ERR if problem else OK))
        threading.Thread(target=run, daemon=True).start()

    def toggle(self, mode):
        modes = self.cfg["modes"]
        modes[mode] = not modes[mode]
        if not any(modes.values()):
            modes[mode] = True
            self.say("Keep at least one mode on.", ERR)
            return self.show()
        self.slides[mode] = (time.perf_counter(), 1.0 - modes[mode])  # slide from where it was
        self.start_animation()

    def toggle_pos(self, mode):
        """The knob's position, 0..1: eased while it slides, else the setting."""
        end = float(self.cfg["modes"][mode])
        if mode not in self.slides:
            return end
        t0, start = self.slides[mode]
        t = min((time.perf_counter() - t0) / TOGGLE_SECONDS, 1.0)
        eased = 1 - (1 - t) ** 3  # ease-out: quick start, soft landing
        return start + (end - start) * eased

    def place_page(self, dx):
        """Move the tab pages' text and fields to x offset dx (96-dpi) from where they belong."""
        step = px(dx) - getattr(self, "page_dx", 0)
        if step:
            for item, t, _ in self.items:
                if t is not None:
                    self.c.move(item, step, 0)
            self.page_dx = px(dx)

    def animate(self):
        now = time.perf_counter()
        if self.tab_change and now - self.tab_change >= TAB_SECONDS + 0.02:
            self.tab_change = None
        self.place_page(self.tab_offset()[0])
        self.slides = {m: s for m, s in self.slides.items() if now - s[0] < TOGGLE_SECONDS + 0.02}
        self.glides = {k: g for k, g in self.glides.items() if now - g[0] < GLIDE_SECONDS + 0.02}
        self.draw()
        self.animating = bool(self.slides or self.glides or self.tab_change)
        if self.animating:
            self.top.after(2, self.animate)
        else:
            effects.fine_timer(False)

    def set_color(self, mode, color):
        self.cfg["colors"][mode] = color
        self.show()

    def pick_color_mode(self, mode):
        modes = [m for m, *_ in MODES]
        if mode != self.color_mode:
            self.glide("color", COLOR_SEGS, modes.index(self.color_mode))
        self.color_mode = mode
        self.show()

    def reset_color(self):
        self.set_color(self.color_mode, config.DEFAULTS["colors"][self.color_mode])

    def drag_at(self, e):
        """The wheel's or the slider's drag handler under the mouse, on the Look & sound tab."""
        if self.tab != "look":
            return None
        if math.hypot(e.x - px(WHEEL_C[0]), e.y - px(WHEEL_C[1])) <= px(WHEEL_R + 6):
            return self.wheel_drag
        if px(SLIDER[0] - 10) <= e.x <= px(SLIDER[2] + 10) and abs(e.y - px(SLIDER[1])) <= px(14):
            return self.slider_drag
        return None

    def wheel_drag(self, e):
        dx, dy = e.x - px(WHEEL_C[0]), px(WHEEL_C[1]) - e.y
        v = self.color_hsv()[2]
        self.set_hsv((math.atan2(dy, dx) / (2 * math.pi)) % 1, min(math.hypot(dx, dy) / px(WHEEL_R), 1.0), max(v, 0.2))

    def slider_drag(self, e):
        h, sat, _ = self.color_hsv()
        v = 0.2 + 0.8 * min(max((e.x - px(SLIDER[0])) / (px(SLIDER[2]) - px(SLIDER[0])), 0.0), 1.0)  # never black
        self.set_hsv(h, sat, v)

    def set_hsv(self, h, s, v):
        self.hsv[self.color_mode] = (h, s, v)
        self.set_color(self.color_mode, hex_of(h, s, v))

    def set_sound(self, name):
        names = [n for n, _ in SOUNDS]
        if name != self.cfg["sound"]:
            self.glide("sound", SOUND_SEGS, names.index(self.cfg["sound"]))
        self.cfg["sound"] = name
        self.show()
        threading.Thread(target=config.play, args=(name, "notes_on"), daemon=True).start()

    def toggle_music(self):
        self.music_open = not self.music_open
        self.show()

    def set_music(self, value):
        if value != self.cfg["music_app"]:
            webbrowser.open(SIGN_IN[value])
        self.cfg["music_app"] = value
        self.show()

    def set_target(self, value):
        self.cfg["notes_to"] = value
        self.show()

    def browse(self):
        path = filedialog.askdirectory(parent=self.top, initialdir=self.folder.get() or os.path.expanduser("~"))
        if path:
            self.folder.delete(0, "end")
            self.folder.insert(0, os.path.normpath(path))

    def key_label(self, mode):
        """What a mode's key button says: its key, or for the AI helper without its own key, Alt + the dictate key."""
        if mode == "ask" and not self.cfg.get("ask_key"):
            return "Alt + " + self.cfg["dictate_name"]
        return self.cfg[mode + "_name"]

    def pick_key(self, which):
        self.listening = which
        self.c.itemconfigure(self.key_text[which], text="Press a key…")
        self.say("Press a key, your Dictate key for Alt + Dictate, or Esc to cancel." if which == "ask" else
                 "Press the key you want, or Esc to cancel.")
        self.draw()
        got = []

        def read():  # keyboard's own hook: Tk can't see scan codes, and Nabra's hook uses them
            while True:
                ev = keyboard.read_event()
                if ev.event_type == "down" and ev.scan_code not in MODIFIERS:
                    return got.append((ev.scan_code, ev.name))

        def wait():  # only the Tk thread may touch the window
            self.got_key(which, *got[0]) if got else self.top.after(50, wait)
        threading.Thread(target=read, daemon=True).start()
        wait()

    def got_key(self, which, scan, name):
        self.listening = None
        self.say("")
        taken = {m: self.cfg.get(m + "_key") for m in ("dictate", "notes", "ask") if m != which}
        if scan == ESC:
            pass
        elif which == "ask" and scan == self.cfg["dictate_key"]:  # back to the default: Alt + the dictate key
            self.cfg["ask_key"], self.cfg["ask_name"] = 0, ""
        elif scan in taken.values():
            self.say("That key is already another shortcut.", ERR)
        elif scan == BACKSPACE:
            self.say("Backspace is taken: while dictating it erases the last dictation.", ERR)
        else:
            self.cfg[which + "_key"] = scan
            self.cfg[which + "_name"] = KEY_NAMES.get(scan) or (name or f"key {scan}").title()
        self.show()

    def say(self, text, color=MUTED, italic=False):
        self.c.itemconfigure(self.status, text=text, fill=color, font=(self.font, 10, "italic") if italic else (self.font, 10))

    def save(self):
        cfg = self.cfg
        cfg.update(api_key=self.key.get().strip(), notes_folder=self.folder.get().strip(),
                   notion_token=self.token.get().strip(), notion_page=self.page.get().strip())
        notion = cfg["notes_to"] == "notion"
        problem = (("start", "Paste your Gemini API key first.") if not (cfg["api_key"] or ENV_KEY) else
                   ("notes", "Choose a notes folder.") if not cfg["notes_folder"] else
                   ("notes", "Paste your Notion integration token.") if notion and not cfg["notion_token"] else
                   ("notes", "That doesn't look like a Notion page link.")
                   if notion and not config.notion_id(cfg["notion_page"]) else None)
        if problem:
            self.show(problem[0])
            return self.say(problem[1], ERR)
        config.save(cfg)
        try:
            add_shortcuts()
        except Exception:  # a convenience only: settings are already saved
            pass
        if not nabra_running():
            start_nabra()
            self.say("Starting Nabra…", SILVER, italic=True)
            return self.top.after(1200, self.close)
        if nabra_busy():
            return self.say("Saved. Nabra is recording a note: stop it, then press Save again to restart Nabra.")
        self.say("Restarting Nabra…", SILVER, italic=True)
        done = []

        def run():
            try:
                restart_nabra()
                done.append(None)
            except Exception as e:  # settings are saved either way
                done.append(e)

        def wait():  # only the Tk thread may touch the window: poll for the restart's result
            if not done:
                return self.top.after(100, wait)
            if done[0] is None:
                return self.top.after(500, self.close)
            self.say(f"Saved, but Nabra didn't restart ({done[0]}). Start it from the Start menu.", ERR)
        threading.Thread(target=run, daemon=True).start()
        wait()


if __name__ == "__main__":
    ctypes.windll.kernel32.CreateMutexW(None, False, "NabraSettingsWindow")
    if ctypes.windll.kernel32.GetLastError() != 183:  # already open (a second click on Nabra): keep just the one window
        Settings().top.mainloop()
