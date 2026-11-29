"""Full-body sitcom characters in Bangladeshi rickshaw-painting style, drawn by code. Each draw takes an expression and a pose.

Faces follow rickshaw portraits: big almond eyes with a heavy upper lid, glossy irises, arched brows, rosy cheeks,
red lips, glossy hair highlights. Clothes carry painted flower motifs. Drawn 3x larger and shrunk for smooth edges.
"""
import math
from PIL import Image, ImageDraw, ImageFilter

S = 3
W, H = 600, 1500
INK = (20, 16, 18)


class Canvas:
    def __init__(self):
        self.im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def _p(self, pts):
        return [(x * S, y * S) for x, y in pts]

    def poly(self, pts, fill, lw=5, smooth=1):
        for _ in range(smooth if len(pts) > 4 else 0):  # Chaikin: cut corners -> soft, organic outlines
            pts = [q for a, b in zip(pts, pts[1:] + pts[:1]) for q in ((a[0] * .75 + b[0] * .25, a[1] * .75 + b[1] * .25),
                                                                       (a[0] * .25 + b[0] * .75, a[1] * .25 + b[1] * .75))]
        self.d.polygon(self._p(pts), fill=fill)
        if lw:
            self.d.line(self._p(pts + pts[:1]), fill=INK, width=lw * S, joint="curve")

    def ell(self, b, fill, lw=5):
        self.d.ellipse([v * S for v in b], fill=fill, outline=INK if lw else None, width=lw * S)

    def line(self, pts, fill=INK, w=5):
        self.d.line(self._p(pts), fill=fill, width=round(w * S), joint="curve")
        r = w * S / 2
        for x, y in self._p(pts):  # round ends and joints
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def limb(self, pts, fill, w, lw=5):
        self.line(pts, INK, w + 2 * lw)
        self.line(pts, fill, w)

    def glow(self, b, colour, alpha):
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).ellipse([v * S for v in b], fill=(*colour, alpha))
        layer = layer.filter(ImageFilter.GaussianBlur(6 * S))
        self.im.alpha_composite(layer)
        self.d = ImageDraw.Draw(self.im)

    def done(self):
        return painted(self.im.resize((W, H), Image.LANCZOS))


def oval(cx, cy, a, b, chin=0.18, n=60):
    return [(cx + a * math.cos(t) * (1 - chin * max(0, math.sin(t))), cy + b * math.sin(t))
            for t in (2 * math.pi * k / n for k in range(n))]


def almond(ex, ey, w, up, down, n=24):
    top = [(ex - w / 2 + w * k / n, ey - up * math.sin(math.pi * k / n)) for k in range(n + 1)]
    bot = [(ex + w / 2 - w * k / n, ey + down * math.sin(math.pi * k / n)) for k in range(n + 1)]
    return top, bot


EXPRESSIONS = {
    # brow: inner end raised (+) or lowered (-); open: eye opening 0..1.3; mouth: shape; gaze: iris shift
    "neutral":     dict(brow=0, open=1.0, mouth="flat", gaze=0),
    "happy":       dict(brow=4, open=0.8, mouth="smile", gaze=0),
    "smug":        dict(brow=-3, open=0.65, mouth="smirk", gaze=-4),
    "angry":       dict(brow=-10, open=0.8, mouth="frown", gaze=0),
    "shocked":     dict(brow=12, open=1.35, mouth="o", gaze=0),
    "worried":     dict(brow=10, open=1.0, mouth="wobble", gaze=4),
    "sad":         dict(brow=9, open=0.7, mouth="frown", gaze=3),
    "bored":       dict(brow=0, open=0.5, mouth="flat", gaze=-5),
    "embarrassed": dict(brow=7, open=0.75, mouth="wobble", gaze=6, blush=150),
}


def face(c, cx, cy, skin, expr, talk=0.0, lashes=False, lips=(170, 40, 50), blink=False):
    """Eyes, brows, nose, cheeks and mouth on a face centred at (cx, cy). talk 0..1 opens the mouth."""
    e = dict(EXPRESSIONS[expr])
    if blink:
        e["open"] = 0.12
    c.glow((cx - 72, cy + 22, cx - 30, cy + 52), (235, 80, 100), e.get("blush", 95))
    c.glow((cx + 30, cy + 22, cx + 72, cy + 52), (235, 80, 100), e.get("blush", 95))
    for side in (-1, 1):
        ex, ey = cx + side * 37, cy
        top, bot = almond(ex, ey, 48, 15 * e["open"], 8 * e["open"])
        # eye white, then the iris clipped to the eye shape
        mask = Image.new("L", c.im.size, 0)
        ImageDraw.Draw(mask).polygon(c._p(top + bot), fill=255)
        layer = Image.new("RGBA", c.im.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.polygon(c._p(top + bot), fill=(255, 252, 245, 255))
        ix = ex + e["gaze"]
        r = 11
        ld.ellipse([(ix - r) * S, (ey - r + 2) * S, (ix + r) * S, (ey + r + 2) * S], fill=(70, 40, 25, 255))
        ld.ellipse([(ix - 5) * S, (ey - 3) * S, (ix + 5) * S, (ey + 7) * S], fill=(10, 8, 8, 255))
        ld.ellipse([(ix - 7) * S, (ey - 7) * S, (ix - 2) * S, (ey - 2) * S], fill=(255, 255, 255, 255))  # glossy shine
        clipped = Image.new("RGBA", c.im.size, (0, 0, 0, 0))
        clipped.paste(layer, (0, 0), mask)
        c.im.alpha_composite(clipped)
        c.d = ImageDraw.Draw(c.im)
        # heavy upper lid with a flick at the outer corner, thin lower lid
        flick = (ex + side * 30, ey - 10 * e["open"] - 4)
        lid = top if side > 0 else top[::-1]
        c.line(lid + [flick], INK, 6)
        c.line(bot[4:-4], (90, 50, 40), 2)
        if lashes:
            for k in (16, 20, 24):
                x, y = top[k] if side > 0 else top[24 - k]
                c.line([(x, y), (x + side * 9, y - 9)], INK, 3)
        # brow: thick, arched, tapering; the inner end moves with the expression
        b = e["brow"] * 1.8
        inner, outer = (ex - side * 26, ey - 28 - b), (ex + side * 28, ey - 26 + b * 0.35)
        mid = (ex + side * 2, ey - 38 - b * 0.45)
        c.line([inner, mid, outer], INK, 7)
    # nose: one side line, a nostril curl and a shine
    c.line([(cx - 4, cy + 10), (cx - 9, cy + 42), (cx + 2, cy + 48), (cx + 10, cy + 45)], (110, 55, 40), 3)
    c.line([(cx + 5, cy + 18), (cx + 5, cy + 34)], (255, 235, 220), 3)
    # mouth
    my = cy + 72
    shape = e["mouth"]
    if talk > 0.15 or shape == "o":
        h = 26 if shape == "o" else 8 + 18 * talk
        wdt = 16 if shape == "o" else 22 + 6 * talk
        c.ell((cx - wdt, my - h / 2, cx + wdt, my + h / 2), (120, 25, 35), 4)
        c.ell((cx - wdt * 0.6, my + h * 0.05, cx + wdt * 0.6, my + h / 2 - 2), (220, 90, 100), 0)  # tongue
    elif shape == "smile":
        c.line([(cx - 28, my - 6), (cx - 10, my + 6), (cx + 10, my + 6), (cx + 28, my - 6)], lips, 6)
    elif shape == "smirk":
        c.line([(cx - 22, my + 2), (cx + 6, my + 2), (cx + 26, my - 10)], lips, 6)
    elif shape == "frown":
        c.line([(cx - 26, my + 8), (cx - 8, my - 3), (cx + 8, my - 3), (cx + 26, my + 8)], lips, 6)
    elif shape == "wobble":
        c.line([(cx - 24, my + 2), (cx - 12, my - 3), (cx, my + 3), (cx + 12, my - 3), (cx + 24, my + 2)], lips, 5)
    else:
        c.line([(cx - 22, my), (cx + 22, my)], lips, 6)


def flower(c, x, y, r, petal, centre):
    for k in range(5):
        a = 2 * math.pi * k / 5
        c.ell((x + r * math.cos(a) - r * 0.7, y + r * math.sin(a) - r * 0.7, x + r * math.cos(a) + r * 0.7,
               y + r * math.sin(a) + r * 0.7), petal, 2)
    c.ell((x - r * 0.55, y - r * 0.55, x + r * 0.55, y + r * 0.55), centre, 2)


def arm(c, shoulder, pose, side, sleeve, skin, short=False, k=1.0):
    """pose: down | up (hand raised, finger pointing) | stop (palm out at chest) | hip | shrug."""
    sx, sy = shoulder
    s = side
    elbow, hand = {
        "down": ((sx + s * 18, sy + 200), (sx + s * 22, sy + 390)),
        "up": ((sx + s * 70, sy + 120), (sx + s * 70, sy - 70)),
        "stop": ((sx + s * 40, sy + 200), (sx - s * 55, sy + 150)),
        "hip": ((sx + s * 95, sy + 160), (sx + s * 25, sy + 300)),
        "shrug": ((sx + s * 60, sy + 170), (sx + s * 150, sy + 120)),
    }[pose]
    elbow = (sx + (elbow[0] - sx) * k, sy + (elbow[1] - sy) * k)
    hand = (sx + (hand[0] - sx) * k, sy + (hand[1] - sy) * k)
    if short:  # short blouse sleeve, bare forearm
        cut = (sx + (elbow[0] - sx) * 0.45, sy + (elbow[1] - sy) * 0.45)
        c.limb([shoulder, cut], sleeve, 62)
        c.limb([cut, elbow, hand], skin, 46)
    else:
        c.limb([shoulder, elbow, hand], sleeve, 60)
    hx, hy = hand
    if pose in ("stop", "shrug"):  # open palm facing us: four fingers up, thumb out
        for k2, dx in enumerate((-15, -5, 5, 15)):
            c.limb([(hx + dx, hy - 10), (hx + dx * 1.2, hy - 44 + abs(dx) * 0.5)], skin, 11, 3)
        c.limb([(hx - s * 20, hy + 6), (hx - s * 40, hy - 14)], skin, 12, 3)
        c.poly([(hx - 22, hy - 16), (hx + 22, hy - 16), (hx + 20, hy + 22), (hx - 20, hy + 22)], skin, 4)
        c.line([(hx - 8, hy + 2), (hx + 8, hy + 6)], (150, 90, 70), 2)
    else:
        c.ell((hx - 26, hy - 26, hx + 26, hy + 26), skin)
        if pose == "up":  # pointing finger
            c.limb([(hx, hy - 18), (hx + 2, hy - 62)], skin, 13, 4)


def tahsin(expr="neutral", talk=0.0, left="down", right="down", blink=False):
    c = Canvas()
    skin, shirt, hair = (214, 150, 108), (150, 200, 245), (22, 18, 24)
    cx, cy = 300, 170
    # legs and shoes first (behind the shirt)
    c.poly([(205, 760), (296, 760), (290, 1420), (220, 1420)], (55, 58, 72))
    c.poly([(304, 760), (395, 760), (380, 1420), (310, 1420)], (55, 58, 72))
    c.ell((195, 1400, 300, 1478), INK, 0)
    c.ell((300, 1400, 405, 1478), INK, 0)
    c.line([(215, 1420), (255, 1412)], (120, 120, 140), 4)
    c.line([(325, 1420), (365, 1412)], (120, 120, 140), 4)
    # arms behind the body when down
    for side, pose in ((-1, left), (1, right)):
        if pose == "down":
            arm(c, (cx + side * 105, 340), pose, side, shirt, skin)
    # slightly-too-big shirt, belt, collar, pocket, lanyard
    c.poly([(178, 330), (240, 300), (360, 300), (422, 330), (418, 775), (182, 775)], shirt)
    c.poly([(300, 310), (330, 300), (360, 300), (418, 330), (418, 775), (330, 775)], (128, 180, 230), 0)  # shade
    c.poly([(178, 760), (422, 760), (422, 792), (178, 792)], (95, 55, 30))
    c.poly([(286, 762), (314, 762), (314, 790), (286, 790)], (230, 190, 70), 3)
    c.line([(300, 330), (300, 755)], (110, 160, 210), 3)
    for y in (380, 450, 520, 590, 660, 730):
        c.ell((295, y - 5, 305, y + 5), (240, 245, 255), 2)
    c.poly([(330, 420), (385, 420), (385, 480), (330, 480)], (140, 192, 240), 3)
    c.poly([(262, 296), (300, 340), (276, 360), (248, 312)], (235, 242, 252), 4)
    c.poly([(338, 296), (300, 340), (324, 360), (352, 312)], (235, 242, 252), 4)
    c.line([(270, 310), (288, 560)], (210, 30, 50), 7)
    c.line([(330, 310), (312, 560)], (210, 30, 50), 7)
    c.poly([(272, 555), (328, 555), (328, 625), (272, 625)], (255, 255, 255), 4)
    c.poly([(282, 566), (318, 566), (318, 590), (282, 590)], (120, 170, 220), 2)
    for side, pose in ((-1, left), (1, right)):
        if pose != "down":
            arm(c, (cx + side * 105, 340), pose, side, shirt, skin)
    # neck, ears, head, hair
    c.poly([(278, 250), (322, 250), (326, 305), (274, 305)], skin)
    c.ell((206, cy - 18, 236, cy + 34), skin)
    c.ell((364, cy - 18, 394, cy + 34), skin)
    c.poly(oval(cx, cy, 86, 108), skin)
    c.poly([(213, cy + 5), (210, cy - 60), (240, cy - 105), (300, cy - 122), (365, cy - 108), (392, cy - 55), (390, cy + 5),
            (376, cy - 40), (330, cy - 62), (262, cy - 70), (236, cy - 40), (222, cy - 8)], hair)
    c.line([(262, cy - 72), (250, cy - 110)], (90, 90, 120), 3)  # the side parting
    c.line([(290, cy - 108), (340, cy - 98), (372, cy - 72)], (120, 150, 200), 5)  # glossy shine
    c.line([(300, cy - 92), (335, cy - 84)], (120, 150, 200), 3)
    face(c, cx, cy + 8, skin, expr, talk, lips=(150, 60, 60), blink=blink)
    if expr in ("shocked", "worried", "embarrassed"):
        c.ell((386, cy - 70, 404, cy - 40), (160, 215, 250), 3)
    return c.done()


def ammu(expr="neutral", talk=0.0, left="down", right="down", blink=False):
    c = Canvas()
    skin, sari, border, blouse = (205, 140, 100), (165, 25, 65), (245, 190, 40), (20, 130, 110)
    cx, cy = 300, 250  # she is shorter than Tahsin
    # sari to the floor, with pleats and sandals
    c.poly([(195, 420), (405, 420), (450, 1450), (150, 1450)], sari)
    for x in (255, 285, 315, 345):
        c.line([(x + 8, 900), (x - 5 + (x - 300) * 0.3, 1440)], (130, 15, 50), 4)
    c.poly([(150, 1420), (450, 1420), (452, 1452), (148, 1452)], border, 4)
    for x in range(172, 440, 46):
        flower(c, x, 1436, 7, (230, 40, 90), (20, 130, 110))
    c.ell((215, 1440, 290, 1478), (120, 70, 40), 3)
    c.ell((310, 1440, 385, 1478), (120, 70, 40), 3)
    # painted flowers on the sari body
    for x, y in ((240, 620), (350, 700), (260, 860), (380, 980), (230, 1110), (340, 1250)):
        flower(c, x, y, 13, border, (230, 40, 90))
    for side, pose in ((-1, left), (1, right)):
        if pose == "down":
            arm(c, (cx + side * 100, 430), pose, side, blouse, skin, short=True, k=0.85)
    # aanchol: the sari end across the chest and over the shoulder, gold border
    c.poly([(205, 420), (300, 400), (405, 430), (420, 900), (330, 760), (200, 560)], sari)
    c.line([(200, 560), (330, 760), (420, 900)], border, 12)
    for side, pose in ((-1, left), (1, right)):
        if pose != "down":
            arm(c, (cx + side * 100, 430), pose, side, blouse, skin, short=True, k=0.85)
    # head covered with the sari (ghomta), face showing
    hood = [(cx - 150, cy + 185), (cx - 120, cy + 60), (cx - 116, cy - 30), (cx - 88, cy - 108), (cx, cy - 138),
            (cx + 88, cy - 108), (cx + 116, cy - 30), (cx + 120, cy + 60), (cx + 150, cy + 185)]
    c.poly(hood + [(cx + 100, cy + 200), (cx - 100, cy + 200)], sari, 0)
    c.line(hood, INK, 14)
    c.line(hood, border, 8)
    c.poly([(278, cy + 90), (322, cy + 90), (326, cy + 150), (274, cy + 150)], skin)
    c.poly(oval(cx, cy, 84, 104, chin=0.12), skin)
    c.poly([(cx - 84, cy - 8), (cx - 72, cy - 70), (cx, cy - 98), (cx + 72, cy - 70), (cx + 84, cy - 8), (cx + 50, cy - 58),
            (cx, cy - 66), (cx - 50, cy - 58)], (30, 22, 24))
    c.line([(cx - 40, cy - 80), (cx - 5, cy - 92)], (120, 120, 160), 4)
    face(c, cx, cy + 4, skin, expr, talk, lashes=True, lips=(190, 30, 50), blink=blink)
    c.ell((cx + 10, cy + 44, cx + 18, cy + 52), (250, 200, 60), 2)  # nose pin
    # round glasses
    for side in (-1, 1):
        ex = cx + side * 37
        c.ell((ex - 30, cy - 22, ex + 30, cy + 30), None, 4)
    c.line([(cx - 8, cy + 2), (cx + 8, cy + 2)], INK, 4)
    return c.done()


def painted(fig, seed=11):
    """Hand-painted finish: lines wobble a little and flat colours get a brush texture."""
    import numpy as np
    a = np.asarray(fig).astype(np.float32)
    h, w = a.shape[:2]
    rng = np.random.default_rng(seed)

    def smooth_noise(cell):
        g = rng.standard_normal((h // cell + 2, w // cell + 2)).astype(np.float32)
        return np.asarray(Image.fromarray(g).resize((w, h), Image.BICUBIC))

    dx, dy = smooth_noise(40) * 2.2, smooth_noise(40) * 2.2  # wobble: a few pixels, slowly varying
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sx = np.clip(np.rint(xx + dx), 0, w - 1).astype(int)
    sy = np.clip(np.rint(yy + dy), 0, h - 1).astype(int)
    a = a[sy, sx]
    tex = smooth_noise(3) * 4 + smooth_noise(14) * 3  # brush grain
    a[..., :3] = np.clip(a[..., :3] + tex[..., None], 0, 255)
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def arm_hand(shoulder, pose, side, k=1.0):
    """Where arm() puts the hand for a pose, so props can be placed in it."""
    sx, sy = shoulder
    hand = {"down": (sx + side * 22, sy + 390), "up": (sx + side * 70, sy - 70), "stop": (sx - side * 55, sy + 150),
            "hip": (sx + side * 25, sy + 300), "shrug": (sx + side * 150, sy + 120)}[pose]
    return sx + (hand[0] - sx) * k, sy + (hand[1] - sy) * k


def samira(expr="neutral", talk=0.0, left="down", right="down", blink=False):
    """Younger sister, university student: ponytail, mustard kurti over jeans, teal scarf, sneakers, phone in hand."""
    c = Canvas()
    skin, kurti, jeans, scarf, hair = (210, 148, 106), (240, 180, 40), (60, 90, 150), (20, 150, 140), (25, 18, 20)
    cx, cy = 300, 250
    c.poly([(cx + 60, cy - 70), (cx + 115, cy - 30), (cx + 128, cy + 90), (cx + 108, cy + 190), (cx + 88, cy + 200),
            (cx + 92, cy + 80), (cx + 70, cy - 20)], hair)  # ponytail hanging behind the shoulder
    c.poly([(222, 900), (296, 900), (290, 1420), (232, 1420)], jeans)
    c.poly([(304, 900), (378, 900), (368, 1420), (310, 1420)], jeans)
    for x0 in (212, 300):
        c.poly([(x0, 1415), (x0 + 88, 1415), (x0 + 92, 1470), (x0 - 4, 1470)], (250, 250, 250), 4)
        c.line([(x0 + 10, 1450), (x0 + 80, 1450)], (230, 60, 80), 4)
    for side, pose in ((-1, left), (1, right)):
        if pose == "down":
            arm(c, (cx + side * 92, 430), pose, side, kurti, skin, short=True, k=0.82)
    c.poly([(212, 425), (388, 425), (420, 1000), (180, 1000)], kurti)
    for x, y in ((250, 600), (350, 680), (240, 820), (360, 900)):
        flower(c, x, y, 10, (230, 60, 80), scarf)
    c.poly([(205, 430), (300, 470), (395, 430), (385, 470), (300, 520), (215, 470)], scarf)
    c.line([(380, 450), (410, 700)], scarf, 26)
    for side, pose in ((-1, left), (1, right)):
        if pose != "down":
            arm(c, (cx + side * 92, 430), pose, side, kurti, skin, short=True, k=0.82)
    hx, hy = arm_hand((cx + 92, 430), right, 1, 0.82)  # phone in her right hand, always
    c.poly([(hx - 18, hy - 50), (hx + 18, hy - 50), (hx + 18, hy + 10), (hx - 18, hy + 10)], (40, 40, 60), 3)
    c.poly([(hx - 12, hy - 44), (hx + 12, hy - 44), (hx + 12, hy + 2), (hx - 12, hy + 2)], (120, 200, 250), 0)
    c.poly([(278, cy + 90), (322, cy + 90), (326, cy + 175), (274, cy + 175)], skin)
    c.poly(oval(cx, cy, 82, 100, chin=0.16), skin)
    c.poly([(cx - 86, cy + 10), (cx - 84, cy - 60), (cx - 40, cy - 102), (cx + 40, cy - 104), (cx + 84, cy - 60),
            (cx + 86, cy + 10), (cx + 66, cy - 46), (cx + 10, cy - 62), (cx - 30, cy - 40), (cx - 70, cy - 30)], hair)
    c.line([(cx - 20, cy - 90), (cx + 40, cy - 94)], (120, 120, 160), 4)
    face(c, cx, cy + 6, skin, expr, talk, lashes=True, lips=(210, 70, 90), blink=blink)
    for side in (-1, 1):  # small gold earrings
        c.ell((cx + side * 86 - 6, cy + 40, cx + side * 86 + 6, cy + 52), (245, 190, 40), 2)
    return c.done()


def abbu(expr="neutral", talk=0.0, left="down", right="down", blink=False):
    """Kamrul: late 50s, cream panjabi over white pyjama, brown shawl, grey moustache, receding grey hair, glasses."""
    c = Canvas()
    skin, panjabi, shawl, grey = (196, 135, 95), (240, 228, 200), (130, 80, 45), (170, 170, 175)
    cx, cy = 300, 205
    c.poly([(215, 1000), (296, 1000), (292, 1425), (225, 1425)], (250, 250, 245))
    c.poly([(304, 1000), (385, 1000), (375, 1425), (308, 1425)], (250, 250, 245))
    c.ell((205, 1410, 300, 1470), (90, 55, 35), 3)
    c.ell((300, 1410, 395, 1470), (90, 55, 35), 3)
    for side, pose in ((-1, left), (1, right)):
        if pose == "down":
            arm(c, (cx + side * 110, 360), pose, side, panjabi, skin)
    c.poly([(185, 350), (240, 320), (360, 320), (415, 350), (440, 1060), (160, 1060)], panjabi)  # a little round
    c.line([(300, 340), (300, 520)], (200, 185, 150), 3)
    for y in (380, 430, 480):
        c.ell((295, y - 5, 305, y + 5), (180, 150, 90), 2)
    c.poly([(190, 345), (270, 330), (230, 700), (175, 690)], shawl)  # shawl over the left shoulder
    for y in range(380, 690, 60):
        c.line([(195, y), (245, y - 8)], (175, 120, 70), 4)
    for side, pose in ((-1, left), (1, right)):
        if pose != "down":
            arm(c, (cx + side * 110, 360), pose, side, panjabi, skin)
    c.poly([(278, 270), (322, 270), (326, 330), (274, 330)], skin)
    c.ell((210, cy - 15, 240, cy + 38), skin)
    c.ell((360, cy - 15, 390, cy + 38), skin)
    c.poly(oval(cx, cy, 90, 108, chin=0.1), skin)
    c.poly([(212, cy + 5), (214, cy - 55), (250, cy - 75), (262, cy - 30), (232, cy - 5)], grey)  # receding grey sides
    c.poly([(388, cy + 5), (386, cy - 55), (350, cy - 75), (338, cy - 30), (368, cy - 5)], grey)
    c.line([(255, cy - 92), (300, cy - 100), (345, cy - 92)], (150, 150, 155), 4)  # a few combed strands
    face(c, cx, cy + 8, skin, expr, talk, lips=(140, 70, 60), blink=blink)
    c.poly([(cx - 42, cy + 66), (cx, cy + 58), (cx + 42, cy + 66), (cx + 30, cy + 78), (cx, cy + 70), (cx - 30, cy + 78)], grey, 3)
    for side in (-1, 1):  # rectangular reading glasses
        ex = cx + side * 37
        c.d.rounded_rectangle([(ex - 30) * S, (cy - 12) * S, (ex + 30) * S, (cy + 30) * S], 8 * S, outline=INK, width=4 * S)
    c.line([(cx - 8, cy + 6), (cx + 8, cy + 6)], INK, 4)
    return c.done()


def mahmud(expr="neutral", talk=0.0, left="down", right="down", blink=False):
    """Mahmud sir, the boss, seen on video calls: navy suit, bright red tie, comb-over, thick black moustache."""
    c = Canvas()
    skin, suit, shirt, tie, hair = (190, 128, 90), (30, 45, 90), (250, 250, 250), (220, 20, 40), (15, 12, 14)
    cx, cy = 300, 180
    for side, pose in ((-1, left), (1, right)):
        if pose == "down":
            arm(c, (cx + side * 125, 360), pose, side, suit, skin)
    c.poly([(160, 370), (240, 320), (360, 320), (440, 370), (455, 1500), (145, 1500)], suit)
    c.poly([(255, 320), (345, 320), (330, 900), (270, 900)], shirt, 3)
    c.poly([(286, 330), (314, 330), (322, 360), (300, 375), (278, 360)], tie, 3)  # knot
    c.poly([(286, 372), (314, 372), (332, 780), (300, 830), (268, 780)], tie, 4)  # the famous tie
    for y in (430, 520, 610, 700):
        c.line([(285, y + 15), (315, y - 15)], (250, 200, 60), 4)
    c.poly([(240, 322), (300, 420), (250, 600), (205, 380)], (40, 58, 110), 4)  # lapels
    c.poly([(360, 322), (300, 420), (350, 600), (395, 380)], (40, 58, 110), 4)
    for side, pose in ((-1, left), (1, right)):
        if pose != "down":
            arm(c, (cx + side * 125, 360), pose, side, suit, skin)
    c.poly([(272, 260), (328, 260), (332, 330), (268, 330)], skin)
    c.ell((200, cy - 15, 232, cy + 40), skin)
    c.ell((368, cy - 15, 400, cy + 40), skin)
    c.poly(oval(cx, cy, 98, 112, chin=0.08), skin)  # broad face
    c.poly([(205, cy - 10), (208, cy - 70), (260, cy - 108), (340, cy - 112), (392, cy - 80), (396, cy - 20),
            (380, cy - 60), (320, cy - 82), (250, cy - 78), (222, cy - 50)], hair)  # comb-over
    c.line([(250, cy - 96), (380, cy - 88)], (90, 100, 140), 4)
    face(c, cx, cy + 8, skin, expr, talk, lips=(140, 60, 55), blink=blink)
    c.poly([(cx - 50, cy + 70), (cx, cy + 56), (cx + 50, cy + 70), (cx + 40, cy + 84), (cx, cy + 72), (cx - 40, cy + 84)], hair, 3)
    return c.done()


CAST = {"tahsin": tahsin, "ammu": ammu, "samira": samira, "abbu": abbu, "mahmud": mahmud}
