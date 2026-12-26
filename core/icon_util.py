from PIL import Image, ImageDraw

from .config import APPDATA_DIR


def make_icon_file():
    APPDATA_DIR.mkdir(parents=True, exist_ok=True)
    p = APPDATA_DIR / "icon.ico"
    if not p.exists():
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(47, 111, 237, 255))
        d.polygon([(24, 17), (24, 47), (49, 32)], fill=(255, 255, 255, 255))
        img.save(p, format="ICO", sizes=[(64, 64), (32, 32), (16, 16)])
    return str(p)


def make_icon_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(47, 111, 237, 255))
    d.polygon([(24, 17), (24, 47), (49, 32)], fill=(255, 255, 255, 255))
    return img
