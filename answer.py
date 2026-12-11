"""Centered glass card that shows the AI helper's answer: fixed size, scrolls when long, can hold pictures.

The glass is a blurred, tinted snapshot of the screen behind it, taken the moment it opens.
"""
import bisect, ctypes, math, os, queue, re, time, threading, urllib.parse, webbrowser
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab, ImageOps, ImageTk

from live import _get, _json, scores  # one HTTP helper and user agent for every lookup; today's football scores
from pill import S  # the process is DPI-aware (pill.py): sizes are in real pixels
import effects

W, H, PAD, RADIUS = int(440 * S), int(600 * S), int(28 * S), int(34 * S)
TEXT, MUTED, LINK = "#1e1f22", "#55585e", "#2c2f35"  # crisp white text, softer silver for the question, pale links
# Manrope (fonts/, OFL), loaded for this process only; Windows lists each weight of the variable font as a family.
# Windows 11's own font if it is missing (Geist came out thin and blotchy in Tk's GDI text)
_MANROPE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "Manrope.ttf")
if os.path.exists(_MANROPE) and ctypes.windll.gdi32.AddFontResourceExW(_MANROPE, 0x10, 0):  # FR_PRIVATE
    FONT, SEMI, SERIF = "Manrope", "Manrope SemiBold", "Manrope SemiBold"
else:
    FONT, SEMI, SERIF = "Segoe UI Variable Text", "Segoe UI Variable Text Semibold", "Segoe UI Variable Display Semib"
SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
SUPERSCRIPT = str.maketrans("0123456789", SUPERSCRIPT_DIGITS)  # citations [3] are drawn as ³
IMAGE_LINE = re.compile(r"^\[image:\s*(.+?)\]$", re.IGNORECASE)
SOURCE_LINE = re.compile(r"^\[source:\s*(.+?)\]$", re.IGNORECASE)  # resolved to a real page by source()
SONG_LINE = re.compile(r"^\[song:\s*(.+?)\s*\|\s*(.*?)\s*\|\s*(https://\S*)\s*\|\s*(https://\S+(?:\s+https://\S+)*)\]$")  # live.song
LINK_LINE = re.compile(r"^\[link:\s*(.+?)\s*\|\s*(https://\S+)\]$")  # pages the live data came from (nabra.ask)
_jobs = queue.Queue()
SCORES_REFRESH_MS = 30_000  # live scores on an open card update this often


def blocks(text):
    """Gemini's light markdown -> [(kind, value)]: h (heading), li (bullet), img (picture query), src (source query),
    link ((title, url)), table (rows of cells) or p."""
    out = []
    text, _, lyrics = text.partition("\n[lyrics]\n")  # everything after is lyrics, shown as they are (never parsed)
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        song = SONG_LINE.match(line)
        if song:
            out.append(("song", song.groups()))
            continue
        if line.startswith("[match:") and line.endswith("]") and line.count("|") == 6:  # live.next_game
            out.append(("match", tuple(x.strip() for x in line[7:-1].split("|"))))
            continue
        if line.startswith("[livescores:") and line.endswith("]"):  # nabra.ask: today's scores, fetched for the card
            out.append(("livescores", line[12:-1].strip()))
            continue
        if line.startswith("[arabic:") and line.endswith("]"):  # an ayah (live.quran), drawn right-to-left
            out.append(("arabic", line[8:-1].strip()))
            continue
        if line.startswith("|"):  # markdown table row; the |---| divider row is dropped
            if not re.fullmatch(r"[|:\-\s]+", line):
                cells = [re.sub(r"\*\*|`", "", c).strip() for c in line.strip("|").split("|")]
                if out and out[-1][0] == "table":
                    out[-1][1].append(cells)
                else:
                    out.append(("table", [cells]))
            continue
        link = LINK_LINE.match(line)
        if link:
            out.append(("link", link.groups()))
            continue
        src = SOURCE_LINE.match(line)
        if src:
            out.append(("src", src.group(1)))
            continue
        img = IMAGE_LINE.match(line)
        if img:
            out.append(("img", img.group(1)))
            continue
        line = re.sub(r"\*\*|__|`", "", line)  # bold/code markers: a canvas line has one style
        line = re.sub(r"\s*\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]", lambda m: "".join(  # citations [3] or [3, 5] -> ³ ⁵
            " " * (i > 0) + n.strip().translate(SUPERSCRIPT) for i, n in enumerate(m[1].split(","))), line)
        if line.startswith("#"):
            out.append(("h", line.lstrip("#").strip()))
        elif re.match(r"^[-*•]\s+", line):
            out.append(("li", "•  " + re.sub(r"^[-*•]\s+", "", line)))
        else:
            out.append(("p", line))
    if lyrics.strip():
        out.append(("lyrics", lyrics.strip()))
    return out


def _wiki(query, **props):
    """The best-matching English Wikipedia article for query, as the API's page dict ({} if none)."""
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 1, "format": "json", **props})
    return next(iter(_json(url).get("query", {}).get("pages", {}).values()), {})


def picture(query):
    """(url, image) of the best-matching Wikipedia article's lead picture, or None. Free, no key, real photos."""
    api = "https://en.wikipedia.org/w/api.php?"
    props = {"prop": "pageimages", "piprop": "thumbnail", "pithumbsize": 640, "pilicense": "any", "format": "json"}
    for attempt in range(2):  # one retry: Wikipedia sometimes turns a burst away with 429
        try:
            # the exact article first (the router names it; redirects catch spellings), any licence (crests are non-free)
            pages = _json(api + urllib.parse.urlencode({"action": "query", "titles": query, "redirects": 1, **props}))
            thumb = next((p["thumbnail"]["source"] for p in pages.get("query", {}).get("pages", {}).values()
                          if "thumbnail" in p), None)
            if not thumb:  # else the best-ranked of the top 5 search matches that has a picture
                pages = _json(api + urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": query,
                                                            "gsrlimit": 5, **props})).get("query", {}).get("pages", {})
                words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2}
                # only a page whose title shares a word with the subject: no picture rather than a random one
                thumb = next((p["thumbnail"]["source"] for p in sorted(pages.values(), key=lambda p: p["index"])
                              if "thumbnail" in p and words & set(re.findall(r"\w+", p["title"].lower()))), None)
            return (thumb, Image.open(BytesIO(_get(thumb))).convert("RGBA")) if thumb else None  # RGBA: logos keep see-through
        except Exception as e:  # no picture is fine; the answer still shows
            print("picture failed:", query, e)
            time.sleep(0.5)
    return None


def search_link(query):
    return "Search: " + query, "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})


def source(query):
    """(Wikipedia (title, url) or None, Google search (title, url)): real pages to fact-check with."""
    try:
        page = _wiki(query, prop="info", inprop="url")
    except Exception as e:  # Wikipedia unreachable: the search link still works
        print("source lookup failed:", query, e)
        page = {}
    return (page["title"] + " · Wikipedia", page["fullurl"]) if page.get("fullurl") else None, search_link(query)


FETCH = {"img": picture, "src": source}


_logos, _prefetch = {}, ThreadPoolExecutor(8)  # url -> image: logos and headshots, kept for the whole run


def prefetch(panels):
    """Start loading the panels' logos and headshots now (while Gemini writes the answer); show() then finds them."""
    for u in {u for p in panels for rows in p["views"].values() for r in rows for u in (r["logo"], r.get("face")) if u}:
        if u not in _logos:
            _prefetch.submit(logo, u)


_lookups, _lookups_lock = {}, threading.Lock()  # ("img" | "src", query) -> future: started early by nabra.ask


def lookup(kind, query):
    """picture() or source() for query, sharing a lookup already started by prefetch_lookups; misses are not kept."""
    prefetch_lookups([(kind, query)])
    future = _lookups.get((kind, query))  # gone only if a parallel failed lookup just dropped it
    result = future.result() if future else FETCH[kind](query)
    if not result:
        _lookups.pop((kind, query), None)  # failed (often a Wikipedia 429): try again next time
    return result


def prefetch_lookups(pairs):
    """Start the picture and source lookups now, while Gemini is still writing the answer."""
    for kind, query in pairs:
        with _lookups_lock:
            if (kind, query) not in _lookups:
                _lookups[kind, query] = _prefetch.submit(FETCH[kind], query)


def logo(url):
    """(url, small RGBA team logo or None), remembered; ESPN's image combiner serves a 64 px copy, not the 500 px one."""
    if url in _logos:
        return url, _logos[url]
    try:
        src = (f"https://a.espncdn.com/combiner/i?img={urllib.parse.urlparse(url).path}&h=160&w=160"
               if "espncdn.com" in url else url)
        _logos[url] = Image.open(BytesIO(_get(src))).convert("RGBA")  # failures are not kept: retried next time
        return url, _logos[url]
    except Exception as e:  # a missing logo just leaves a gap
        print("logo failed:", url, e)
        return url, None


def show(question, text, panels=()):
    """Thread-safe: fetch pictures, sources and logos (all at once, off the UI thread), then hand the card to Tk.
    panels: league tables from live.gather, drawn as frosted rows with tabs."""
    urls = {u for p in panels for rows in p["views"].values() for r in rows for u in (r["logo"], r.get("face")) if u}
    parts = blocks(text)
    parts = [("scores", (v, *scores(v))) if k == "livescores" else (k, v) for k, v in parts]
    # the first rows' crests only, so the card opens in a moment; the rest arrive with the first refresh (30 s)
    urls |= {m[k] for kind, v in parts if kind == "scores" for m in v[1][:24] for k in ("home_logo", "away_logo") if m[k]}
    urls |= {v[2] for k, v in parts if k == "song" and v[2] != "https://"}  # the album cover
    urls |= {v[i] for k, v in parts if k == "match" for i in (1, 3) if v[i].startswith("https://") and len(v[i]) > 8}
    with ThreadPoolExecutor(16) as pool:  # parallel: one lookup after another took ~3 s
        jobs = [(k, pool.submit(lookup, k, v) if k in FETCH else v) for k, v in parts]
        logos = dict(pool.map(logo, urls))
    seen, items = set(), []
    for kind, value in jobs:
        value = value.result() if kind in FETCH else value
        if kind == "img":
            if value and value[0] not in seen:  # two queries often land on the same picture: show it once
                seen.add(value[0])
                items.append(("img", value[1]))
        elif kind in ("src", "link"):
            if kind == "link":
                link = tuple(value)
            else:
                wiki, search = value
                link = wiki if wiki and wiki[1] not in seen else search  # same article twice: search that topic instead
            if link[1] not in seen:
                seen.add(link[1])
                items.append(("link", link))
        elif kind == "song":
            title, artist, cover, play = value
            items.append(("song", (title, artist, logos.get(cover), play)))
        elif kind == "match":
            items.append(("match", (value[0], logos.get(value[1]), value[2], logos.get(value[3]), *value[4:])))
        else:
            items.append((kind, value))
    if panels:  # the tables go under the answer text, above the sources
        at = next((i for i, (k, _) in enumerate(items) if k == "link"), len(items))
        items.insert(at, ("panel", (list(panels), logos)))
    if question and (text or not panels) and not any(k in ("song", "match", "scores") for k, _ in parts):  # not for those
        items.append(("link", search_link(question)))
    _jobs.put(("final", question, items))


def open_stream(question, image=""):
    """Thread-safe: open the card now with just the question; stream_text() types the answer in, and the picture
    (an image query already started by prefetch_lookups) shows on top as soon as it has loaded."""
    _jobs.put(("open", question, image))


def stream_text(text):
    """Thread-safe: the answer so far, shown on the open card (show() then swaps in the finished card)."""
    _jobs.put(("text", text))


def end_stream():
    """Thread-safe: no answer is coming after all: close a card that opened for one."""
    _jobs.put(("end",))


def _glass(x, y):
    raw = ImageGrab.grab((x, y, x + W, y + H))
    bg = raw.filter(ImageFilter.GaussianBlur(26 * S))
    luma = sum(bg.convert("L").getdata()) / (W * H * 255)
    # the logo's colours, as in settings: frosted white fading into silver (top left to bottom right), for dark text
    bg = Image.blend(bg.convert("L").convert("RGB"), bg, 0.25)
    t = (np.linspace(0, 0.35, W)[None, :] + np.linspace(0, 0.65, H)[:, None]) ** 1.3
    top, bottom = np.array([251, 251, 252]), np.array([200, 202, 208])
    tint = Image.fromarray((top + (bottom - top) * t[..., None]).astype(np.uint8), "RGB")
    card = Image.blend(bg, tint, 0.86 - 0.08 * luma).convert("RGBA")
    veil = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    veil.putalpha(Image.linear_gradient("L").resize((W, H)).point(lambda v: 40 - v * 20 // 255))  # milky
    card = Image.alpha_composite(card, veil)
    # depth: light from above - a soft sheen over the top third, a lit top rim fading out, a faint darker bottom
    fade = Image.linear_gradient("L").resize((W, H))
    sheen = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    sheen.putalpha(fade.point(lambda v: max(0, 34 - v * 34 // 85)))
    rim = Image.new("L", (W, H))
    ImageDraw.Draw(rim).rounded_rectangle((1, 1, W - 2, H - 2), RADIUS, outline=255, width=max(2, int(1.5 * S)))
    edge = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    edge.putalpha(Image.composite(fade.point(lambda v: max(0, 110 - v * 110 // 150)), Image.new("L", (W, H)), rim))
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade.putalpha(fade.point(lambda v: max(0, (v - 170) * 25 // 85)))  # only a hint: the glass stays silver
    for layer in (sheen, shade, edge):
        card = Image.alpha_composite(card, layer)
    return card.convert("RGB"), raw


_CARD_MASK = None
_LOGO = None


def _card_assets():
    global _CARD_MASK, _LOGO
    if _CARD_MASK is None:
        _CARD_MASK = effects.rounded_mask(W, H, RADIUS)
    if _LOGO is None:
        _LOGO = Image.open(effects.LOGO_PATH).convert("RGBA")
    return _CARD_MASK, _LOGO


def _rail(length):
    """The orb's track: a hairline groove in the glass (a soft grey line with a white highlight beside it, so it
    shows on the white card), fading out at both ends."""
    w = max(4, int(4 * S))
    ends = np.minimum(1, np.minimum(np.arange(length), np.arange(length)[::-1]) / (0.12 * length))[:, None]
    alpha = np.zeros((length, w))
    alpha[:, w // 2 - 1] = 130  # the groove
    alpha[:, w // 2] = 230  # its lit edge, a px to the right
    rgb = np.zeros((length, w, 3))
    rgb[:, w // 2 - 1] = (128, 132, 140)
    rgb[:, w // 2] = 255
    return Image.fromarray(np.dstack([rgb, alpha * ends]).astype(np.uint8), "RGBA")


def _bead_art(size):
    """The scroll thumb, drawn once: a capsule of frosted white glass: lit across its width, a bright gloss streak near
    the top-left, a thin cool rim so it shows on the white card, a little see-through, and a soft shadow under it."""
    k, w = 4, max(6, int(6 * S))
    bw, bh = w * k, size * k
    W4, H4, pad = bw + 6 * k, bh + 6 * k, 3 * k
    shadow = Image.new("L", (W4, H4))
    ImageDraw.Draw(shadow).rounded_rectangle((pad, pad + 2 * k, pad + bw, pad + bh + 2 * k), bw // 2, fill=60)
    out = Image.new("RGBA", (W4, H4))
    out.putalpha(shadow.filter(ImageFilter.GaussianBlur(1.5 * k)))
    x, y = np.linspace(-1, 1, bw)[None, :], np.linspace(0, 1, bh)[:, None]
    light = np.sqrt(np.clip(1 - x * x, 0, 1)) * (1 - 0.12 * y)  # round across, a touch darker toward the bottom
    lo, hi = np.array([214, 217, 223]), np.array([255, 255, 255])  # cool frosted edge -> pure white crown
    rgb = lo + (hi - lo) * light[..., None]
    gloss = np.exp(-((x + 0.35) / 0.2) ** 2) * np.exp(-((y - 0.22) / 0.28) ** 2)  # the shine, upper left
    rgb = rgb + (255 - rgb) * (0.9 * gloss)[..., None]
    body = Image.new("L", (W4, H4))
    ImageDraw.Draw(body).rounded_rectangle((pad, pad, pad + bw - 1, pad + bh - 1), bw // 2, fill=150)  # frosted: the glass shows through
    rim = Image.new("L", (W4, H4))
    ImageDraw.Draw(rim).rounded_rectangle((pad, pad, pad + bw - 1, pad + bh - 1), bw // 2, outline=150, width=k)
    face = Image.new("RGB", (W4, H4))
    face.paste(Image.fromarray(rgb.astype(np.uint8)), (pad, pad))
    face = Image.composite(Image.new("RGB", (W4, H4), (160, 164, 172)), face, rim)
    out = Image.alpha_composite(out, Image.merge("RGBA", (*face.split(), body)))
    return out.resize((W4 // k, H4 // k), Image.LANCZOS)


_BEAD = None


def _bead(size):
    """The capsule at any length, cut from one drawing: its top cap, the middle stretched, its bottom cap (drawing
    it afresh took ~30 ms, too slow for a thumb that stretches every frame)."""
    global _BEAD
    if _BEAD is None:
        _BEAD = _bead_art(int(40 * S))
    w, h = _BEAD.size
    cap = min(w, h // 2)  # each cap about as tall as the capsule is wide (with its shadow)
    full = max(size + h - int(40 * S), 2 * cap)
    out = Image.new("RGBA", (w, full))
    out.paste(_BEAD.crop((0, 0, w, cap)), (0, 0))
    if full > 2 * cap:
        out.paste(_BEAD.crop((0, h // 2, w, h // 2 + 1)).resize((w, full - 2 * cap)), (0, cap))
    out.paste(_BEAD.crop((0, h - cap, w, h)), (0, full - cap))
    return out


def _fit(font, text, width):
    """text, trimmed with '…' until it fits width pixels in font."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


class Card:
    def __init__(self, root, question, items, reuse=None):
        """reuse: (glass, raw) of the card this one replaces in place (the streamed answer), so nothing is regrabbed."""
        x, y = (root.winfo_screenwidth() - W) // 2, (root.winfo_screenheight() - H) // 2
        glass, self.raw = reuse or _glass(x, y)
        self.reuse, self.stream_item = (glass, self.raw), None
        self.full, self.shown, self.typing = "", 0, False  # the streamed answer and how much of it is typed out
        self.photos = [ImageTk.PhotoImage(glass, master=root)]  # keep references: Tk drops images that are collected
        self.top = self._win = top = tk.Toplevel(root)
        top.overrideredirect(True)
        effects.see_through(top, top)
        top.attributes("-alpha", 0.0)  # hidden until its first frame is drawn: no grey or black flash
        top.attributes("-topmost", True)
        top.geometry(f"{W}x{H}+{x}+{y}")
        top.update_idletasks()  # Tk makes the real window only now; before this the handle is not the card
        hwnd = ctypes.windll.user32.GetParent(top.winfo_id())
        # rounded card (DWM rounding skips borderless popups); the window owns the region once set
        ctypes.windll.user32.SetWindowRgn(hwnd, ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, W + 1, H + 1, 2 * RADIUS, 2 * RADIUS), True)
        self.c = c = tk.Canvas(top, width=W, height=H, highlightthickness=0, bd=0, yscrollincrement=1)  # 1 px steps: _glide eases
        c.pack()
        # these stay put while the text scrolls under them: (item, x, y in the window)
        self.fixed = [(c.create_image(0, 0, image=self.photos[0], anchor="nw"), 0, 0)]
        self.lines, self.line_ys = [], []  # ayah lines, by their unscrolled y: only the ones in view are moved
        close = c.create_text(W - PAD, PAD, text="✕", fill=TEXT, font=("Segoe UI Variable Text", 13), anchor="ne")
        c.tag_bind(close, "<Button-1>", lambda e: self.close())
        y, width, sources, self.keep = PAD + 34 * S, W - 2 * PAD, False, False
        self.pills, self.icons, self.tabs, self.sliding = {}, {}, 0, False  # glass shapes, logos, tab tags, made as needed
        self.logos = _logos  # every logo fetched so far (a league panel brings its own)
        if question:
            y = self._text(question, y, (SEMI, 10), MUTED) + 14 * S
        for kind, value in items:
            if kind == "song":
                y = self._song(*value, y)
            elif kind == "match":
                y = self._match(*value, y)
            elif kind == "scores":
                self.scores_query, self.scores_y = value[0], y
                y = self.scores_end = self._scores(*value[1:])
                after = c.find_all()[-1]  # what follows moves when a refresh changes the list's height
                top.after(SCORES_REFRESH_MS, self._refresh_scores)
            elif kind == "arabic":  # in a Quran-friendly Arabic face: ayahs right-aligned, a title or the
                ayahs = "۝" in value  # Bismillah (no ayah sign) centred, as in a mushaf
                if ayahs:  # wrapped here, one item per line: Tk redraws a whole text item on every scroll frame,
                    # and a surah as one item took ~200 ms a frame to reshape
                    font = tkfont.Font(root=top, family="Sakkal Majalla", size=24)
                    line, lines = "", []
                    for word in value.replace(" ۝", " ۝").split(" "):  # each ayah sign stays with its ayah
                        trial = f"{line} {word}" if line else word
                        if line and font.measure(trial) > width:
                            lines.append(line)
                            trial = word
                        line = trial
                    for text in lines + [line]:
                        self.lines.append(c.create_text(W / 2, y, text=text, font=font, fill=TEXT, anchor="n",
                                                        tags=("line",)))
                        self.line_ys.append(y)
                        y += font.metrics("linespace")
                    y += 14 * S
                else:
                    item = c.create_text(W / 2, y, text=value, font=("Sakkal Majalla", 24), fill=TEXT, width=width,
                                         anchor="n", justify="center")
                    y = c.bbox(item)[3] + 14 * S
            elif kind == "lyrics":
                y = self._text("Lyrics", y, (SEMI, 10), MUTED) + 8 * S
                y = self._text(value, y, (FONT, 13), TEXT) + 14 * S
            elif kind == "img":
                img = value.copy()
                img.thumbnail((width, int(260 * S)))
                self.photos.append(ImageTk.PhotoImage(img, master=root))
                c.create_image(PAD, y + 6 * S, image=self.photos[-1], anchor="nw")
                y += img.height + 18 * S
            elif kind == "link":
                if not sources:  # one small heading above the first link
                    sources = True
                    y = self._text("Sources", y + 10 * S, (SEMI, 10), MUTED) + 8 * S
                title, url = value
                cited = title[:1] in SUPERSCRIPT_DIGITS  # a cited page starts with its number, as in the text
                item = c.create_text(PAD, y, text=title if cited else "↗  " + title, font=(FONT, 12, "underline"),
                                     fill=LINK, width=width, anchor="nw")
                c.tag_bind(item, "<Button-1>", lambda e, u=url: self._open(u))
                c.tag_bind(item, "<Enter>", lambda e: c.config(cursor="hand2"))
                c.tag_bind(item, "<Leave>", lambda e: c.config(cursor=""))
                y = c.bbox(item)[3] + 8 * S
            elif kind == "table":
                y = self._table(value, y + 4 * S) + 14 * S
            elif kind == "stream":  # the answer as it is written: one text block, updated by stream()
                self.stream_item = c.create_text(PAD, y, text="…", font=(FONT, 13), fill=MUTED, width=width, anchor="nw")
                y += 40 * S
            elif kind == "panel":
                (self.panels, self.logos), self.panel_y = value, y + 4 * S
                self.pick = [0, next(iter(self.panels[0]["views"]))]  # first view: Table, or Drivers for F1
                y = self.panel_end = self._panel()
                after = c.find_all()[-1]  # everything drawn from here on sits below the panel and moves with it
            else:
                font = {"h": (SERIF, 19), "li": (FONT, 13), "p": (FONT, 13)}[kind]
                y = self._text(value, y + (8 * S if kind == "h" else 0), font, TEXT) + (6 if kind == "li" else 12) * S
        if "after" in locals():
            for item in c.find_all():
                if item > after:
                    c.addtag_withtag("below", item)
        # text melts into the glass at the edges instead of being cut off (the top one also clears the ✕). Each fade
        # is only as strong as the content running under it (one of 9 levels per frame), so nothing is dimmed at rest
        self.fade_h, self.fade_levels, self.fade_items = {True: int(66 * S), False: int(48 * S)}, {}, {}

        def band(top_edge, h):
            strip = glass.crop((0, 0, W, h) if top_edge else (0, H - h, W, H)).convert("RGB")
            g = Image.linear_gradient("L").resize((W, h))  # 0 at the top of the strip, 255 at its bottom
            lo, hi = (0.35, 1.0) if top_edge else (0.0, 0.75)  # solid glass by the edge (and behind the ✕)
            ramp = g.point(lambda v, lo=lo, hi=hi: int(255 * (lambda x: x * x * (3 - 2 * x))(  # smoothstep ramp
                min(1.0, max(0.0, (v / 255 - lo) / (hi - lo))))))
            return strip, ImageChops.invert(ramp) if top_edge else ramp

        for top_edge, fh in self.fade_h.items():
            strip, ramp = band(top_edge, fh)
            self.fade_levels[top_edge] = [ImageTk.PhotoImage(Image.merge("RGBA", (*strip.split(), ramp.point(
                lambda v, k=k: v * k // 8))), master=root) for k in range(9)]
            item = c.create_image(0, 0 if top_edge else H, image=self.fade_levels[top_edge][0],
                                  anchor="nw" if top_edge else "sw", tags=("fade",))  # bottom bands grow upward
            self.fade_items[top_edge] = item
            self.fixed.append((item, 0, 0 if top_edge else H))
        # over: how far the content is pulled past an end (rubber band); stretch: the capsule lengthening with speed
        self.over, self.stretch, self.rail_art, self.beads = 0.0, 0.0, None, {}
        self.rail = c.create_image(W - int(14 * S), 0, anchor="n", state="hidden", tags=("fade",))
        self.thumb = c.create_image(W - int(14 * S), 0, anchor="n", state="hidden", tags=("fade",))
        self.fixed.append((close, W - PAD, PAD))
        self.close_item, self.bottom = close, y + PAD
        c.tag_raise("fade")
        c.tag_raise(close)
        c.configure(scrollregion=(0, 0, W, max(H, self.bottom)))
        self.target, self.offset, self.gliding = 0, 0, False  # scrolled px: content moves, the glass never does
        self.pos = 0.0  # the exact eased scroll position (offset is the whole pixels the content has moved)
        self._edges()
        top.bind("<MouseWheel>", lambda e: self._scroll(-e.delta / 120 * 2))  # precision touchpads send small deltas
        for key, n in (("<Down>", 1), ("<Up>", -1), ("<Next>", 10), ("<Prior>", -10)):
            top.bind(key, lambda e, n=n: self._scroll(n))
        top.bind("<Escape>", lambda e: self.close())
        top.focus_force()  # takes focus so the wheel and Esc reach it
        self.bloom = None
        if not reuse:  # a streamed answer swapping to its full card is already open: no second entrance
            self._bloom(glass)
        else:
            top.attributes("-alpha", 1.0)
        top.after(300, lambda: top.bind("<FocusOut>", lambda e: self.keep or self.close()))  # click anywhere else closes it

    def _bloom(self, glass, duration=0.7):
        """Entrance, the close in reverse: the orb fades in turning, then blooms open, a ring of light widening
        from it over frosted glass, and the frost clears off the answer. A see-through layer over the real card:
        KEY pixels outside the ring show the desktop, the frost inside thins until the text shows through."""
        c, top = self.c, self.top
        effects.see_through(top, c)
        logo = _card_assets()[1]
        orb, cx, cy, reach = int(72 * S), W // 2, H // 2, math.hypot(W, H) / 2 + 4
        logo = logo.resize((orb * 2, orb * 2), Image.LANCZOS)
        key, frost = Image.new("RGBA", (W, H), effects.KEY + (255,)), glass.convert("RGB")
        ease = lambda x: (lambda e: e * e * e * (e * (6 * e - 15) + 10))(min(max(x, 0.0), 1.0))  # smootherstep
        self.bloom, t0 = c.create_image(0, 0, anchor="nw"), time.perf_counter()
        effects.fine_timer(True)

        def frame():
            t = (time.perf_counter() - t0) / duration
            if not self.top or t >= 1:
                c.delete(self.bloom)
                self.bloom = None
                return effects.fine_timer(False)
            r = reach * ease((t - 0.12) / 0.6)
            hole = Image.new("L", (W, H))
            ImageDraw.Draw(hole).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
            veil = frost.copy()
            veil.putalpha(int(255 * (1 - ease((t - 0.42) / 0.5))))  # the frost lifts off the text
            out = Image.composite(veil, key, hole)
            if 0 < r < reach:  # the ring of light on the bloom's edge, dimming as it widens
                ImageDraw.Draw(out).ellipse((cx - r, cy - r, cx + r, cy + r), width=max(2, int(2.5 * S)),
                                            outline=(255, 255, 255, int(230 * (1 - r / reach) ** 0.7)))
            # the orb grows in at full strength (a faint one would blend with the see-through key into a dark smudge)
            # and only fades once the glass is behind it
            shown = 1 - ease((t - 0.3) / 0.2)
            if shown > 0.01:
                d = max(2, int(orb * (0.25 + 0.95 * ease(t / 0.4))))
                o = logo.rotate(-140 * (1 - t), Image.BICUBIC).resize((d, d), Image.BILINEAR)
                o.putalpha(o.getchannel("A").point(lambda v: int(v * shown)))
                out.alpha_composite(o, (cx - d // 2, cy - d // 2))
            self.bloom_photo = ImageTk.PhotoImage(out, master=top)
            c.itemconfigure(self.bloom, image=self.bloom_photo)
            c.coords(self.bloom, 0, c.canvasy(0))  # stays over the view, even if it is scrolled already
            c.tag_raise(self.bloom)
            if top.attributes("-alpha") < 1:  # the first frame: paint it, then show the window
                top.update_idletasks()
                top.attributes("-alpha", 1.0)
            top.after(1, frame)
        frame()

    def _text(self, text, y, font, fill, tags=()):
        item = self.c.create_text(PAD, y, text=text, font=font, fill=fill, width=W - 2 * PAD, anchor="nw", tags=tags)
        return self.c.bbox(item)[3]

    def _scores(self, matches, matched):
        """Today's games as frosted rows (live first): competition and minute on top, crests, names and score in
        the middle, possession and shots under live and finished games. Tagged 'scores' so a refresh can redraw it."""
        c, tags, y, room = self.c, ("scores",), self.scores_y, W - 2 * PAD
        if not matched:
            y = self._text(f"No games for {self.scores_query} today. Here is everything on today:", y, (FONT, 11),
                           MUTED, tags) + 10 * S
        live_now = sum(m["state"] == "in" for m in matches)
        games = f"{len(matches)} game{'s' * (len(matches) != 1)} today"
        y = self._text(f"{live_now} live now  ·  {games}  ·  updates every 30 s", y, (SEMI, 10),
                       MUTED, tags) + 10 * S
        name_font = tkfont.Font(root=self.top, family=SEMI, size=11)
        for m in matches:
            h = int((76 if m["stats"] else 58) * S)
            c.create_image(PAD, y, image=self._glass_pill(room, h, 18 if m["state"] != "in" else 30, int(16 * S),
                                                          shadow=False), anchor="nw", tags=tags)
            c.create_text(PAD + 14 * S, y + 11 * S, text=_fit(name_font, m["comp"], room * 0.62), font=(FONT, 9),
                          fill=MUTED, anchor="w", tags=tags)
            live = m["state"] == "in"
            c.create_text(PAD + room - 14 * S, y + 11 * S, text=("●  " if live else "") + m["status"],
                          font=(SEMI if live else FONT, 9), fill=TEXT if live else MUTED, anchor="e", tags=tags)
            mid, half = y + 33 * S, room / 2 - 50 * S
            for name, url, left in ((m["home"], m["home_logo"], True), (m["away"], m["away_logo"], False)):
                icon = self._icon(url, int(22 * S))
                edge = PAD + 14 * S if left else PAD + room - 14 * S
                if icon:
                    c.create_image(edge, mid, image=icon, anchor="w" if left else "e", tags=tags)
                tx = edge + (30 * S if left else -30 * S)
                c.create_text(tx, mid, text=_fit(name_font, name, half - 30 * S), font=name_font, fill=TEXT,
                              anchor="w" if left else "e", tags=tags)
            c.create_text(W / 2, mid, text=" – ".join(m["score"]) if m["score"] else "vs", font=(SEMI, 15 if m["score"] else 11),
                          fill=TEXT if m["score"] else MUTED, tags=tags)
            if m["stats"]:
                c.create_text(W / 2, y + 58 * S, text=m["stats"], font=(FONT, 9), fill=MUTED, tags=tags)
            y += h + int(8 * S)
        return y + 8 * S

    def _refresh_scores(self):
        """Every 30 s while the card is open: fetch the scores again (off the UI thread) and redraw the list."""
        if not self.top:
            return

        def fetch():
            try:
                found = scores(self.scores_query)
                urls = {m[k] for m in found[0] for k in ("home_logo", "away_logo") if m[k] and m[k] not in _logos}
                with ThreadPoolExecutor(16) as pool:
                    list(pool.map(logo, urls))
            except Exception as e:  # keep showing the last scores; try again next time
                print("scores refresh failed:", e)
                found = None
            box.append(found)  # handed back: only the Tk thread may touch the window

        def wait():
            if self.top:
                self._redraw_scores(box[0]) if box else self.top.after(150, wait)
        box = []
        threading.Thread(target=fetch, daemon=True).start()
        wait()

    def _redraw_scores(self, found):
        if not self.top:
            return
        if found:
            old = self.scores_end
            self.c.delete("scores")
            self.scores_end = self._scores(*found)
            self.c.move("scores", 0, -self.offset)  # drawn at its unscrolled place: follow the scroll
            self.c.move("below", 0, self.scores_end - old)
            self.bottom += self.scores_end - old
            self.c.tag_raise("fade")
            self.c.tag_raise(self.close_item)
            self._scroll(0)  # still inside the new height
            self._edges()
        self.top.after(SCORES_REFRESH_MS, self._refresh_scores)

    def _match(self, home, home_logo, away, away_logo, competition, day, time, y):
        """Next game: the two club crests with VS between them, names under them, then competition, day and
        kick-off, all centred."""
        c, side, y = self.c, int(110 * S), y + 16 * S
        names_y, bottoms = y + side + 12 * S, []
        for name, crest, cx in ((home, home_logo, W * 0.27), (away, away_logo, W * 0.73)):
            if crest:
                fit = crest.copy()
                fit.thumbnail((side, side), Image.LANCZOS)  # crests keep their shape
                self.photos.append(ImageTk.PhotoImage(fit, master=self.top))
                c.create_image(cx, y + side / 2, image=self.photos[-1])
            item = c.create_text(cx, names_y, text=name, font=(SEMI, 14), fill=TEXT,
                                 width=int(W * 0.4), justify="center", anchor="n")
            bottoms.append(c.bbox(item)[3])  # a long name wraps onto two lines
        c.create_text(W / 2, y + side / 2, text="VS", font=(SEMI, 22), fill=MUTED)
        y = max(bottoms) + 28 * S
        for text, font, fill in ((competition, (SEMI, 14), TEXT), (day, (FONT, 13), MUTED),
                                 (time, (SEMI, 22), TEXT)):
            if text:
                item = c.create_text(W / 2, y, text=text, font=font, fill=fill, width=W - 2 * PAD, justify="center",
                                     anchor="n")
                y = c.bbox(item)[3] + 8 * S
        return y + 12 * S

    def _song(self, title, artist, cover, play, y):
        """Album cover (rounded) with the title, artist and a glass Play button beside it; a video's wide thumbnail
        goes across the card instead, with the rest under it."""
        c, side, x = self.c, int(150 * S), PAD
        wide = cover is not None and cover.width > cover.height * 1.2
        if cover:
            aw, ah = (W - 2 * PAD, (W - 2 * PAD) * 9 // 16) if wide else (side, side)
            if wide:  # filled to 16:9: cuts off the black bars YouTube puts on some thumbnails
                art = ImageOps.fit(cover.convert("RGBA"), (aw, ah), Image.LANCZOS)
            else:
                art = Image.new("RGBA", (side, side))  # fitted, not stretched: wide or tall images keep their shape
                fit = cover.convert("RGBA")
                fit.thumbnail((side, side), Image.LANCZOS)
                art.paste(fit, ((side - fit.width) // 2, (side - fit.height) // 2))
            mask = Image.new("L", (aw * 3, ah * 3))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, aw * 3 - 1, ah * 3 - 1), int(18 * S) * 3, fill=255)
            art.putalpha(ImageChops.multiply(art.getchannel("A"), mask.resize((aw, ah), Image.LANCZOS)))  # keep see-through logos
            self.photos.append(ImageTk.PhotoImage(art, master=self.top))
            c.create_image(PAD, y, image=self.photos[-1], anchor="nw")
            if wide:
                y, side = y + ah + int(10 * S), 0
            else:
                x = PAD + side + int(16 * S)
        width = W - PAD - x
        item = c.create_text(x, y + 6 * S, text=title, font=(SERIF, 18), fill=TEXT, width=width, anchor="nw")
        top = c.bbox(item)[3] + 4 * S
        if artist.strip():
            item = c.create_text(x, top, text=artist, font=(FONT, 12), fill=MUTED, width=width, anchor="nw")
            top = c.bbox(item)[3] + 14 * S
        h, bx = int(36 * S), x
        for i, url in enumerate(play.split()):
            label = "▶  Play on YouTube" if "youtube.com" in url else "▶  Listen live"  # Al Jazeera
            bw = min(width, tkfont.Font(root=self.top, family=SEMI, size=10).measure(label) + int(32 * S))
            if bx > x and bx + bw > W - PAD:  # no room beside the last one: next row
                bx, top = x, top + h + 10 * S
            button = (f"play{i}",)
            c.create_image(bx, top, image=self._glass_pill(bw, h, 78, h // 2), anchor="nw", tags=button)
            c.create_text(bx + bw / 2, top + h / 2, text=label, font=(SEMI, 10), fill=TEXT, tags=button)
            c.tag_bind(button, "<Button-1>", lambda e, u=url: self._open(u))
            c.tag_bind(button, "<Enter>", lambda e: c.config(cursor="hand2"))
            c.tag_bind(button, "<Leave>", lambda e: c.config(cursor=""))
            bx += bw + 10 * S
        return max(y + (side if cover else 0), top + h) + 20 * S

    def _table(self, rows, y):
        """Markdown table as frosted rows like the league panels: muted header, one glass row per line, numbers
        right-aligned, the widest column trimmed with '…' so the table always fits the card."""
        head = tkfont.Font(root=self.top, family=SEMI, size=10)
        body = tkfont.Font(root=self.top, family=SEMI, size=11)
        n, gap, inset = max(map(len, rows)), int(16 * S), int(14 * S)
        rows = [r + [""] * (n - len(r)) for r in rows]
        widths = [max((head if j == 0 else body).measure(r[i]) for j, r in enumerate(rows)) for i in range(n)]
        wide = widths.index(max(widths))
        room = W - 2 * PAD - 2 * inset - gap * (n - 1)
        widths[wide] = max(int(50 * S), min(widths[wide], room - sum(widths) + widths[wide]))
        number = re.compile(r"[+\-−]?[\d.:,%°]+\w{0,2}")  # points, GD, times, temperatures
        h = body.metrics("linespace") + int(16 * S)
        for j, row in enumerate(rows):
            if j:
                self.c.create_image(PAD, y, image=self._glass_pill(W - 2 * PAD, h, 46, int(14 * S)), anchor="nw")
            mid, x = (y + head.metrics("linespace") / 2) if j == 0 else y + h / 2, PAD + inset
            for i, cell in enumerate(row):
                font = head if j == 0 else body
                cell = _fit(font, cell, widths[i])
                right = number.fullmatch(cell) or (j == 0 and all(number.fullmatch(r[i] or "0") for r in rows[1:]))
                if i == n - 1:  # last column hugs the row's right edge, like the points in the league panels
                    x, right = W - PAD - inset - widths[i], True
                self.c.create_text(x + widths[i] if right else x, mid, text=cell, font=font,
                                   fill=MUTED if j == 0 else TEXT, anchor="e" if right else "w")
                x += widths[i] + gap
            y += (head.metrics("linespace") + int(8 * S)) if j == 0 else h + int(6 * S)
        return y

    def _glass_pill(self, w, h, alpha, radius, shadow=True):
        """A raised frosted shape: soft drop shadow, white fill brighter at the top, and a rim lit from above
        (bright top edge fading to a faint bottom one). Drawn 3x and shrunk (anti-aliased); the shadow hangs
        a few px below h. Tk blends the alpha onto what is under it, so the blurred background shows through."""
        key = (w, h, alpha, radius, shadow)
        alpha = min(255, 90 + alpha * 2)  # on the white glass a frosted shape needs more body to show
        if key not in self.pills:
            k, drop = 3, int(5 * S) if shadow else 0
            size, box = (w * k, (h + drop) * k), (0, 0, w * k - 1, h * k - 1)
            mask = Image.new("L", size)
            ImageDraw.Draw(mask).rounded_rectangle(box, radius * k, fill=255)
            out = Image.new("RGBA", size)
            if shadow:
                out.putalpha(mask.transform(size, Image.AFFINE, (1, 0, 0, 0, 1, -2 * S * k)).filter(
                    ImageFilter.GaussianBlur(3 * S * k)).point(lambda v: v * 70 // 255))
            ramp = lambda top, bottom: Image.linear_gradient("L").resize(size).point(lambda v: top + (bottom - top) * v // 255)
            fill = Image.new("RGBA", size, (255, 255, 255, 0))
            fill.putalpha(Image.composite(ramp(min(255, alpha + 30), max(0, alpha - 12)), Image.new("L", size), mask))
            rim = Image.new("L", size)
            ImageDraw.Draw(rim).rounded_rectangle(box, radius * k, outline=255, width=k + 1)
            edge = Image.new("RGBA", size, (255, 255, 255, 0))
            edge.putalpha(Image.composite(ramp(min(255, alpha + 150), alpha // 2), Image.new("L", size), rim))
            out = Image.alpha_composite(Image.alpha_composite(out, fill), edge)
            self.pills[key] = ImageTk.PhotoImage(out.resize((w, h + drop), Image.LANCZOS), master=self.top)
        return self.pills[key]

    def _tabs(self, labels, chosen, pick, y):
        """Segmented glass bar: one long frosted capsule across the card, the chosen label a bright raised pill
        inside it with dark text. Labels that do not fit go into a second capsule below."""
        font, h, inset, room = (SEMI, 10), int(36 * S), int(4 * S), W - 2 * PAD
        measure = tkfont.Font(root=self.top, family=font[0], size=font[1]).measure
        lines, line = [], []
        for label in labels:  # greedy: as many labels per capsule as fit with some breathing room each
            if line and sum(measure(l) + int(22 * S) for l in line + [label]) > room - 2 * inset:
                lines.append(line)
                line = []
            line.append(label)
        lines.append(line)
        for line in lines:
            self.c.create_image(PAD, y, image=self._glass_pill(room, h, 26, h // 2), anchor="nw", tags=("panel",))
            extra = (room - 2 * inset - sum(map(measure, line))) / len(line)  # spare width shared evenly
            segs, x = {}, PAD + inset
            for label in line:
                segs[label] = (x, int(measure(label) + extra))
                x += segs[label][1]
            # the chosen pill sits under the labels so it can slide behind them; brighter frost, not white
            pill = self.c.create_image(*segs[chosen][:1], y + inset, image=self._sel_pill(segs[chosen][1]), anchor="nw",
                                       tags=("panel",)) if chosen in segs else None
            for label, (x, w) in segs.items():
                tag = f"tab{self.tabs}"
                self.tabs += 1
                # fully clear image: Tk hit-tests images by box, so the whole segment is clickable
                self.c.create_image(x, y, image=self._clear(w, h), anchor="nw", tags=("panel", tag))
                self.c.create_text(x + w / 2, y + h / 2, text=label, font=font, fill="#16161a" if label == chosen else MUTED,
                                   tags=("panel", tag))
                self.c.tag_bind(tag, "<Button-1>", lambda e, l=label, p=pill, s=segs: self._slide(p, s, l, pick))
                self.c.tag_bind(tag, "<Enter>", lambda e: self.c.config(cursor="hand2"))
                self.c.tag_bind(tag, "<Leave>", lambda e: self.c.config(cursor=""))
            y += h + int(8 * S)
        return y + int(4 * S)

    def _clear(self, w, h):
        """Fully see-through image: Tk hit-tests images by their box, so it makes a whole segment clickable."""
        if (w, h) not in self.pills:
            self.pills[w, h] = ImageTk.PhotoImage(Image.new("RGBA", (w, h)), master=self.top)
        return self.pills[w, h]

    def _sel_pill(self, w):
        h = int(36 * S) - 2 * int(4 * S)
        return self._glass_pill(max(h, w), h, 225, h // 2)  # white, like the settings toggles

    def _slide(self, pill, segs, label, pick, frames=8):
        """Apple-style switch: the chosen pill glides (ease-out) to the clicked segment, then the table changes."""
        if self.sliding or pill is None or self.c.coords(pill)[0] == segs[label][0]:
            return pick(label) if pill is None and not self.sliding else None  # other capsule line: no slide, just switch
        self.sliding = True
        x0, y = self.c.coords(pill)
        w0 = next(w for x, w in segs.values() if x == x0)
        x1, w1 = segs[label]

        def step(i):
            if not self.top:
                return
            t = 1 - (1 - i / frames) ** 3  # ease-out cubic: fast start, soft landing
            self.c.coords(pill, x0 + (x1 - x0) * t, y)
            self.c.itemconfig(pill, image=self._sel_pill(int(w0 + (w1 - w0) * t) // 2 * 2))  # even widths: fewer images
            if i < frames:
                self.top.after(16, step, i + 1)
            else:
                self.sliding = False
                pick(label)
        step(1)

    def _panel(self):
        """League table / top scorers / assists as frosted rows, with league and view tabs on top. Tagged 'panel'."""
        c, tags = self.c, ("panel",)
        panel = self.panels[self.pick[0]]
        rows = panel["views"][self.pick[1]]
        y = self._text(panel["title"], self.panel_y, (SERIF, 18), TEXT, tags) + 10 * S
        if len(self.panels) > 1:
            y = self._tabs([p["short"] for p in self.panels], panel["short"], self._pick_league, y)
        if len(panel["views"]) > 1:
            y = self._tabs(list(panel["views"]), self.pick[1], self._pick_view, y)
        body = tkfont.Font(root=self.top, family=SEMI, size=11)
        right, slot = W - PAD - int(14 * S), int(40 * S)
        ncols = len(rows[0]["cols"]) if rows else 0
        col_x = [right - int(48 * S) - (ncols - 1 - i) * slot for i in range(ncols)]
        for (label, _), x in zip(rows[0]["cols"] + [rows[0]["main"]] if rows else [], col_x + [right]):
            c.create_text(x, y, text=label, font=(SEMI, 9), fill=MUTED, anchor="ne", tags=tags)
        y += 20 * S
        h, has_logo, has_face = int(40 * S), any(r["logo"] for r in rows), any(r.get("face") for r in rows)
        name_x = PAD + int((78 if has_face else 70 if has_logo else 44) * S)
        name_w = (col_x[0] if col_x else right - int(48 * S)) - name_x - int(10 * S)
        for i, r in enumerate(rows):
            mid = y + h / 2
            c.create_image(PAD, y, image=self._glass_pill(W - 2 * PAD, h, 46, int(14 * S)), anchor="nw", tags=tags)
            rank_color = (("#2f6fb5" if i < 4 else "#c0443a" if i >= len(rows) - 3 else MUTED)
                          if self.pick[1] == "Table" else MUTED)  # table: Champions League places blue, relegation red
            c.create_text(PAD + int(30 * S), mid, text=r["rank"], font=(SEMI, 11),
                          fill=rank_color, anchor="e", tags=tags)
            if has_face:  # players and drivers: round headshot with a small team badge on its corner
                face, badge = self._face(r.get("face")), self._icon(r["logo"], int(14 * S))
                if face:
                    c.create_image(PAD + int(38 * S), mid, image=face, anchor="w", tags=tags)
                if badge:
                    c.create_image(PAD + int(70 * S), mid + int(15 * S), image=badge, anchor="se", tags=tags)
            elif self.logos.get(r["logo"]):
                c.create_image(PAD + int(38 * S), mid, image=self._icon(r["logo"], int(24 * S)), anchor="w", tags=tags)
            name_y = mid - 8 * S if r["sub"] else mid
            c.create_text(name_x, name_y, text=_fit(body, r["name"], name_w), font=body, fill=TEXT, anchor="w", tags=tags)
            if r["sub"]:
                c.create_text(name_x, mid + 9 * S, text=r["sub"], font=(FONT, 9), fill=MUTED,
                              anchor="w", tags=tags)
            for (_, value), x in zip(r["cols"], col_x):
                c.create_text(x, mid, text=value, font=(FONT, 11), fill=MUTED, anchor="e", tags=tags)
            c.create_text(right, mid, text=r["main"][1], font=(SEMI, 13), fill=TEXT,
                          anchor="e", tags=tags)
            y += h + int(6 * S)
        return y + 8 * S

    def _icon(self, url, size):
        """Team logo fitted into size x size, shape kept (tall or wide crests are not stretched)."""
        if (url, size) not in self.icons and self.logos.get(url):
            fit = self.logos[url].copy()
            fit.thumbnail((size, size), Image.LANCZOS)
            self.icons[url, size] = ImageTk.PhotoImage(fit, master=self.top)
        return self.icons.get((url, size))

    def _face(self, url):
        """Headshot cut to a circle: the top square of the photo (where the face is), anti-aliased edge."""
        if url not in self.icons and self.logos.get(url):
            img, d = self.logos[url], int(30 * S)
            side = min(img.size)
            img = img.crop(((img.width - side) // 2, 0, (img.width + side) // 2, side)).resize((d, d), Image.LANCZOS)
            mask = Image.new("L", (d * 3, d * 3))
            ImageDraw.Draw(mask).ellipse((0, 0, d * 3 - 1, d * 3 - 1), fill=255)
            img.putalpha(mask.resize((d, d), Image.LANCZOS))
            self.icons[url] = ImageTk.PhotoImage(img, master=self.top)
        return self.icons.get(url)

    def _redraw_panel(self):
        old = self.panel_end
        self.c.delete("panel")
        self.panel_end = self._panel()
        self.c.move("panel", 0, -self.offset)  # drawn at its unscrolled place: follow the scroll
        self.c.move("below", 0, self.panel_end - old)  # sources slide up or down with the new table's height
        self.bottom += self.panel_end - old
        self.c.configure(scrollregion=(0, 0, W, max(H, self.bottom)))
        self.c.tag_raise("fade")
        self.c.tag_raise(self.close_item)
        self._scroll(0)  # still inside the new height
        self._edges()

    def _pick_league(self, short):
        self.pick[0] = next(i for i, p in enumerate(self.panels) if p["short"] == short)
        if self.pick[1] not in self.panels[self.pick[0]]["views"]:
            self.pick[1] = next(iter(self.panels[self.pick[0]]["views"]))  # e.g. Syria has no scorer stats
        self._redraw_panel()

    def _pick_view(self, view):
        self.pick[1] = view
        self._redraw_panel()

    def stream(self, text):
        """Show the answer so far: headings, paragraphs and bullets as plain lines (tables, pictures and sources
        arrive with the finished card a moment later)."""
        self.full = "\n\n".join(v for k, v in blocks(text) if k in ("h", "p", "li"))
        if not self.typing:
            self.typing = True
            effects.fine_timer(True)
            self._type()

    def stream_picture(self, query):
        """Put the picture above the streamed text as soon as its lookup (started by nabra.ask) is done."""
        future = _lookups.get(("img", query))
        if not self.top or not future:
            return
        if not future.done():
            self.top.after(80, self.stream_picture, query)
            return
        found = future.result()
        if not found:
            return
        img = found[1].copy()
        img.thumbnail((W - 2 * PAD, int(260 * S)))  # sized as the finished card draws it, so the swap does not jump
        self.photos.append(ImageTk.PhotoImage(img, master=self.top))
        x, y = self.c.coords(self.stream_item)
        self.c.create_image(x, y + 6 * S, image=self.photos[-1], anchor="nw")
        self.c.move(self.stream_item, 0, img.height + 18 * S)
        self.bottom += img.height + 18 * S
        self.c.configure(scrollregion=(0, 0, W, max(H, self.bottom)))
        self.c.tag_raise("fade")
        self.c.tag_raise(self.close_item)
        self._edges()

    def _type(self):
        """Reveal the streamed text a few letters per frame (~60 fps) instead of in jumps; the bigger the backlog,
        the faster it goes, so it never falls far behind Gemini."""
        if not self.top:
            effects.fine_timer(False)
            return
        backlog = len(self.full) - self.shown
        if backlog <= 0:
            self.typing = False
            effects.fine_timer(False)
            return
        self.shown += min(backlog, max(5, backlog // 6))
        self.c.itemconfigure(self.stream_item, text=self.full[:self.shown], fill=TEXT)
        self.bottom = self.c.bbox(self.stream_item)[3] + self.offset + PAD
        self.c.configure(scrollregion=(0, 0, W, max(H, self.bottom)))
        self._edges()
        self.top.after(16, self._type)

    def _scroll(self, units):
        """Move the target by units of 24 px, then glide there (eased by time, ~60+ fps) instead of jumping. Past an
        end the capsule squashes a little, like a rubber band, and springs back."""
        room, raw = max(0, self.bottom - H), self.target + units * 24 * S
        self.target = min(max(raw, 0), room)
        if raw != self.target:  # pushing past an end: give, but less the further it goes
            self.over = max(-40 * S, min(40 * S, self.over + (raw - self.target) * 0.35))
        if not self.gliding and (abs(self.target - self.pos) >= 0.5 or abs(self.over) >= 0.5):
            self.gliding, self.glide_t = True, time.perf_counter()
            effects.fine_timer(True)
            self._glide()

    def _glide(self):
        if not self.top:
            self.gliding = False
            return effects.fine_timer(False)
        now = time.perf_counter()
        dt, self.glide_t = min(now - self.glide_t, 0.05), now
        ease = lambda cur, goal, rate: cur + (goal - cur) * (1 - math.exp(-dt * rate))  # same feel at any frame rate
        self.pos = self.target if abs(self.target - self.pos) < 0.5 else ease(self.pos, self.target, 16)
        self.over = 0.0 if abs(self.over) < 0.5 else ease(self.over, 0.0, 9)  # the spring back
        step = round(self.pos) - self.offset  # the content stops dead at an end: only the capsule gives (moving it shook the card)
        if step:
            # move the content items, not the view: scrolling the view makes Windows shift the whole picture, glass
            # too, before the glass is put back, so the text seemed to sink into the card
            self.c.move("!line", 0, -step)
            for item, x, y in self.fixed:
                self.c.coords(item, x, y)
            self.offset += step
            # Tk lays a text item out again whenever it moves, which for a whole surah of Arabic took ~90 ms a frame:
            # so only the lines in view now or a frame ago are moved; the rest wait, out of sight, until they come in
            reach = 120 * S
            for i in range(bisect.bisect_left(self.line_ys, min(self.offset, self.offset - step) - reach),
                           bisect.bisect_right(self.line_ys, max(self.offset, self.offset - step) + H + reach)):
                self.c.coords(self.lines[i], W / 2, self.line_ys[i] - self.offset)
        speed = min(1.0, abs(step) / max(dt, 1e-3) / 1800)
        self.stretch = 0.0 if speed == 0 and self.stretch < 0.02 else ease(self.stretch, speed, 14 if speed > self.stretch else 6)
        self._edges()
        if self.pos == self.target and not self.over and not self.stretch:
            self.gliding = False
            return effects.fine_timer(False)
        self.top.after(4, self._glide)

    def _edges(self):
        """Fade strength from how far the content runs under each edge, and the glass capsule in its groove: longer
        while scrolling fast, squashed against the end while the content is pulled past it."""
        room = max(0, self.bottom - H)
        for top_edge, item in self.fade_items.items():
            under = self.offset if top_edge else room - self.offset
            self.c.itemconfigure(item, image=self.fade_levels[top_edge][min(8, max(0, round(8 * under / self.fade_h[top_edge])))])
        if not room:
            for item in (self.rail, self.thumb):
                self.c.itemconfigure(item, state="hidden")
            return
        top, track, x = int(26 * S), H - 2 * int(26 * S), W - int(14 * S)
        if not self.rail_art:
            self.rail_art = ImageTk.PhotoImage(_rail(track), master=self.top)
        size = int(26 * S * (1 + 0.6 * self.stretch) - min(12 * S, abs(self.over) * 0.5))
        if size not in self.beads:
            self.beads[size] = ImageTk.PhotoImage(_bead(size), master=self.top)
        y = top + (track - size) * min(max(self.offset / room, 0.0), 1.0)
        self.c.itemconfigure(self.rail, image=self.rail_art, state="normal")
        self.c.coords(self.rail, x, top)
        self.c.itemconfigure(self.thumb, image=self.beads[size], state="normal")
        self.c.coords(self.thumb, x, y)

    def _open(self, url):
        self.keep = True  # the browser takes focus: stay open so more sources can be checked (Esc or ✕ closes)
        webbrowser.open(url)

    def close(self, animate=True):
        if not animate:  # a new card is coming: its glass is grabbed from the screen, so this one must be gone now
            self.top = None
            if self._win and self._win.winfo_exists():
                self._win.destroy()
            return
        if not self.top:
            return
        top, self.top = self.top, None  # None at once: scrolling and second clicks stop here
        mask, logo = _card_assets()
        effects.animate_close(top, self.c, self.fixed[0][0], mask, logo, RADIUS, S,
                              on_photo=lambda p: self.photos.__setitem__(0, p))


def _ui():
    root = tk.Tk()
    root.withdraw()
    card, held = None, []  # held: the finished card, waiting for the streamed words to finish typing out

    def poll():
        nonlocal card
        while held or not _jobs.empty():
            job = held.pop() if held else _jobs.get()
            streaming = bool(card and card.stream_item)
            if job[0] == "text":
                if streaming and card.top:
                    card.stream(job[1])
                continue
            if job[0] == "end":
                if streaming and card.top:
                    card.close()
                continue
            if job[0] == "final" and streaming:
                if not card.top:  # the streamed card was closed by the user: don't pop the answer back up
                    card = None
                    continue
                if card.typing:
                    held.append(job)
                    break
                new = Card(root, *job[1:], reuse=card.reuse)  # same glass, drawn over the old one: no flash
                card.close(animate=False)
                card = new
                continue
            if card:
                card.close(animate=False)
            card = Card(root, job[1], [("stream", "")]) if job[0] == "open" else Card(root, *job[1:])
            if job[0] == "open" and job[2]:
                card.stream_picture(job[2])
        root.after(16 if card and card.stream_item else 40, poll)
    poll()
    root.mainloop()


threading.Thread(target=_ui, daemon=True).start()  # Tk lives on its own thread; the pill owns the main one
