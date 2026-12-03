"""Shared visual effects for frosted-glass windows (settings.py and answer.py)."""
import ctypes, os, time
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab, ImageTk

LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png")


def rounded_mask(w, h, radius):
    """Anti-aliased rounded-rectangle alpha mask (w x h), drawn at 4x and downsampled."""
    k = 4
    big = (w * k, h * k)
    mask = Image.new("L", big)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), int(radius * k), fill=255)
    return mask.resize((w, h), Image.LANCZOS)


KEY = (1, 2, 3)  # a colour the glass never uses: pixels in it are see-through (the real desktop shows)
KEY_HEX = "#010203"
_winmm = ctypes.windll.winmm


def see_through(top, canvas):
    """Make KEY pixels transparent, so nothing outside the rounded pane is a stale snapshot of the desktop."""
    top.attributes("-transparentcolor", KEY_HEX)
    canvas.configure(bg=KEY_HEX)


def fine_timer(on):
    """1 ms timer steps while animating: Tk's after() otherwise waits ~16 ms, which halves the frame rate."""
    (_winmm.timeBeginPeriod if on else _winmm.timeEndPeriod)(1)


def animate_close(top, canvas, bg_item, mask, logo_img, radius, scale, duration=1.0, on_photo=None):
    """Exit animation: light sweeps across the glass, the pane gathers and frosts into the orb logo,
    then softly shrinks and fades away (window opacity: the desktop behind is the real one, not a snapshot)."""
    w, h = mask.size
    top.update_idletasks()
    try:  # the pane as it looks now, text and fields included
        card = ImageGrab.grab((top.winfo_rootx(), top.winfo_rooty(), top.winfo_rootx() + w, top.winfo_rooty() + h))
    except OSError:
        return top.destroy()
    for item in canvas.find_all():
        if item != bg_item:
            canvas.itemconfigure(item, state="hidden")
    see_through(top, canvas)
    fine_timer(True)
    key, white = Image.new("RGB", (w, h), KEY), Image.new("RGB", (w, h), (255, 255, 255))
    band = Image.linear_gradient("L").resize((w, w)).rotate(-25, expand=True)  # a soft diagonal ramp
    band = band.point(lambda v: max(0, 255 - abs(v - 128) * 6))  # -> a narrow bright ridge
    card = card.convert("RGB")
    frost = card.resize((w // 3, h // 3), Image.BILINEAR).filter(ImageFilter.GaussianBlur(4)).resize((w, h), Image.BILINEAR)
    # half and quarter copies: shrinking from the nearest one is far cheaper than from full size every frame
    levels = {id(x): [x] + [x.resize((w // f, h // f), Image.BILINEAR) for f in (2, 4)] for x in (card, frost)}

    def shrunk(img, size):
        for level in reversed(levels.get(id(img), [img])):
            if level.width >= size[0]:
                return level.resize(size, Image.BILINEAR)
        return img.resize(size, Image.BILINEAR)
    orb = int(72 * scale)
    logo = logo_img.resize((orb * 2, orb * 2), Image.LANCZOS)
    t0 = time.perf_counter()

    def orb_img(d, turn, alpha=1.0):
        img = logo.rotate(turn, Image.BICUBIC).resize((d, d), Image.BILINEAR)
        a = img.getchannel("A")
        return img.convert("RGB"), a if alpha >= 1 else a.point(lambda v: int(v * alpha))

    def done():
        fine_timer(False)
        top.destroy()

    def frame():
        if not top.winfo_exists():
            return fine_timer(False)
        t = min((time.perf_counter() - t0) / duration, 1.0)
        if t >= 1.0:
            return done()
        out = key.copy()
        mid = (w // 2, h // 2)  # the orb the pane becomes, in the middle of where the window was
        if t < 0.74:
            sweep = min(t / 0.3, 1.0)  # light crosses the glass first
            img = card
            if sweep < 1:
                shine = Image.new("L", (w, h))
                shine.paste(band, (int(-band.width + (w + band.width) * (1 - (1 - sweep) ** 2)), (h - band.height) // 2))
                img = Image.composite(white, card, ImageChops.multiply(shine, mask).point(lambda v: v * 80 // 255))
            e = min(max((t - 0.14) / 0.6, 0.0), 1.0)
            e = e * e * e * (e * (6 * e - 15) + 10)  # smootherstep: no jolt at either end
            cw, ch = int(w + (orb - w) * e), int(h + (orb - h) * e)
            r = radius + (min(cw, ch) / 2 - radius) * min(1.0, e * 1.3)  # corners round into a circle
            shape = Image.new("L", (cw, ch))
            ImageDraw.Draw(shape).rounded_rectangle((0, 0, cw - 1, ch - 1), int(r), fill=255)
            body = shrunk(img, (cw, ch))
            if e > 0.01:  # frosting over as it gathers (blended at the shrunk size: cheaper every frame)
                body = Image.blend(body, shrunk(frost, (cw, ch)), min(1.0, e * 1.5))
            if e > 0.5:  # the last stretch: the frosted pane becomes the orb, which turns into place
                k = (e - 0.5) / 0.5
                n = max(cw, ch)
                o, a = orb_img(n, 120 * (1 - k), k)
                cut = ((n - cw) // 2, (n - ch) // 2, (n - cw) // 2 + cw, (n - ch) // 2 + ch)  # centred in pane
                body = Image.composite(o.crop(cut), body, a.crop(cut))
            out.paste(body, (mid[0] - cw // 2, mid[1] - ch // 2), shape)
        else:
            k = (t - 0.74) / 0.26
            d = int(orb * (1 - 0.25 * k))
            o, a = orb_img(d, -30 * k)  # keeps turning a little as it fades
            out.paste(o, (mid[0] - d // 2, mid[1] - d // 2), a)
            top.attributes("-alpha", max(0.0, 1 - k) ** 1.5)
        photo = ImageTk.PhotoImage(out, master=top)
        if on_photo:
            on_photo(photo)
        canvas.itemconfigure(bg_item, image=photo)
        top.after(1, frame)

    frame()
