"""Photo de profil : recadrée en rond, 80 px, PNG en base64 (petit message réseau)."""
import base64
import io
from pathlib import Path

AVATAR_FILE = Path.home() / ".buakela_ngai_avatar.png"
SIZE = 80


def make_avatar(src_path):
    """Image choisie par l'utilisateur -> PNG rond en base64 (lève OSError si l'image est illisible)."""
    from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
    try:
        with Image.open(src_path) as im:
            big = ImageOps.fit(ImageOps.exif_transpose(im).convert("RGBA"), (SIZE * 4, SIZE * 4))
    except (UnidentifiedImageError, ValueError) as e:
        raise OSError(f"image illisible : {e}") from e
    mask = Image.new("L", big.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big.size[0] - 1, big.size[1] - 1), fill=255)
    big.putalpha(mask)
    buf = io.BytesIO()
    big.resize((SIZE, SIZE), Image.LANCZOS).save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def load_avatar():
    try:
        return base64.b64encode(AVATAR_FILE.read_bytes()).decode()
    except OSError:
        return None


def save_avatar(b64):
    if b64:
        AVATAR_FILE.write_bytes(base64.b64decode(b64))
    else:
        AVATAR_FILE.unlink(missing_ok=True)
