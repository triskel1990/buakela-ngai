"""Génère le logo BUAKELA NGAI (lingala : « envoie-moi ») : bulle de discussion + avion en papier qui arrive.
Usage : python make_logo.py  ->  assets/logo.png (512 px) et assets/logo.ico (icône de l'exe)."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024  # dessin en grand puis réduction = bords lisses
OUT = Path(__file__).parent / "assets"


def gradient(size, top, bottom):
    g = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / (size - 1)
        g.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return g.resize((size, size))


def logo():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=230, fill=255)
    img.paste(gradient(S, (0x8B, 0x7C, 0xFF), (0x4B, 0x3B, 0xD6)), (0, 0), mask)
    d = ImageDraw.Draw(img)
    # bulle de discussion blanche (la messagerie), queue en bas à gauche
    d.rounded_rectangle((170, 200, 854, 730), radius=150, fill="white")
    d.polygon([(260, 660), (420, 700), (230, 860)], fill="white")
    # avion en papier violet qui arrive vers soi (« envoie-moi »)
    v, dark = (0x7B, 0x6C, 0xFF), (0x4B, 0x3B, 0xD6)
    d.polygon([(330, 470), (700, 320), (560, 610)], fill=v)
    d.polygon([(330, 470), (480, 500), (700, 320)], fill=dark)
    d.polygon([(480, 500), (500, 590), (560, 610), (700, 320)], fill=v)
    d.polygon([(480, 500), (500, 590), (530, 540)], fill=dark)
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    big = logo()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "logo.png")
    big.resize((36, 36), Image.LANCZOS).save(OUT / "logo_36.png")  # en-tête de la fenêtre
    big.resize((256, 256), Image.LANCZOS).save(OUT / "logo.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    res = Path(__file__).parent / "android" / "app" / "src" / "main" / "res"
    for name, px in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        (res / f"mipmap-{name}").mkdir(parents=True, exist_ok=True)
        big.resize((px, px), Image.LANCZOS).save(res / f"mipmap-{name}" / "ic_launcher.png")
    print("assets/logo.png + assets/logo.ico + icônes Android")
