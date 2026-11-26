"""Buat ikon launcher (gamepad.png + gamepad.ico) dari icon_source.png di atas latar biru."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

D = Path(__file__).resolve().parent
S = 1024

# latar transparan: hanya gambar controller yang terlihat
icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))

# controller piksel: diperbesar dengan NEAREST agar piksel tetap tajam
ctrl = Image.open(D / "icon_source.png").convert("RGBA")
tw = int(S * 0.96)
th = round(ctrl.height * tw / ctrl.width)
ctrl = ctrl.resize((tw, th), Image.NEAREST)
x, y = (S - tw) // 2, (S - th) // 2

# bayangan lembut di bawah controller
shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
sh = Image.new("RGBA", ctrl.size, (0, 0, 0, 110))
shadow.paste(sh, (x, y + 14), ctrl)
shadow = shadow.filter(ImageFilter.GaussianBlur(14))
icon.alpha_composite(shadow)
icon.alpha_composite(ctrl, (x, y))

png = icon.resize((256, 256), Image.LANCZOS)
png.save(D / "gamepad.png")
icon.resize((512, 512), Image.LANCZOS).save(D / "gamepad_512.png")
png.save(D / "gamepad.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon ok")
