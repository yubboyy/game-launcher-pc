"""Buat ikon launcher (gamepad.png + gamepad.ico) dari icon_source.png.

Latar putih di LUAR garis controller dibuat transparan (flood fill dari tepi),
badan controller yang putih tetap utuh, lalu ditaruh di atas kotak biru membulat.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

D = Path(__file__).resolve().parent
S = 1024


def cut_background(img):
    img = img.convert("RGB")
    w, h = img.size
    marker = (255, 0, 255)
    work = img.copy()
    for xy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        if sum(work.getpixel(xy)) > 600:              # hanya titik tepi yang putih
            ImageDraw.floodfill(work, xy, marker, thresh=60)
    mask = Image.new("L", (w, h), 255)
    mp, wp = mask.load(), work.load()
    for y in range(h):
        for x in range(w):
            if wp[x, y] == marker:
                mp[x, y] = 0
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.6))  # rapikan tepi JPEG
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out.crop(out.getbbox())


def blue_tile():
    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / S
        gd.line([(0, y), (S, y)], fill=(int(32 - 12 * t), int(110 - 60 * t), int(245 - 95 * t), 255))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([36, 36, S - 36, S - 36], radius=220, fill=255)
    tile.paste(grad, (0, 0), mask)
    # kilau halus di bagian atas
    shine = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse([-200, -620, S + 200, 380], fill=(255, 255, 255, 28))
    tile.alpha_composite(Image.composite(shine, Image.new("RGBA", (S, S)), mask))
    return tile


def main():
    src = Image.open(D / "icon_source.png")
    pad = cut_background(src)
    target_w = int(S * 0.80)
    scale = target_w / pad.width
    pad = pad.resize((target_w, int(pad.height * scale)), Image.LANCZOS)
    tile = blue_tile()
    # bayangan lembut agar controller "mengambang"
    shadow = Image.new("RGBA", pad.size, (0, 0, 0, 0))
    shadow.putalpha(pad.getchannel("A").point(lambda a: int(a * 0.35)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    x, y = (S - pad.width) // 2, (S - pad.height) // 2
    tile.alpha_composite(shadow, (x, y + 18))
    tile.alpha_composite(pad, (x, y))
    tile.resize((256, 256), Image.LANCZOS).save(D / "gamepad.png")
    tile.resize((256, 256), Image.LANCZOS).save(D / "gamepad.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon ok")


if __name__ == "__main__":
    main()
