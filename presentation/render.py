"""Vidéo de présentation de BUAKELA NGAI (Pillow -> ffmpeg), sur le modèle des vidéos Fulgur.

  python presentation/render.py              -> vidéo finale (il faut les 12 voix dans presentation/voix/)
  python presentation/render.py --sans-voix  -> brouillon muet (musique seule)
  python presentation/render.py --apercu=3:5,7:4  -> images PNG de contrôle (scène:seconde)
"""
import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FFMPEG = next((p for p in (Path("D:/Fulgur-portable/Fulgur/ffmpeg/ffmpeg.exe"),) if p.exists()), Path("ffmpeg"))
SCRATCH = HERE / "_tmp"
VOICE_DIR = HERE / "voix"
SANS_VOIX = "--sans-voix" in sys.argv
PREVIEW = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--apercu=")), None)
OUT = HERE / ("BUAKELA-NGAI-presentation-brouillon.mp4" if SANS_VOIX else "BUAKELA-NGAI-presentation.mp4")

W, H, FPS = 1920, 1080, 30
LEAD, TAIL, FADE = 0.6, 0.9, 0.35
AUTHOR = "The King 3"

BG = (13, 14, 18)
PANEL = (21, 22, 29)
CARD = (28, 30, 39)
CARD2 = (38, 40, 52)
LINE = (56, 58, 72)
ACC = (123, 108, 255)
ACCL = (180, 172, 255)
BUBBLE = (43, 37, 69)
TXT = (242, 243, 247)
MUT = (154, 160, 174)
DIM = (110, 114, 128)
OK = (47, 191, 113)
ERR = (217, 83, 79)
WARN = (224, 160, 48)
BADGE = (229, 72, 77)
PALETTE = [(123, 108, 255), (91, 140, 255), (47, 191, 113), (224, 160, 48), (217, 83, 79), (47, 155, 201),
           (200, 107, 250)]

# ------------------------------------------------------------------ outils de dessin
FONTS = {}


def font(size, weight="r"):
    key = (size, weight)
    if key not in FONTS:
        name = {"r": "segoeui.ttf", "b": "segoeuib.ttf", "sb": "seguisb.ttf", "l": "segoeuil.ttf",
                "sym": "seguisym.ttf"}[weight]
        path = Path("C:/Windows/Fonts") / name
        if not path.exists():
            path = Path("C:/Windows/Fonts/segoeui.ttf")
        FONTS[key] = ImageFont.truetype(str(path), size)
    return FONTS[key]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def prog(t, start, dur=0.6):
    return ease((t - start) / dur)


def rgba(c, a=1.0):
    return (c[0], c[1], c[2], int(255 * clamp(a)))


def mix(c1, c2, k):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * clamp(k)) for i in range(3))


def lerp(p, q, k):
    return (p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k)


def text(d, xy, s, size, color, a=1.0, weight="r", anchor="la"):
    if a <= 0 or not s:
        return
    d.text(xy, s, font=font(size, weight), fill=rgba(color, a), anchor=anchor)


def tw(s, size, weight="r"):
    return font(size, weight).getlength(s)


def rbox(d, box, r, fill=None, outline=None, a=1.0, width=2):
    if a <= 0:
        return
    d.rounded_rectangle(box, r, fill=rgba(fill, a) if fill else None,
                        outline=rgba(outline, a) if outline else None, width=width)


def chip(d, x, y, s, a=1.0, fill=CARD2, color=TXT, size=24, outline=LINE):
    w = tw(s, size, "sb") + 36
    rbox(d, (x, y, x + w, y + size + 22), (size + 22) // 2, fill, outline, a)
    text(d, (x + 18, y + 9), s, size, color, a, "sb")
    return w


def chips_centered(d, y, items, t, start, step=0.5, size=24):
    widths = [tw(c, size, "sb") + 36 for c in items]
    x = 960 - (sum(widths) + 16 * (len(items) - 1)) / 2
    for k, c in enumerate(items):
        ac = prog(t, start + k * step, 0.5)
        chip(d, x, y + (1 - ac) * 20, c, ac, CARD2, ACCL if k == 0 else TXT, size)
        x += widths[k] + 16


def wrap_text(s, size, maxw, weight="r"):
    words, lines, cur = s.split(" "), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if tw(test, size, weight) > maxw and cur:
            lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines


def header(d, no, kicker, title, t, bullets=(), T=10.0, bx=120, wrap=620):
    a = prog(t, 0.1, 0.7)
    off = (1 - a) * 30
    text(d, (bx, 150 + off), f"{no:02d}  ·  {kicker.upper()}", 22, ACCL, a, "sb")
    y = 190 + off
    for line in title.split("\n"):
        text(d, (bx, y), line, 58, TXT, a, "b")
        y += 70
    by = y + 50
    n = max(1, len(bullets))
    span = max(1.0, T * 0.6)
    for k, b in enumerate(bullets):
        ab = prog(t, on_beat(0.9 + k * span / n), 0.5)
        if ab <= 0:
            continue
        xo = (1 - ab) * 40
        lines = wrap_text(b, 30, wrap)
        d.ellipse((bx + xo, by + 13, bx + 14 + xo, by + 27), fill=rgba(ACC, ab))
        for j, ln in enumerate(lines):
            text(d, (bx + 34 + xo, by + j * 40), ln, 30, TXT, ab, "r")
        by += 40 * len(lines) + 30


def footer(d, idx, total, gt, GT):
    if idx in (0, total - 1):
        return
    text(d, (120, 1012), "BUAKELA NGAI", 18, MUT, 0.9, "b")
    text(d, (262, 1012), f"{idx:02d} / {total - 2:02d}", 18, DIM, 0.9, "r")
    text(d, (W - 120, 1012), "Interfaces illustrées d'après l'application", 18, DIM, 0.9, "r", "ra")
    d.rectangle((0, H - 6, W, H), fill=rgba(CARD2))
    d.rectangle((0, H - 6, int(W * gt / GT), H), fill=rgba(ACC))


def tick(d, x, y, s, color=OK, a=1.0, width=5):
    if a > 0:
        d.line([(x, y + s * 0.52), (x + s * 0.38, y + s * 0.88), (x + s, y + s * 0.1)], fill=rgba(color, a),
               width=width, joint="curve")


def cross(d, cx, cy, s, color=ERR, a=1.0, width=7):
    if a > 0:
        d.line([(cx - s, cy - s), (cx + s, cy + s)], fill=rgba(color, a), width=width)
        d.line([(cx - s, cy + s), (cx + s, cy - s)], fill=rgba(color, a), width=width)


def star(d, cx, cy, r, color, a=1.0, filled=True):
    if a <= 0:
        return
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    if filled:
        d.polygon(pts, fill=rgba(color, a))
    else:
        d.polygon(pts, outline=rgba(color, a), width=2)


def avatar(d, cx, cy, r, nick, a=1.0, online=None, ring=PANEL):
    if a <= 0:
        return
    col = PALETTE[sum(map(ord, nick)) % len(PALETTE)]
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rgba(col, a))
    text(d, (cx, cy + 1), nick[:1].upper(), int(r * 1.05), (255, 255, 255), a, "b", "mm")
    if online is not None:
        rr = max(5, r * 0.3)
        ox, oy = cx + r * 0.68, cy + r * 0.68
        d.ellipse((ox - rr - 3, oy - rr - 3, ox + rr + 3, oy + rr + 3), fill=rgba(ring, a))
        d.ellipse((ox - rr, oy - rr, ox + rr, oy + rr), fill=rgba(mix(DIM, OK, online), a))


def badge(d, cx, cy, n, a=1.0):
    if a <= 0:
        return
    rbox(d, (cx - 17, cy - 14, cx + 17, cy + 14), 14, BADGE, None, a)
    text(d, (cx, cy + 1), str(n), 18, (255, 255, 255), a, "b", "mm")


def bar(d, box, k, a=1.0, color=ACC, back=CARD2):
    x1, y1, x2, y2 = box
    rbox(d, box, (y2 - y1) // 2, back, None, a)
    if k > 0.005:
        rbox(d, (x1, y1, x1 + max(y2 - y1, (x2 - x1) * clamp(k)), y2), (y2 - y1) // 2, color, None, a)


def cursor(d, x, y, a=1.0):
    if a <= 0:
        return
    pts = [(x, y), (x, y + 30), (x + 8, y + 23), (x + 14, y + 36), (x + 19, y + 34), (x + 13, y + 21), (x + 23, y + 21)]
    d.polygon(pts, fill=rgba((255, 255, 255), a), outline=rgba((0, 0, 0), a))


def click_ring(d, x, y, t, when, a=1.0):
    k = (t - when) / 0.5
    if 0 <= k <= 1:
        r = 10 + 30 * k
        d.ellipse((x - r, y - r, x + r, y + r), outline=rgba(ACCL, a * (1 - k)), width=3)


def move(t, pts):
    """Position du curseur : pts = [(heure, x, y), ...] interpolés avec douceur."""
    if t <= pts[0][0]:
        return pts[0][1:]
    for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
        if t <= t1:
            k = ease((t - t0) / max(0.01, t1 - t0))
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
    return pts[-1][1:]


LOGO_CACHE = {}


def paste_logo(img, ctx, cx, cy, size, a=1.0):
    if a <= 0:
        return
    key = size
    if key not in LOGO_CACHE:
        LOGO_CACHE[key] = ctx["logo"].resize((size, size), Image.LANCZOS)
    ic = LOGO_CACHE[key]
    if a < 1.0:
        ic = ic.copy()
        ic.putalpha(ic.getchannel("A").point(lambda v: int(v * clamp(a))))
    img.paste(ic, (int(cx - size / 2), int(cy - size / 2)), ic)


def glow_paste(img, ctx, cx, cy, a, k=0.55, color=ACC):
    glow = ctx["glow"]
    img.paste(Image.new("RGB", glow.size, color), (int(cx - glow.size[0] // 2), int(cy - glow.size[1] // 2)),
              glow.point(lambda v: int(v * a * k * (1 + 0.45 * SYNC["pulse"]))))


def app_window(img, d, ctx, box, a=1.0, title="BUAKELA NGAI"):
    """Fenêtre de l'application (barre de titre + en-tête au logo)."""
    if a <= 0:
        return
    x1, y1, x2, y2 = box
    rbox(d, (x1 + 10, y1 + 16, x2 + 10, y2 + 20), 18, (0, 0, 0), None, a * 0.45)
    rbox(d, box, 16, BG, LINE, a)
    d.rounded_rectangle((x1 + 1, y1 + 1, x2 - 1, y1 + 64), 16, fill=rgba(PANEL, a))
    d.rectangle((x1 + 1, y1 + 40, x2 - 1, y1 + 64), fill=rgba(PANEL, a))
    d.line([(x1, y1 + 64), (x2, y1 + 64)], fill=rgba(LINE, a), width=1)
    paste_logo(img, ctx, x1 + 36, y1 + 32, 34, a)
    text(d, (x1 + 64, y1 + 16), "BUAKELA", 24, TXT, a, "b")
    text(d, (x1 + 64 + tw("BUAKELA ", 24, "b"), y1 + 16), "NGAI", 24, ACC, a, "b")


def pc(d, cx, cy, w, a=1.0, label="", sub="", lit=0.0):
    if a <= 0:
        return
    h = w * 0.62
    x1, y1 = cx - w / 2, cy - h / 2 - 16
    rbox(d, (x1, y1, x1 + w, y1 + h), 10, CARD2, mix(LINE, ACC, lit), a, 3)
    rbox(d, (x1 + 9, y1 + 9, x1 + w - 9, y1 + h - 9), 6, mix((20, 22, 30), (40, 34, 80), lit), None, a)
    d.polygon([(cx - 16, y1 + h), (cx + 16, y1 + h), (cx + 26, y1 + h + 22), (cx - 26, y1 + h + 22)],
              fill=rgba(CARD2, a))
    rbox(d, (cx - 52, y1 + h + 20, cx + 52, y1 + h + 30), 5, CARD2, None, a)
    text(d, (cx, y1 + h + 44), label, 24, TXT, a, "sb", "ma")
    text(d, (cx, y1 + h + 76), sub, 20, MUT, a, "r", "ma")


def phone(d, cx, cy, w, h, a=1.0, label="", sub="", lit=0.0):
    if a <= 0:
        return None
    x1, y1 = cx - w / 2, cy - h / 2
    rbox(d, (x1, y1, x1 + w, y1 + h), int(w * 0.16), CARD2, mix(LINE, ACC, lit), a, 3)
    sx1, sy1, sx2, sy2 = x1 + w * 0.07, y1 + w * 0.12, x1 + w * 0.93, y1 + h - w * 0.12
    rbox(d, (sx1, sy1, sx2, sy2), int(w * 0.09), mix(BG, (40, 34, 80), lit), None, a)
    rbox(d, (cx - w * 0.14, y1 + w * 0.045, cx + w * 0.14, y1 + w * 0.075), 4, BG, None, a)
    if label:
        text(d, (cx, y1 + h + 14), label, 24, TXT, a, "sb", "ma")
        text(d, (cx, y1 + h + 46), sub, 20, MUT, a, "r", "ma")
    return sx1, sy1, sx2, sy2


def cloud(d, cx, cy, s, color, a=1.0):
    if a <= 0:
        return
    for dx, dy, r in ((-0.42, 0.12, 0.32), (-0.05, -0.14, 0.44), (0.38, 0.08, 0.34)):
        d.ellipse((cx + (dx - r) * s, cy + (dy - r) * s, cx + (dx + r) * s, cy + (dy + r) * s), fill=rgba(color, a))
    rbox(d, (cx - 0.74 * s, cy + 0.02 * s, cx + 0.72 * s, cy + 0.44 * s), int(0.2 * s), color, None, a)


def file_icon(d, x, y, s, color=ACC, a=1.0, label=""):
    if a <= 0:
        return
    f = s * 0.28
    d.polygon([(x, y), (x + s * 0.72 - f, y), (x + s * 0.72, y + f), (x + s * 0.72, y + s), (x, y + s)],
              fill=rgba(color, a))
    d.polygon([(x + s * 0.72 - f, y), (x + s * 0.72, y + f), (x + s * 0.72 - f, y + f)], fill=rgba(mix(color, TXT, 0.5), a))
    if label:
        text(d, (x + s * 0.36, y + s * 0.62), label, int(s * 0.2), (255, 255, 255), a, "b", "mm")


def shield(d, cx, cy, s, color, a=1.0):
    if a <= 0:
        return
    pts = [(cx, cy - s), (cx + s * 0.82, cy - s * 0.62), (cx + s * 0.7, cy + s * 0.25), (cx, cy + s),
           (cx - s * 0.7, cy + s * 0.25), (cx - s * 0.82, cy - s * 0.62)]
    d.polygon(pts, fill=rgba(color, a))


# ------------------------------------------------------------------ scènes
def scene_intro(img, d, t, T, ctx):
    a = prog(t, 0.0, 1.0)
    glow_paste(img, ctx, 960, 300, a, 0.7)
    size = int(170 + 30 * a)
    paste_logo(img, ctx, 960, 300, size + int(12 * SYNC["pulse"]), a)
    w1, w2 = tw("BUAKELA ", 120, "b"), tw("NGAI", 120, "b")
    x0 = 960 - (w1 + w2) / 2
    text(d, (x0, 430 + (1 - a) * 30), "BUAKELA ", 120, TXT, a, "b")
    text(d, (x0 + w1, 430 + (1 - a) * 30), "NGAI", 120, ACC, a, "b")
    a2 = prog(t, 1.2, 0.8)
    text(d, (960, 600), "« Envoie-moi », en lingala", 40, ACCL, a2, "sb", "ma")
    a3 = prog(t, 2.0, 0.8)
    text(d, (960, 664), "Fichiers et messages entre tous vos appareils", 32, MUT, a3, "r", "ma")
    chips_centered(d, 740, ["Windows", "Linux", "Android", "Gratuit", "Sans limite de taille"], t, 3.0)
    a4 = prog(t, 6.0, 0.8)
    text(d, (960, 850), f"par {AUTHOR}", 30, ACCL, a4, "sb", "ma")


def scene_probleme(img, d, t, T, ctx):
    header(d, ctx["no"], "Le problème", "Envoyer un gros fichier,\nun casse-tête", t,
           ["Pièces jointes refusées au-delà de quelques dizaines de Mo",
            "Clé USB : il faut se voir en vrai",
            "En ligne : taille limitée ou abonnement payant"], T)
    cards = [("E-mail", "« Fichier trop volumineux »", "mail"), ("Clé USB", "Il faut se déplacer", "usb"),
             ("Stockage en ligne", "Limité… ou payant", "cloud")]
    for k, (title, sub, kind) in enumerate(cards):
        start = 1.0 + k * T * 0.2
        ac = prog(t, start, 0.6)
        if ac <= 0:
            continue
        x1, y1 = 1040 + (1 - ac) * 60, 230 + k * 220
        x2, y2 = 1800, y1 + 180
        rbox(d, (x1, y1, x2, y2), 18, CARD, LINE, ac)
        ix, iy = x1 + 90, y1 + 90
        if kind == "mail":
            rbox(d, (ix - 55, iy - 38, ix + 55, iy + 38), 8, CARD2, MUT, ac, 3)
            d.line([(ix - 55, iy - 36), (ix, iy + 6), (ix + 55, iy - 36)], fill=rgba(MUT, ac), width=3)
        elif kind == "usb":
            rbox(d, (ix - 30, iy - 50, ix + 30, iy + 30), 10, CARD2, MUT, ac, 3)
            rbox(d, (ix - 18, iy + 30, ix + 18, iy + 58), 4, MUT, None, ac)
        else:
            cloud(d, ix, iy - 8, 70, MUT, ac)
        text(d, (x1 + 180, y1 + 50), title, 34, TXT, ac, "b")
        text(d, (x1 + 180, y1 + 100), sub, 26, MUT, ac, "r")
        ax = prog(t, start + 0.9, 0.35)
        if ax > 0:
            d.ellipse((x2 - 110, y1 + 50, x2 - 30, y1 + 130), fill=rgba(ERR, ax * 0.18))
            cross(d, x2 - 70, y1 + 90, 22 * ax, ERR, ax)


DEVICES = [((1030, 290), "pc", "Mon PC", "Windows"), ((1700, 290), "pc", "Mon ami", "Linux"),
           ((1030, 770), "phone", "Mon téléphone", "Android"), ((1700, 770), "pc", "Le bureau", "Windows")]
ROUTES = [(0, 1), (0, 2), (2, 3), (1, 2), (3, 0)]


def scene_partout(img, d, t, T, ctx):
    header(d, ctx["no"], "Partout", "Entre tous\nvos appareils", t,
           ["PC → PC d'un ami", "Ordinateur → téléphone", "Téléphone → ordinateur",
            "Windows, Linux et Android"], T, wrap=560)
    center = (1365, 535)
    ac = prog(t, 0.6, 0.8)
    for k, (pos, kind, label, sub) in enumerate(DEVICES):
        a = prog(t, 0.8 + k * 0.35, 0.6)
        d.line([pos, center], fill=rgba(LINE, a), width=4)
    glow_paste(img, ctx, center[0], center[1], ac, 0.35)
    cloud(d, center[0], center[1] - 10, 110, CARD2, ac)
    text(d, (center[0], center[1] + 10), "Internet", 30, TXT, ac, "b", "mm")
    route_t = max(0.0, t - 2.5)
    ridx = int(route_t // 2.6) % len(ROUTES)
    k = (route_t % 2.6) / 2.2
    src, dst = ROUTES[ridx]
    for i, (pos, kind, label, sub) in enumerate(DEVICES):
        a = prog(t, 0.8 + i * 0.35, 0.6)
        lit = 1.0 if t > 2.5 and i in (src, dst) else 0.0
        if kind == "pc":
            pc(d, pos[0], pos[1] - 20, 190, a, label, sub, lit)
        else:
            phone(d, pos[0], pos[1] - 30, 100, 170, a, label, sub, lit)
    if t > 2.5 and k <= 1:
        p = lerp(DEVICES[src][0], center, k * 2) if k < 0.5 else lerp(center, DEVICES[dst][0], (k - 0.5) * 2)
        glow_paste(img, ctx, p[0], p[1], 0.8, 0.5)
        file_icon(d, p[0] - 20, p[1] - 26, 52, ACC, 1.0)


PEOPLE = ["Sarah", "Kevin", "Papa"]


def scene_comment(img, d, t, T, ctx):
    header(d, ctx["no"], "Comment ça marche", "Trois gestes,\net c'est parti", t,
           ["Un pseudo et une photo au premier lancement", "Choisissez une personne en ligne, cliquez sur Fichier",
            "Le destinataire accepte et choisit où enregistrer"], T, wrap=560)
    a = prog(t, 0.5, 0.7)
    box = (860, 190, 1810, 880)
    app_window(img, d, ctx, box, a)
    x1, y1, x2, y2 = box
    text(d, (x1 + 24, y1 + 88), "EN LIGNE", 16, MUT, a, "b")
    sel = t > 3.0
    for i, n in enumerate(PEOPLE):
        ry = y1 + 120 + i * 70
        if sel and i == 0:
            rbox(d, (x1 + 14, ry - 6, x1 + 260, ry + 56), 10, CARD, None, a)
            d.rectangle((x1 + 14, ry - 6, x1 + 18, ry + 56), fill=rgba(ACC, a))
        avatar(d, x1 + 56, ry + 25, 24, n, a, 1.0, CARD if sel and i == 0 else BG)
        text(d, (x1 + 96, ry + 12), n, 24, TXT, a, "r")
    d.line([(x1 + 274, y1 + 64), (x1 + 274, y2)], fill=rgba(LINE, a), width=1)
    cx1 = x1 + 300
    if sel:
        avatar(d, cx1 + 24, y1 + 110, 24, "Sarah", a)
        text(d, (cx1 + 60, y1 + 96), "Sarah", 26, TXT, a, "b")
    rbox(d, (cx1, y2 - 80, cx1 + 150, y2 - 30), 10, CARD, None, a)
    text(d, (cx1 + 75, y2 - 55), "Fichier", 22, TXT, a, "sb", "mm")
    rbox(d, (cx1 + 166, y2 - 80, x2 - 170, y2 - 30), 10, PANEL, LINE, a, 1)
    rbox(d, (x2 - 156, y2 - 80, x2 - 24, y2 - 30), 10, ACC, None, a)
    text(d, (x2 - 90, y2 - 55), "Envoyer", 22, (255, 255, 255), a, "b", "mm")
    sent = prog(t, 5.6, 0.5)
    if sent > 0:
        rbox(d, (cx1 + 150, y1 + 160, x2 - 30, y1 + 230), 14, CARD, LINE, sent)
        file_icon(d, cx1 + 170, y1 + 172, 46, ACC, sent)
        text(d, (cx1 + 224, y1 + 172), "vacances.zip — 2,4 Go", 24, TXT, sent, "sb")
        text(d, (cx1 + 224, y1 + 202), "en attente d'acceptation…", 19, MUT, sent, "r")
    dl = prog(t, 6.8, 0.5) * (1 - prog(t, 9.4, 0.4))
    if dl > 0:
        bx1, by1 = 1010, 380
        rbox(d, (bx1 + 10, by1 + 14, bx1 + 690, by1 + 304), 18, (0, 0, 0), None, dl * 0.5)
        rbox(d, (bx1, by1, bx1 + 680, by1 + 290), 18, CARD, ACC, dl, 2)
        text(d, (bx1 + 34, by1 + 30), "Chez Sarah :", 22, ACCL, dl, "sb")
        text(d, (bx1 + 34, by1 + 70), "Kevin veut vous envoyer :", 28, TXT, dl, "r")
        text(d, (bx1 + 34, by1 + 112), "vacances.zip (2,4 Go)", 30, TXT, dl, "b")
        text(d, (bx1 + 34, by1 + 160), "Accepter ?", 26, MUT, dl, "r")
        rbox(d, (bx1 + 330, by1 + 210, bx1 + 490, by1 + 262), 12, ACC, None, dl)
        text(d, (bx1 + 410, by1 + 236), "Oui", 24, (255, 255, 255), dl, "b", "mm")
        rbox(d, (bx1 + 506, by1 + 210, bx1 + 650, by1 + 262), 12, CARD2, None, dl)
        text(d, (bx1 + 578, by1 + 236), "Non", 24, TXT, dl, "sb", "mm")
    run = prog(t, 9.6, 0.4)
    if run > 0:
        k = clamp((t - 9.8) / 5.0)
        bar(d, (cx1 + 224, y1 + 236, x2 - 50, y1 + 250), k, run)
        text(d, (cx1 + 224, y1 + 260), "terminé ✔" if k >= 1 else f"{k * 100:.0f} %", 20, OK if k >= 1 else MUT,
             run, "sb")
    cx, cy = move(t, [(1.5, 1500, 760), (2.6, x1 + 150, y1 + 140), (4.2, x1 + 150, y1 + 140), (5.2, cx1 + 70, y2 - 60),
                      (7.4, cx1 + 70, y2 - 60), (8.6, 1010 + 400, 380 + 236), (10.5, 1010 + 400, 380 + 236),
                      (11.5, 1700, 900)])
    for when, (px, py) in ((2.8, (x1 + 150, y1 + 140)), (5.3, (cx1 + 70, y2 - 60)), (8.8, (1410, 616))):
        click_ring(d, px, py, t, when, a)
    cursor(d, cx, cy, a * (1 - prog(t, 11.0, 0.5)))


def scene_taille(img, d, t, T, ctx):
    header(d, ctx["no"], "Aucune limite", "Même 100 Go,\nsans limite", t,
           ["Vitesse et temps restant affichés", "Connexion rapide : ça va vite",
            "Connexion lente : plus long, mais ça arrive"], T, wrap=560)
    a = prog(t, 0.5, 0.7)
    x1, y1, x2 = 960, 230, 1800
    rbox(d, (x1, y1, x2, y1 + 280), 22, CARD, LINE, a)
    file_icon(d, x1 + 40, y1 + 40, 96, ACC, a, "4K")
    text(d, (x1 + 160, y1 + 44), "film-famille-4K.mkv", 36, TXT, a, "b")
    text(d, (x1 + 160, y1 + 94), "100 Go", 28, ACCL, a, "sb")
    k = clamp((t - 1.5) / max(1, T - 3)) * 0.82
    bar(d, (x1 + 40, y1 + 170, x2 - 40, y1 + 196), k, a)
    left = (1 - k) * 100 * 1024 / 112 / 60
    text(d, (x1 + 40, y1 + 214), f"{k * 100:.0f} %  —  {k * 100:.0f} Go / 100 Go  —  112 Mo/s, reste {left:.0f} min",
         24, MUT, a, "r")
    rows = [("Fibre", "très rapide", 1.0, OK), ("Wi-Fi", "rapide", 0.55, ACC), ("4G", "plus lent, mais ça arrive", 0.22, WARN)]
    for i, (name, sub, speed, col) in enumerate(rows):
        ar = prog(t, 2.5 + i * 0.8, 0.6)
        yy = y1 + 340 + i * 120
        rbox(d, (x1, yy, x2, yy + 100), 18, CARD, None, ar)
        text(d, (x1 + 34, yy + 22), name, 30, TXT, ar, "b")
        text(d, (x1 + 34, yy + 60), sub, 21, MUT, ar, "r")
        kk = clamp((t - 3.0 - i * 0.8) * speed / 6)
        bar(d, (x1 + 330, yy + 40, x2 - 40, yy + 60), kk, ar, col)


def scene_pause(img, d, t, T, ctx):
    header(d, ctx["no"], "Pause et reprise", "La connexion coupe ?\nRien n'est perdu", t,
           ["L'envoi se met en pause", "Il repart tout seul au retour de votre ami",
            "À l'octet près, même après un redémarrage"], T, wrap=560)
    a = prog(t, 0.5, 0.7)
    x1, y1, x2 = 960, 280, 1800
    rbox(d, (x1, y1, x2, y1 + 420), 24, CARD, LINE, a)
    off_k = prog(t, 4.0, 0.5) * (1 - prog(t, 8.5, 0.5))
    avatar(d, x1 + 80, y1 + 90, 42, "Sarah", a, 1 - off_k, CARD)
    text(d, (x1 + 150, y1 + 54), "→ Sarah : sauvegarde-photos.zip", 30, TXT, a, "b")
    text(d, (x1 + 150, y1 + 98), "Sarah est hors ligne" if off_k > 0.5 else "Sarah est en ligne", 24,
         mix(OK, DIM, off_k), a, "sb")
    p1 = clamp((t - 1.0) / 3.0) * 0.62
    p2 = clamp((t - 9.2) / 3.5) * 0.38
    k = p1 + p2
    paused = off_k > 0.5 or (t > 4.0 and t < 9.2)
    col = WARN if paused else (OK if k >= 0.999 else ACC)
    bar(d, (x1 + 50, y1 + 200, x2 - 50, y1 + 232), k, a, col)
    if t > 4.0:
        mx = x1 + 50 + (x2 - x1 - 100) * 0.62
        d.line([(mx, y1 + 188), (mx, y1 + 244)], fill=rgba(TXT, a * 0.7), width=3)
        text(d, (mx, y1 + 254), "reprise ici", 20, MUT, a * prog(t, 8.8, 0.5), "r", "ma")
    if t < 4.0:
        msg, mc = f"{k * 100:.0f} %  — envoi en cours…", MUT
    elif t < 9.2:
        msg, mc = "En pause — reprise automatique dès le retour de Sarah", WARN
    elif k < 0.999:
        msg, mc = f"Reprise à 62 %  →  {k * 100:.0f} %", ACCL
    else:
        msg, mc = "terminé ✔  — fichier complet, rien à recommencer", OK
    text(d, (x1 + 50, y1 + 300), msg, 25, mc, a, "sb")
    pa = prog(t, 4.2, 0.4) * (1 - prog(t, 8.8, 0.4))
    if pa > 0:
        cx, cy = x2 - 110, y1 + 90
        d.ellipse((cx - 44, cy - 44, cx + 44, cy + 44), fill=rgba(WARN, pa * 0.2))
        rbox(d, (cx - 18, cy - 22, cx - 6, cy + 22), 3, WARN, None, pa)
        rbox(d, (cx + 6, cy - 22, cx + 18, cy + 22), 3, WARN, None, pa)


def scene_chat(img, d, t, T, ctx):
    header(d, ctx["no"], "Messagerie", "Discutez\nen direct", t,
           ["Bulles claires et notifications", "Pastille rouge : messages non lus", "Une coche : envoyé. Deux : vu."], T,
           wrap=560)
    a = prog(t, 0.5, 0.7)
    box = (860, 190, 1810, 880)
    app_window(img, d, ctx, box, a)
    x1, y1, x2, y2 = box
    for i, n in enumerate(["Sarah", "Kevin", "Papa"]):
        ry = y1 + 110 + i * 70
        if i == 0:
            rbox(d, (x1 + 14, ry - 6, x1 + 260, ry + 56), 10, CARD, None, a)
        avatar(d, x1 + 56, ry + 25, 24, n, a, 1.0, CARD if i == 0 else BG)
        text(d, (x1 + 96, ry + 12), n, 24, TXT, a, "b" if i == 1 else "r")
        if i == 1:
            badge(d, x1 + 236, ry + 25, 2, a * prog(t, 2.0, 0.4))
    d.line([(x1 + 274, y1 + 64), (x1 + 274, y2)], fill=rgba(LINE, a), width=1)
    msgs = [(False, "Salut ! Tu as reçu les photos ?", 1.2), (True, "Oui, merci ! Elles sont superbes", 2.6),
            (False, "Je t'envoie la vidéo ce soir", 4.0), (True, "Parfait, à tout à l'heure", 5.4)]
    y = y1 + 100
    for mine, s, when in msgs:
        am = prog(t, when, 0.5)
        if am <= 0:
            continue
        w = tw(s, 24) + 40
        bx = x2 - 40 - w if mine else x1 + 300
        rbox(d, (bx, y + (1 - am) * 20, bx + w, y + 56 + (1 - am) * 20), 16, ACC if mine else BUBBLE, None, am)
        text(d, (bx + 20, y + 14 + (1 - am) * 20), s, 24, (255, 255, 255) if mine else TXT, am, "r")
        if mine:
            seen = t > when + 2.2
            mark = "✓✓ Vu" if seen else "✓"
            text(d, (bx + w, y + 64), f"18:4{int(when)}  {mark}", 18, ACCL if seen else MUT, am, "sym", "ra")
        y += 100
    ta = prog(t, 7.0, 0.5) * (1 - prog(t, T - 1.2, 0.5))
    if ta > 0:
        tx1, ty1 = 1420 + (1 - ta) * 120, 900
        rbox(d, (tx1 + 6, ty1 + 10, tx1 + 466, ty1 + 120), 16, (0, 0, 0), None, ta * 0.4)
        rbox(d, (tx1, ty1, tx1 + 460, ty1 + 110), 16, CARD, ACC, ta)
        avatar(d, tx1 + 58, ty1 + 55, 32, "Kevin", ta)
        text(d, (tx1 + 108, ty1 + 24), "Kevin", 24, TXT, ta, "b")
        text(d, (tx1 + 108, ty1 + 60), "On se voit ce soir ?", 22, MUT, ta, "r")


FRIENDS_LIST = ["Sarah", "Kevin", "Papa", "Maman", "Junior", "Grâce", "Patrick", "Ruth"]
FAV = ["Sarah", "Papa", "Maman"]


def scene_amis(img, d, t, T, ctx):
    header(d, ctx["no"], "Amis ou tout le monde", "Retrouvez vite\nvos proches", t,
           ["Barre de recherche par surnom", "L'étoile ajoute un ami", "Bascule : Amis ou Tout le monde",
            "Sans amis : tout le monde s'affiche"], T, wrap=560)
    a = prog(t, 0.5, 0.7)
    x1, y1, x2, y2 = 1060, 160, 1700, 930
    rbox(d, (x1 + 10, y1 + 16, x2 + 10, y2 + 20), 18, (0, 0, 0), None, a * 0.45)
    rbox(d, (x1, y1, x2, y2), 18, PANEL, LINE, a)
    text(d, (x1 + 30, y1 + 28), "EN LIGNE", 18, MUT, a, "b")
    text(d, (x2 - 30, y1 + 28), "⟳ Actualiser", 18, ACC, a, "sym", "ra")
    query = ""
    if 8.5 < t < 11.5:
        query = "ma"[:int(clamp((t - 8.5) / 0.6) * 2)]
    rbox(d, (x1 + 24, y1 + 66, x2 - 24, y1 + 116), 10, BG, ACC if query else LINE, a, 2)
    text(d, (x1 + 44, y1 + 78), query or "rechercher un surnom", 22, TXT if query else DIM, a, "r")
    friends_view = t > 6.0
    for k, (label, key) in enumerate((("★ Amis", True), ("Tout le monde", False))):
        on = friends_view == key
        bx = x1 + 24 + k * 300
        rbox(d, (bx, y1 + 136, bx + 288, y1 + 184), 10, ACC if on else CARD, None, a)
        text(d, (bx + 144, y1 + 160), label, 22, (255, 255, 255) if on else MUT, a, "sym", "mm")
    names = [n for n in FRIENDS_LIST if (not friends_view or n in FAV) and (not query or query in n.lower())]
    starred = {n for i, n in enumerate(FAV) if t > 3.0 + i * 0.7}
    for i, n in enumerate(names):
        ry = y1 + 214 + i * 82
        rbox(d, (x1 + 20, ry, x2 - 20, ry + 70), 12, CARD, None, a)
        avatar(d, x1 + 64, ry + 35, 25, n, a, 1.0, CARD)
        text(d, (x1 + 106, ry + 20), n, 25, TXT, a, "r")
        on = n in starred
        star(d, x2 - 62, ry + 35, 17, ACC if on else MUT, a, filled=on)
        if n in FAV and 3.0 + FAV.index(n) * 0.7 <= t <= 3.6 + FAV.index(n) * 0.7:
            click_ring(d, x2 - 62, ry + 35, t, 3.0 + FAV.index(n) * 0.7, a)


def scene_android(img, d, t, T, ctx):
    header(d, ctx["no"], "Sur Android", "Dans votre\npoche", t,
           ["Mêmes personnes, mêmes discussions", "Fichiers reçus dans Téléchargements", "Connecté même écran éteint",
            "Sur téléphone, passage par le serveur : un peu plus lent"], T, wrap=600)
    a = prog(t, 0.5, 0.7)
    scr = phone(d, 1380, 540, 440, 860, a, lit=0.0)
    if not scr:
        return
    sx1, sy1, sx2, sy2 = scr
    paste_logo(img, ctx, sx1 + 40, sy1 + 44, 36, a)
    text(d, (sx1 + 70, sy1 + 28), "BUAKELA", 22, TXT, a, "b")
    text(d, (sx1 + 70 + tw("BUAKELA ", 22, "b"), sy1 + 28), "NGAI", 22, ACC, a, "b")
    text(d, (sx1 + 22, sy1 + 84), "● Connecté", 18, OK, a, "sb")
    rbox(d, (sx1 + 18, sy1 + 118, sx2 - 18, sy1 + 162), 10, CARD, None, a)
    text(d, (sx1 + 36, sy1 + 128), "rechercher un surnom", 19, DIM, a, "r")
    for k, (label, on) in enumerate((("★ Amis", False), ("Tout le monde", True))):
        bx = sx1 + 18 + k * ((sx2 - sx1 - 42) / 2 + 6)
        rbox(d, (bx, sy1 + 176, bx + (sx2 - sx1 - 42) / 2, sy1 + 216), 10, ACC if on else CARD, None, a)
        text(d, (bx + (sx2 - sx1 - 42) / 4, sy1 + 196), label, 18, (255, 255, 255) if on else MUT, a, "sym", "mm")
    for i, n in enumerate(["Kevin", "Sarah", "Papa"]):
        ry = sy1 + 236 + i * 74
        avatar(d, sx1 + 50, ry + 30, 26, n, a, 1.0, BG)
        text(d, (sx1 + 92, ry + 16), n, 23, TXT, a, "b" if i == 0 else "r")
        if i == 0:
            badge(d, sx2 - 70, ry + 30, 1, a * prog(t, 3.0, 0.4))
        star(d, sx2 - 30, ry + 30, 13, ACC if i == 1 else MUT, a, filled=i == 1)
    ra = prog(t, 5.0, 0.5)
    if ra > 0:
        ry = sy1 + 480
        text(d, (sx1 + 22, ry), "TRANSFERTS", 17, MUT, ra, "b")
        rbox(d, (sx1 + 18, ry + 34, sx2 - 18, ry + 170), 14, CARD, None, ra)
        text(d, (sx1 + 36, ry + 50), "← Kevin : photos-mariage.zip", 20, TXT, ra, "b")
        k = clamp((t - 5.5) / 5.0)
        bar(d, (sx1 + 36, ry + 92, sx2 - 36, ry + 104), k, ra, OK if k >= 1 else ACC)
        text(d, (sx1 + 36, ry + 120), "dans Téléchargements/BUAKELA NGAI ✔" if k >= 1 else f"{k * 100:.0f} %  —  via le serveur",
             17, OK if k >= 1 else MUT, ra, "sb" if k >= 1 else "r")
    na = prog(t, 2.5, 0.5) * (1 - prog(t, 6.5, 0.5))
    if na > 0:
        ny = sy1 + 8 + (1 - na) * -60
        rbox(d, (sx1 + 10, ny, sx2 - 10, ny + 92), 16, CARD2, ACC, na)
        avatar(d, sx1 + 52, ny + 46, 24, "Kevin", na)
        text(d, (sx1 + 88, ny + 18), "Kevin", 20, TXT, na, "b")
        text(d, (sx1 + 88, ny + 48), "Je t'envoie les photos !", 19, MUT, na, "r")


def scene_securite(img, d, t, T, ctx):
    header(d, ctx["no"], "Sécurité", "Votre machine\nreste la vôtre", t,
           ["Rien n'est reçu sans votre accord", "Alerte avant de recevoir un programme",
            "Noms de fichiers déguisés démasqués", "Mises à jour uniquement depuis la source officielle",
            "Aucun fichier reçu n'est ouvert tout seul"], T, wrap=600)
    a = prog(t, 0.6, 0.8)
    cx, cy = 1390, 400
    glow_paste(img, ctx, cx, cy, a, 0.5)
    shield(d, cx, cy, 170 * (0.8 + 0.2 * a), ACC, a)
    shield(d, cx, cy, 140 * (0.8 + 0.2 * a), mix(ACC, BG, 0.25), a)
    tick(d, cx - 58, cy - 50, 116, (255, 255, 255), prog(t, 1.4, 0.5), 12)
    wa = prog(t, 4.0, 0.6)
    if wa > 0:
        x1, y1 = 1020, 640
        rbox(d, (x1, y1, x1 + 740, y1 + 250), 18, CARD, WARN, wa, 2)
        d.polygon([(x1 + 70, y1 + 40), (x1 + 110, y1 + 110), (x1 + 30, y1 + 110)], fill=rgba(WARN, wa))
        text(d, (x1 + 70, y1 + 88), "!", 34, BG, wa, "b", "mm")
        text(d, (x1 + 140, y1 + 36), "Kevin veut vous envoyer :", 24, MUT, wa, "r")
        text(d, (x1 + 140, y1 + 72), "photo.jpg.exe", 30, TXT, wa, "b")
        text(d, (x1 + 140, y1 + 120), "C'est un PROGRAMME. Ne l'ouvrez que si vous", 22, WARN, wa, "sb")
        text(d, (x1 + 140, y1 + 150), "connaissez et attendiez ce fichier.", 22, WARN, wa, "sb")
        rbox(d, (x1 + 440, y1 + 190, x1 + 580, y1 + 234), 10, CARD2, None, wa)
        text(d, (x1 + 510, y1 + 212), "Oui", 21, TXT, wa, "sb", "mm")
        rbox(d, (x1 + 594, y1 + 190, x1 + 716, y1 + 234), 10, ACC, None, wa)
        text(d, (x1 + 655, y1 + 212), "Non", 21, (255, 255, 255), wa, "b", "mm")


def scene_maj(img, d, t, T, ctx):
    header(d, ctx["no"], "Toujours à jour", "Gratuit, et mis\nà jour tout seul", t,
           ["Windows et Linux : automatique", "Android : un bandeau propose la mise à jour",
            "Sans compte, sans publicité"], T, wrap=560)
    a = prog(t, 0.6, 0.7)
    rx1, ry1 = 1090, 200
    rbox(d, (rx1, ry1, rx1 + 600, ry1 + 130), 20, CARD, ACC, a, 2)
    paste_logo(img, ctx, rx1 + 70, ry1 + 65, 64, a)
    text(d, (rx1 + 124, ry1 + 30), "Nouvelle version", 30, TXT, a, "b")
    text(d, (rx1 + 124, ry1 + 76), "BUAKELA NGAI v1.4", 24, ACCL, a, "sb")
    targets = [((1090, 700), "pc", "Windows", "automatique"), ((1390, 700), "pc", "Linux", "automatique"),
               ((1690, 700), "phone", "Android", "en un toucher")]
    for i, (pos, kind, label, sub) in enumerate(targets):
        ai = prog(t, 1.4 + i * 0.4, 0.6)
        k = clamp((t - 2.4 - i * 0.9) / 1.2)
        start = (rx1 + 300, ry1 + 130)
        d.line([start, (pos[0], pos[1] - 140)], fill=rgba(LINE, ai), width=4)
        if 0 < k < 1:
            p = lerp(start, (pos[0], pos[1] - 140), k)
            glow_paste(img, ctx, p[0], p[1], 0.7, 0.4)
            d.ellipse((p[0] - 10, p[1] - 10, p[0] + 10, p[1] + 10), fill=rgba(ACCL, 1))
        done = k >= 1
        if kind == "pc":
            pc(d, pos[0], pos[1] - 40, 190, ai, label, sub, 1.0 if done else 0.0)
        else:
            phone(d, pos[0], pos[1] - 50, 100, 170, ai, label, sub, 1.0 if done else 0.0)
        if done:
            d.ellipse((pos[0] + 50, pos[1] - 170, pos[0] + 98, pos[1] - 122), fill=rgba(OK, ai))
            tick(d, pos[0] + 62, pos[1] - 158, 24, (255, 255, 255), ai, 4)


def scene_outro(img, d, t, T, ctx):
    a = prog(t, 0.0, 0.8)
    glow_paste(img, ctx, 960, 300, a, 0.65)
    paste_logo(img, ctx, 960, 300, 190 + int(12 * SYNC["pulse"]), a)
    w1, w2 = tw("BUAKELA ", 110, "b"), tw("NGAI", 110, "b")
    x0 = 960 - (w1 + w2) / 2
    text(d, (x0, 420), "BUAKELA ", 110, TXT, a, "b")
    text(d, (x0 + w1, 420), "NGAI", 110, ACC, a, "b")
    a2 = prog(t, 0.8, 0.8)
    text(d, (960, 578), "Envoie-moi. Partout.", 44, ACCL, a2, "sb", "ma")
    a3 = prog(t, 1.6, 0.8)
    text(d, (960, 680), f"Créé par {AUTHOR}", 36, TXT, a3, "b", "ma")
    text(d, (960, 738), "Gratuit  ·  Windows, Linux et Android  ·  © 2026", 24, MUT, a3, "r", "ma")
    a4 = prog(t, 2.4, 0.8)
    link = "https://github.com/triskel1990/buakela-ngai/releases/tag/v1.4.1"
    w = tw(link, 30, "sb") + 36
    chip(d, 960 - w / 2, 820 + (1 - a4) * 20, link, a4, ACC, TXT, 30, None)
    text(d, (960, 940), "Musique : « Meeting Point » — fiftysounds.com", 20, DIM, a4, "r", "ma")


# (scène, durée minimale en s) ; les voix se nomment presentation_00, _01… dans cet ordre
SCENES_DEF = [(scene_intro, 11.0), (scene_probleme, 13.0), (scene_partout, 15.0), (scene_comment, 16.0),
              (scene_taille, 14.0), (scene_pause, 16.0), (scene_chat, 13.0), (scene_amis, 14.0),
              (scene_android, 17.0), (scene_securite, 17.0), (scene_maj, 12.0), (scene_outro, 7.0)]
SCENES = [s for s, _ in SCENES_DEF]
MIN_DURATIONS = [m for _, m in SCENES_DEF]


# ------------------------------------------------------------------ fond, ambiance
def make_background():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g1 = np.exp(-(((xx - 1450) / 900) ** 2 + ((yy - 420) / 600) ** 2))
    g2 = np.exp(-(((xx - 200) / 700) ** 2 + ((yy - 1000) / 500) ** 2))
    img = np.array(BG, np.float32) + g1[..., None] * np.array([24, 18, 62], np.float32) \
        + g2[..., None] * np.array([10, 8, 30], np.float32)
    img += np.random.default_rng(3).normal(0, 1.6, (H, W, 1)).astype(np.float32)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def make_glow():
    g = Image.new("L", (700, 700), 0)
    ImageDraw.Draw(g).ellipse((200, 200, 500, 500), fill=255)
    return g.filter(ImageFilter.GaussianBlur(90))


def make_orb(color, size, strength):
    g = Image.new("L", (size, size), 0)
    ImageDraw.Draw(g).ellipse((size * 0.3, size * 0.3, size * 0.7, size * 0.7), fill=255)
    g = g.filter(ImageFilter.GaussianBlur(size * 0.12)).point(lambda v: int(v * strength))
    return Image.new("RGB", (size, size), color), g


PARTICLES = [(r.uniform(0, W), r.uniform(0, H), r.uniform(8, 28), r.uniform(1.5, 4.0), r.uniform(0, 6.28))
             for r in [np.random.default_rng(11)] for _ in range(70)]


def ambience(img, d, ctx, idx, t, gt):
    for k, (col_img, mask) in enumerate(ctx["orbs"]):
        s = mask.size[0]
        cx = W * (0.25 + 0.55 * k) + 260 * math.sin(gt * 0.11 + k * 2.1)
        cy = H * (0.75 - 0.45 * k) + 160 * math.cos(gt * 0.09 + k * 1.3)
        img.paste(col_img, (int(cx - s / 2), int(cy - s / 2)), mask)
    for x0, y0, speed, size, ph in PARTICLES:
        y = (y0 - speed * gt) % (H + 40) - 20
        x = x0 + 18 * math.sin(gt * 0.3 + ph)
        al = 0.10 + 0.30 * (0.5 + 0.5 * math.sin(gt * 1.3 + ph)) + 0.25 * SYNC["pulse"]
        d.ellipse((x - size, y - size, x + size, y + size), fill=rgba(ACCL, al))
    if 0.1 < t < 1.1 and idx > 0:  # balayage lumineux à l'ouverture de chaque scène
        k = ease((t - 0.1) / 1.0)
        bx = -400 + (W + 800) * k
        al = 0.10 * math.sin(math.pi * k)
        d.polygon([(bx, 0), (bx + 220, 0), (bx - 180, H), (bx - 400, H)], fill=rgba(ACCL, al))
        d.line([(bx + 110, 0), (bx - 290, H)], fill=rgba((255, 255, 255), al * 2.2), width=2)


def render_frame(bg, ctx, idx, t, T, gt, GT):
    SYNC["pulse"] = pulse(gt)
    img = bg.copy()
    d = ImageDraw.Draw(img, "RGBA")
    ambience(img, d, ctx, idx, t, gt)
    ctx["no"] = idx
    SCENES[idx](img, d, t, T, ctx)
    footer(d, idx, len(SCENES), gt, GT)
    k = min(1.0, t / FADE, (T - t) / FADE)
    if k < 1.0:
        arr = np.asarray(img).astype(np.float32) * max(0.0, k)
        img = Image.fromarray(arr.astype(np.uint8), "RGB")
    return img


# ------------------------------------------------------------------ voix + musique
def import_voices():
    """presentation/voix/presentation_XX.(mp3|wav|m4a) -> WAV 44,1 kHz mono."""
    missing = []
    for i in range(len(SCENES)):
        name = f"presentation_{i:02d}"
        matches = sorted(p for p in VOICE_DIR.glob(f"{name}*") if p.suffix.lower() in (".mp3", ".wav", ".m4a"))
        if len(matches) > 1:
            raise SystemExit(f"Plusieurs fichiers pour {name} : {[m.name for m in matches]}")
        dst = SCRATCH / f"voice_{i:02d}.wav"
        if not matches or SANS_VOIX:
            missing.append(name)
            with wave.open(str(dst), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(44100)
            continue
        subprocess.run([str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(matches[0]),
                        "-ac", "1", "-ar", "44100", "-sample_fmt", "s16", str(dst)], check=True)
    if missing and not SANS_VOIX and not PREVIEW:
        raise SystemExit(f"Il manque des voix dans {VOICE_DIR} : {', '.join(missing)}\n"
                         "(ajoute-les, ou lance avec --sans-voix pour un brouillon)")
    print(f"voix : {len(SCENES) - len(missing)}/{len(SCENES)}")


def load_voices():
    voices = []
    for i in range(len(SCENES)):
        with wave.open(str(SCRATCH / f"voice_{i:02d}.wav")) as w:
            voices.append((w.getparams(), w.readframes(w.getnframes())))
    return voices


def build_audio(voices, durations):
    p0 = voices[0][0]
    rate, width, ch = p0.framerate, p0.sampwidth, p0.nchannels
    frame_bytes = width * ch
    out = bytearray()
    for (_, data), dur in zip(voices, durations):
        total = int(round(dur * rate)) * frame_bytes
        chunk = bytes(int(LEAD * rate) * frame_bytes) + data
        out += chunk[:total] + bytes(max(0, total - len(chunk)))
    path = SCRATCH / "narration_full.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(out))
    return path


MUSIC_BASE_DB, MUSIC_DUCKED_DB = -8.0, -17.0
CHORDS = [(110.00, [220.00, 261.63, 329.63]), (87.31, [174.61, 220.00, 261.63]),
          (65.41, [196.00, 261.63, 329.63]), (98.00, [196.00, 246.94, 293.66])]
BPM = 104
BEAT = 60.0 / BPM
BAR = 4 * BEAT
MELODY = (0, 2, 1, 2, 0, 1, 2, 1)

# Synchro image/musique : p = durée d'un temps (s), off = 1er temps fort dans le fichier musique
SYNC = {"p": BEAT, "off": 0.0, "pulse": 0.0}


def custom_music_path():
    return next((p for p in sorted(HERE.glob("musique.*")) if p.suffix.lower() in (".mp3", ".wav", ".m4a")), None)


def analyze_music():
    """Tempo + position des temps forts de musique.* (flux spectral, recherche fine période/phase)."""
    src = custom_music_path()
    if src is None:
        return BEAT, 0.0
    sr, hop = 11025, 128
    tmp = SCRATCH / "music_analyse.wav"
    subprocess.run([str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-ac", "1", "-ar", str(sr), "-sample_fmt", "s16", str(tmp)], check=True)
    with wave.open(str(tmp)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    frames = np.lib.stride_tricks.sliding_window_view(x, 1024)[::hop] * np.hanning(1024)
    spec = np.log1p(np.abs(np.fft.rfft(frames, axis=1)) * 10)
    env = np.maximum(0, np.diff(spec, axis=0)).sum(axis=1)
    env = np.maximum(0, env - moving_avg(env, 64))
    rate = sr / hop
    times = np.arange(len(env)) / rate
    lo, hi = int(rate * 60 / 180), int(rate * 60 / 70)
    ac = [float(np.dot(env[:-lag], env[lag:])) for lag in range(lo, hi)]
    p0 = (lo + int(np.argmax(ac))) / rate
    if p0 < 60 / 150:  # préfère un tempo entre 75 et 150 BPM
        p0 *= 2 if p0 * 2 <= 60 / 75 else 1
    best = (-1.0, p0, 0.0)
    for p in np.linspace(p0 * 0.97, p0 * 1.03, 241):
        beats_n = int((times[-1] - p) / p)
        for ph in np.arange(0, p, 1 / rate):
            s = float(np.interp(ph + p * np.arange(beats_n), times, env).sum())
            if s > best[0]:
                best = (s, p, ph)
    _, p, ph = best
    beats_n = int((times[-1] - ph) / p)
    vals = np.interp(ph + p * np.arange(beats_n), times, env)
    bar_k = int(np.argmax([vals[k::4].sum() for k in range(4)]))
    off = ph + bar_k * p
    print(f"musique : {60 / p:.2f} BPM, 1er temps fort à {off:.3f} s")
    return p, off


def on_beat(x):
    """Arrondit un instant (dans la scène, qui commence sur un temps fort) au temps suivant."""
    p = SYNC["p"]
    return math.ceil(x / p - 1e-6) * p


def pulse(gt):
    p = SYNC["p"]
    k = int(gt / p + 1e-6)
    return math.exp(-(gt - k * p) * 7) * (1.0 if k % 4 == 0 else 0.55)


def synth_music(n, sr):
    """Fond rythmé original (même recette que les vidéos Fulgur)."""
    rng = np.random.default_rng(7)

    def times(dur):
        return np.arange(int(dur * sr), dtype=np.float32) / sr

    def add(track, at, sound, gain):
        s = int(at * sr)
        if s < n:
            e = min(n, s + len(sound))
            track[s:e] += gain * sound[:e - s]

    def pluck(f, dur=0.32, decay=11.0):
        x = times(dur)
        w_ = np.sin(2 * np.pi * f * x) + 0.45 * np.sin(4 * np.pi * f * x) + 0.2 * np.sin(6 * np.pi * f * x)
        return w_ * np.exp(-x * decay) * np.minimum(1.0, x / 0.004)

    x = times(0.32)
    kick = np.sin(2 * np.pi * np.cumsum(48 + 105 * np.exp(-x * 32)) / sr) * np.exp(-x * 11)
    x = times(0.22)
    noise = np.convolve(np.diff(rng.normal(0, 1, len(x) + 1)), np.ones(5) / 5, "same")
    clap = noise * (np.exp(-x * 24) + 0.7 * np.exp(-np.abs(x - 0.012) * 400))
    x = times(0.07)
    hat = 0.28 * np.diff(rng.normal(0, 1, len(x) + 2), n=2) * np.exp(-x * 75)
    drums, bass, chords, lead = (np.zeros(n, np.float32) for _ in range(4))
    for b in range(int(math.ceil(n / sr / BAR))):
        t0 = b * BAR
        root, notes = CHORDS[b % len(CHORDS)]
        intro = b < 2
        x = times(BAR + 0.1)
        pad = sum(np.sin(2 * np.pi * f * x) + np.sin(2 * np.pi * f * 1.004 * x) for f in notes)
        add(chords, t0, pad * np.minimum(1.0, np.minimum(x / 0.08, (BAR + 0.1 - x) / 0.1)), 0.032)
        stab = sum(pluck(f, 0.25, 15.0) for f in notes)
        for beat in range(4):
            tb = t0 + beat * BEAT
            if not intro and b % 16 != 15:
                add(drums, tb, kick, 0.9)
            if not intro and beat in (1, 3):
                add(drums, tb, clap, 0.5)
            if b >= 1:
                add(drums, tb + BEAT / 2, hat, 0.38)
                add(bass, tb, pluck(root, BEAT * 0.48, 5.0), 0.30)
                add(bass, tb + BEAT / 2, pluck(root * 2, BEAT * 0.45, 7.0), 0.2)
            if beat > 0:
                add(chords, tb + BEAT / 2, stab, 0.055)
        if intro or b % 8 >= 4:
            for j, idx in enumerate(MELODY):
                add(lead, t0 + j * BEAT / 2, pluck(notes[idx] * 2), 0.10)
    dl = int(0.75 * BEAT * sr)
    for track in (chords, lead):
        track[dl:] += 0.3 * track[:-dl].copy()
    out = np.tanh(1.1 * (drums + bass + chords + lead)).astype(np.float32)
    return out / (np.max(np.abs(out)) + 1e-9)


def load_custom_music(n, sr):
    src = custom_music_path()
    if src is None:
        return None
    tmp = SCRATCH / "music_custom.wav"
    subprocess.run([str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-ac", "1", "-ar", str(sr), "-sample_fmt", "s16", str(tmp)], check=True)
    with wave.open(str(tmp)) as w:
        m = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    m = m[int(SYNC["off"] * sr):]  # le 1er temps fort de la musique tombe à t = 0 de la vidéo
    bar_n = int(4 * SYNC["p"] * sr)
    m = m[:max(1, len(m) // bar_n) * bar_n]  # boucle sur des mesures entières : le rythme ne glisse pas
    xf = int(0.05 * sr)
    m[:xf] *= np.linspace(0, 1, xf)
    m[-xf:] *= np.linspace(1, 0, xf)
    print(f"musique personnalisée : {src.name}")
    return np.tile(m, int(np.ceil(n / len(m))))[:n] / (np.max(np.abs(m)) + 1e-9)


def moving_avg(x, win):
    c = np.cumsum(np.concatenate([[0.0], x]))
    out = (c[win:] - c[:-win]) / win
    return np.concatenate([np.full(win // 2, out[0]), out, np.full(len(x) - len(out) - win // 2, out[-1])])


def mix_music(voice_path):
    with wave.open(str(voice_path)) as w:
        sr = w.getframerate()
        v = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    n = len(v)
    m = load_custom_music(n, sr)
    if m is None:
        m = synth_music(n, sr)
    level = moving_avg(np.abs(v).astype(np.float64), int(0.25 * sr))
    talking = moving_avg((level > 0.02).astype(np.float64), int(0.6 * sr))

    def rms(x):
        return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0

    speech = talking > 0.5
    voice = rms(v[speech]) or 0.1  # brouillon sans voix : niveau de référence
    unit = voice / (rms(m) + 1e-9)
    base, ducked = unit * 10 ** (MUSIC_BASE_DB / 20), unit * 10 ** (MUSIC_DUCKED_DB / 20)
    gain = base - (base - ducked) * np.clip(talking * 1.5, 0, 1)
    t = np.arange(n) / sr
    fade = np.minimum(1.0, np.minimum(t / 1.2, (n / sr - t) / 4.0))
    out = v + m * gain * fade
    out /= max(1.0, np.max(np.abs(out)) / 0.97)
    path = SCRATCH / "final_mix.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((out * 32767).astype(np.int16).tobytes())
    return path


# ------------------------------------------------------------------ principal
def main():
    SCRATCH.mkdir(parents=True, exist_ok=True)
    import_voices()
    voices = load_voices()
    durations = [max(MIN_DURATIONS[i], LEAD + len(v[1]) / (v[0].framerate * v[0].sampwidth * v[0].nchannels) + TAIL)
                 for i, v in enumerate(voices)]
    SYNC["p"], SYNC["off"] = analyze_music()
    bar = 4 * SYNC["p"]
    ends = np.cumsum([math.ceil(x / bar - 1e-6) * bar for x in durations])  # chaque scène = mesures entières
    frames = np.round(ends * FPS).astype(int)
    durations = list(np.diff(np.concatenate([[0], frames])) / FPS)  # pas de dérive cumulée
    GT = sum(durations)
    bg = make_background()
    ctx = {"logo": Image.open(ROOT / "assets" / "logo.png").convert("RGBA"), "glow": make_glow(),
           "orbs": [make_orb(ACC, 900, 0.22), make_orb((168, 85, 247), 760, 0.16)]}
    starts = np.cumsum([0] + durations[:-1])
    if PREVIEW:
        for spec in PREVIEW.split(","):
            s, sec = spec.split(":")
            s, sec = int(s), float(sec)
            render_frame(bg, ctx, s, sec, durations[s], starts[s] + sec, GT).save(SCRATCH / f"apercu_{s:02d}_{sec:05.1f}.png")
        print("aperçus ok", [round(x, 2) for x in durations], round(GT, 2))
        return
    audio = mix_music(build_audio(voices, durations))
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(audio), "-c:v", "libopenh264", "-b:v", "7M", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(OUT)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = 0
    for idx, T in enumerate(durations):
        for f in range(int(round(T * FPS))):
            t = f / FPS
            proc.stdin.write(render_frame(bg, ctx, idx, t, T, starts[idx] + t, GT).tobytes())
            n += 1
        print(f"scène {idx} terminée ({n} images)", flush=True)
    proc.stdin.close()
    proc.wait()
    print("fini :", OUT, "code", proc.returncode, "images", n, "durée", round(GT, 2), "s")


if __name__ == "__main__":
    main()
