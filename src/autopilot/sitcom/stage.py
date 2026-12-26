"""Staging: put code-drawn characters into AI-painted places, build the video-call screen and shared slides.

Every function returns a picture for one moment; the animator decides which moment each frame shows.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from autopilot.sitcom import rig

HEIGHT = 1920  # every place is scaled to this height; wide places leave room for camera pans


def load_place(path: Path) -> Image.Image:
    im = Image.open(path).convert("RGB")
    return im.resize((round(im.width * HEIGHT / im.height), HEIGHT), Image.LANCZOS)


def shadow(width: float) -> Image.Image:
    im = Image.new("RGBA", (round(width * 1.1), 80), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((10, 20, im.width - 10, 60), fill=(40, 20, 30, 120))
    return im.filter(ImageFilter.GaussianBlur(12))


def sized(figure: Image.Image, height: int) -> Image.Image:
    return figure.resize((round(figure.width * height / figure.height), height), Image.LANCZOS)


def place(frame: Image.Image, figure: Image.Image, x: float, feet_y: float, height: int) -> None:
    """A figure standing with its feet at (x, feet_y), `height` pixels tall, with a soft contact shadow."""
    fig = sized(figure, height)
    sh = shadow(fig.width * 0.8)
    frame.alpha_composite(sh, (round(x - sh.width / 2), round(feet_y - 40)))
    frame.alpha_composite(fig, (round(x - fig.width / 2), round(feet_y - fig.height)))


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    for name in (("arialbd.ttf" if bold else "arial.ttf"), "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def call_screen(office: Image.Image, person: Image.Image, self_view: Image.Image, name: str, size=(1920, 1080),
                muted: bool = False) -> Image.Image:
    """A video call: the caller in their office, a small self-view in the corner, a dark call bar at the bottom.
    Labels are Latin text only (the picture library cannot join Bangla letters)."""
    w, h = size
    k = max(w / office.width, h / office.height)
    bg = office.resize((round(office.width * k), round(office.height * k)), Image.LANCZOS)
    frame = bg.crop(((bg.width - w) // 2, (bg.height - h) // 2, (bg.width - w) // 2 + w, (bg.height - h) // 2 + h)).convert("RGBA")
    fig = sized(person, round(h * 2.1))  # waist up: the figure is cut by the bottom of the screen
    frame.alpha_composite(fig, ((w - fig.width) // 2, round(h * 0.08)))
    d = ImageDraw.Draw(frame)
    bar = round(h * 0.09)
    d.rectangle((0, h - bar, w, h), fill=(28, 28, 34, 235))
    for i, colour in enumerate(((230, 60, 60) if muted else (90, 90, 100), (90, 90, 100), (220, 40, 40))):
        cx = w // 2 + (i - 1) * round(bar * 1.4)
        d.ellipse((cx - bar * 0.35, h - bar * 0.82, cx + bar * 0.35, h - bar * 0.18), fill=colour)
    label = font(round(min(w, h) * 0.04))
    wide = max(round(w * 0.16), round(d.textlength(name, font=label)) + round(w * 0.02))  # the box fits the name in 9:16 too
    d.rounded_rectangle((round(w * 0.02), h - bar - round(h * 0.07), round(w * 0.02) + wide, h - bar - round(h * 0.015)), 8, fill=(0, 0, 0, 150))
    d.text((round(w * 0.03), h - bar - round(h * 0.0425)), name, fill=(255, 255, 255), font=label, anchor="lm")
    sv_w = round(min(w, h) * 0.32)
    sv = self_view.resize((sv_w, round(sv_w * 0.62)), Image.LANCZOS).convert("RGBA")
    x, y = w - sv.width - round(w * 0.02), round(h * 0.03)
    d.rounded_rectangle((x - 6, y - 6, x + sv.width + 6, y + sv.height + 6), 10, fill=(255, 255, 255))
    frame.alpha_composite(sv, (x, y))
    return frame


def backdrop(room: Image.Image, size: tuple[int, int]) -> Image.Image:
    """The room out of focus and darker, behind something held up to the camera."""
    w, h = size
    k = max(w / room.width, h / room.height)
    im = room.resize((round(room.width * k), round(room.height * k)), Image.BILINEAR)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(22)).point(lambda v: int(v * 0.55)).convert("RGBA")


def phone_boxes(size: tuple[int, int]) -> dict[str, tuple[int, int, int, int]]:
    """Where the phone, the sender's name and the message sit in the frame."""
    w, h = size
    half, mid, top = min(round(w * 0.43), 470), w // 2, round(h * 0.07)
    return {"phone": (mid - half, top, mid + half, h + 80), "name": (mid - half + 190, top + 50, mid + half - 40, top + 170),
            "text": (mid - half + 80, top + 290, mid + half - 80, top + 760)}


def phone_screen(room: Image.Image, size: tuple[int, int]) -> Image.Image:
    """A large phone with one message bubble. The words come with the captions, which can join Bangla letters."""
    im, box = backdrop(room, size), phone_boxes(size)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = box["phone"]
    d.rounded_rectangle((x0 - 22, y0 - 22, x1 + 22, y1), 80, fill=(24, 24, 30))
    d.rounded_rectangle((x0, y0, x1, y1), 62, fill=(236, 229, 220))
    d.rounded_rectangle((x0, y0, x1, y0 + 220), 62, fill=(18, 110, 96))
    d.rectangle((x0, y0 + 120, x1, y0 + 220), fill=(18, 110, 96))
    d.ellipse((x0 + 50, y0 + 60, x0 + 150, y0 + 160), fill=(240, 180, 60))
    d.ellipse((x0 + 82, y0 + 78, x0 + 118, y0 + 114), fill=(255, 255, 255))
    d.pieslice((x0 + 66, y0 + 116, x0 + 134, y0 + 184), 180, 360, fill=(255, 255, 255))
    a, b, c, e = box["text"]
    d.rounded_rectangle((a - 40, b - 30, c + 40, e + 30), 48, fill=(255, 255, 255))
    d.polygon(((a - 40, b + 10), (a - 70, b - 30), (a + 20, b - 30)), fill=(255, 255, 255))
    return im


def money_screen(room: Image.Image, amount: int, size: tuple[int, int]) -> Image.Image:
    """A banknote held up to the camera: a drawing in the show's colours, not a copy of a real note."""
    im = backdrop(room, size)
    note = Image.new("RGBA", (900, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(note)
    d.rounded_rectangle((0, 0, 899, 399), 18, fill=(70, 140, 110), outline=(30, 70, 60), width=8)
    d.rounded_rectangle((34, 34, 865, 365), 12, outline=(240, 225, 170), width=6)
    d.ellipse((330, 70, 590, 330), fill=(225, 205, 140), outline=(30, 70, 60), width=6)
    d.text((460, 200), str(amount), fill=(150, 40, 50), font=font(110), anchor="mm")
    for x, y in ((130, 95), (790, 305)):
        d.text((x, y), str(amount), fill=(250, 240, 210), font=font(64), anchor="mm")
    note = note.resize((round(size[0] * 0.8), round(size[0] * 0.8 * 400 / 900)), Image.LANCZOS) if size[0] < 1125 else note
    note = note.rotate(6, Image.BICUBIC, expand=True)
    x, y = (size[0] - note.width) // 2, (size[1] - note.height) // 2 - round(size[1] * 0.06)
    im.alpha_composite(note, (x, y))
    d, skin = ImageDraw.Draw(im), (198, 134, 92)  # a thumb over the lower edge, the hand below it
    tx, ty = x + note.width // 2, y + note.height
    d.rounded_rectangle((tx - 170, ty - 10, tx + 170, size[1] + 60), 90, fill=skin, outline=(60, 30, 30), width=7)
    d.rounded_rectangle((tx - 52, ty - 130, tx + 52, ty + 120), 52, fill=skin, outline=(60, 30, 30), width=7)
    d.rounded_rectangle((tx - 30, ty - 118, tx + 30, ty - 58), 26, fill=(240, 200, 175))
    return im


def bar_chart_slide(title: str, labels: list[str], values: list[float], footer: str, size=(1920, 1080)) -> Image.Image:
    """A plain corporate slide with a bar chart, in the look of Tahsin's Q-three template."""
    w, h = size
    im = Image.new("RGBA", size, (250, 250, 252, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, round(h * 0.16)), fill=(25, 70, 150))
    d.text((round(w * 0.05), round(h * 0.04)), title, fill=(255, 255, 255), font=font(round(h * 0.07)))
    left, right, top, bottom = w * 0.1, w * 0.92, h * 0.26, h * 0.82
    d.line((left, bottom, right, bottom), fill=(60, 60, 70), width=4)
    d.line((left, top, left, bottom), fill=(60, 60, 70), width=4)
    top_value = max(values) * 1.1
    step = (right - left) / len(values)
    for i, (lab, v) in enumerate(zip(labels, values)):
        x0 = left + step * i + step * 0.18
        x1 = left + step * (i + 1) - step * 0.18
        y0 = bottom - (bottom - top) * v / top_value
        d.rectangle((x0, y0, x1, bottom), fill=(40, 120, 220) if i < len(values) - 1 else (240, 170, 30))
        d.text((x0, y0 - h * 0.05), f"{v:.2f}", fill=(30, 30, 40), font=font(round(h * 0.035)))
        d.text((x0, bottom + h * 0.02), lab, fill=(60, 60, 70), font=font(round(h * 0.032), bold=False))
    d.text((round(w * 0.05), round(h * 0.93)), footer, fill=(140, 140, 150), font=font(round(h * 0.028), bold=False))
    return im
