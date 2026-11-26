from PIL import Image, ImageDraw
from pathlib import Path
D = Path(__file__).resolve().parent
S = 1024
im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
bg = Image.new("RGBA", (S, S)); bd = ImageDraw.Draw(bg)
for y in range(S):
    t = y / S
    bd.line([(0, y), (S, y)], fill=(int(20 + 10 * t), int(90 - 50 * t), int(240 - 120 * t), 255))
m = Image.new("L", (S, S), 0); ImageDraw.Draw(m).rounded_rectangle([40, 40, S - 40, S - 40], radius=230, fill=255)
im.paste(bg, (0, 0), m)
W = (245, 248, 255, 255)
d.rounded_rectangle([200, 330, 824, 600], radius=135, fill=W)
d.ellipse([170, 380, 450, 800], fill=W); d.ellipse([574, 380, 854, 800], fill=W)
B = (25, 70, 200, 255)
d.rounded_rectangle([272, 435, 402, 475], radius=10, fill=B); d.rounded_rectangle([317, 390, 357, 520], radius=10, fill=B)
for cx, cy in [(700, 405), (700, 505), (650, 455), (750, 455)]:
    d.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=B)
G = (120, 140, 190, 255)
d.rounded_rectangle([455, 420, 500, 440], radius=10, fill=G); d.rounded_rectangle([524, 420, 569, 440], radius=10, fill=G)
for cx, cy in [(420, 560), (604, 560)]:
    d.ellipse([cx - 50, cy - 50, cx + 50, cy + 50], fill=(40, 60, 120, 255))
    d.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=(80, 110, 190, 255))
im = im.resize((256, 256), Image.LANCZOS)
im.save(D / "gamepad.png")
im.save(D / "gamepad.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon ok")
