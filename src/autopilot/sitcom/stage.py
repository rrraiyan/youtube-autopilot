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
