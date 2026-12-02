"""Shared visual effects for frosted-glass windows (settings.py and answer.py)."""
import os, time
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab, ImageTk

LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png")


def rounded_mask(w, h, radius):
    """Anti-aliased rounded-rectangle alpha mask (w x h), drawn at 4x and downsampled."""
    k = 4
    big = (w * k, h * k)
    mask = Image.new("L", big)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), int(radius * k), fill=255)
    return mask.resize((w, h), Image.LANCZOS)


def animate_close(top, canvas, bg_item, raw, mask, logo_img, radius, scale, duration=1.0, on_photo=None):
    """Exit animation: light sweeps across the glass, the pane gathers and frosts into the orb logo,
    then softly shrinks and fades away over the desktop snapshot."""
    w, h = raw.size
    top.update_idletasks()
    try:  # the pane as it looks now, text and fields included
        card = ImageGrab.grab((top.winfo_rootx(), top.winfo_rooty(), top.winfo_rootx() + w, top.winfo_rooty() + h))
    except OSError:
        return top.destroy()
    for item in canvas.find_all():
        if item != bg_item:
            canvas.itemconfigure(item, state="hidden")
    band = Image.linear_gradient("L").resize((w, w)).rotate(-25, expand=True)  # a soft diagonal ramp
    band = band.point(lambda v: max(0, 255 - abs(v - 128) * 6))  # -> a narrow bright ridge
    card = card.convert("RGB")
    small = card.resize((w // 3, h // 3), Image.BILINEAR)  # blurred at a third of the size: cheaper per frame
    orb = int(72 * scale)
    logo = logo_img.resize((orb * 2, orb * 2), Image.LANCZOS)
    t0 = time.perf_counter()

    def orb_img(d, turn, alpha):
        img = logo.rotate(turn, Image.BICUBIC).resize((d, d), Image.LANCZOS)
        return img.convert("RGB"), img.getchannel("A").point(lambda v: int(v * alpha))

    def frame():
        if not top.winfo_exists():
            return
        t = min((time.perf_counter() - t0) / duration, 1.0)
        if t >= 1.0:
            return top.destroy()
        out = raw.copy()
        mid = (w // 2, h // 2)  # the orb the pane becomes, in the middle of where the window was
        if t < 0.74:
            sweep = min(t / 0.3, 1.0)  # light crosses the glass first
            img = card
            if sweep < 1:
                shine = Image.new("L", (w, h))
                shine.paste(band, (int(-band.width + (w + band.width) * (1 - (1 - sweep) ** 2)), (h - band.height) // 2))
                img = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), card,
                                      ImageChops.multiply(shine, mask).point(lambda v: v * 80 // 255))
            e = min(max((t - 0.14) / 0.6, 0.0), 1.0)
            e = e * e * e * (e * (6 * e - 15) + 10)  # smootherstep: no jolt at either end
            cw, ch = int(w + (orb - w) * e), int(h + (orb - h) * e)
            r = radius + (min(cw, ch) / 2 - radius) * min(1.0, e * 1.3)  # corners round into a circle
            shape = Image.new("L", (cw * 2, ch * 2))
            ImageDraw.Draw(shape).rounded_rectangle((0, 0, cw * 2 - 1, ch * 2 - 1), int(r * 2), fill=255)
            shape = shape.resize((cw, ch), Image.BILINEAR)
            body = img.resize((cw, ch), Image.BILINEAR)
            if e > 0.01:  # frosting over as it gathers: blur the small copy, blend it in
                frost = (small if sweep >= 1 else img.resize(small.size, Image.BILINEAR)).filter(
                    ImageFilter.GaussianBlur(1 + 7 * e)).resize((cw, ch), Image.BILINEAR)
                body = Image.blend(body, frost, min(1.0, e * 1.5))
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
            o, a = orb_img(d, -30 * k, (1 - k) ** 1.5)  # keeps turning a little as it fades
            out.paste(o, (mid[0] - d // 2, mid[1] - d // 2), a)
        photo = ImageTk.PhotoImage(out, master=top)
        if on_photo:
            on_photo(photo)
        canvas.itemconfigure(bg_item, image=photo)
        top.after(4, frame)

    frame()
