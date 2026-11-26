"""Buat ikon launcher (gamepad.png + gamepad.ico) dari icon_source.png di atas latar biru."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

D = Path(__file__).resolve().parent
S = 1024

# latar: kotak membulat dengan gradasi biru (ala PlayStation)
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
top, bottom = (24, 128, 255), (0, 62, 170)
for y in range(S):
    t = y / (S - 1)
    gd.line([(0, y), (S, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([24, 24, S - 24, S - 24], radius=220, fill=255)
icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
icon.paste(grad, (0, 0), mask)

# kilau halus di bagian atas
shine = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(shine).ellipse([-200, -620, S + 200, 380], fill=(255, 255, 255, 38))
icon.alpha_composite(Image.composite(shine, Image.new("RGBA", (S, S)), mask))

# controller piksel: diperbesar dengan NEAREST agar piksel tetap tajam
ctrl = Image.open(D / "icon_source.png").convert("RGBA")
tw = int(S * 0.80)
th = round(ctrl.height * tw / ctrl.width)
ctrl = ctrl.resize((tw, th), Image.NEAREST)
x, y = (S - tw) // 2, (S - th) // 2 + 10

# bayangan lembut di bawah controller
shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
sh = Image.new("RGBA", ctrl.size, (0, 20, 60, 150))
shadow.paste(sh, (x, y + 26), ctrl)
shadow = shadow.filter(ImageFilter.GaussianBlur(22))
icon.alpha_composite(Image.composite(shadow, Image.new("RGBA", (S, S)), mask))
icon.alpha_composite(ctrl, (x, y))

png = icon.resize((256, 256), Image.LANCZOS)
png.save(D / "gamepad.png")
icon.resize((512, 512), Image.LANCZOS).save(D / "gamepad_512.png")
png.save(D / "gamepad.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon ok")
