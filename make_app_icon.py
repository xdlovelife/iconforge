# -*- coding: utf-8 -*-
"""把用户给的 folder 图标做成 app.ico + app.png（去掉外侧虚线描边框，四角真圆角）"""
from pathlib import Path
from PIL import Image, ImageDraw

SRC = Path(r"C:\Users\xdlovelife\Pictures\folder_dock_icon_3_zPm4uCzOQx_iOS-5c45461a99.png")
OUT = Path(r"C:\Users\xdlovelife\Doubao\chats\2026-12-04\new-chat-6")


def round_mask(size, ratio, ss=4):
    big = size * ss
    m = Image.new("L", (big, big), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(round(big * ratio)), fill=255)
    return m.resize((size, size), Image.LANCZOS)


im = Image.open(SRC).convert("RGBA")
w, h = im.size
# 裁掉外侧白色留白 + 虚线框：取中央 86%
inset = int(min(w, h) * 0.025)
im = im.crop((inset, inset, w - inset, h - inset))
side = min(im.size)
im = im.crop(((im.width - side) // 2, (im.height - side) // 2,
              (im.width - side) // 2 + side, (im.height - side) // 2 + side))

base = im.resize((1024, 1024), Image.LANCZOS)
out = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
out.paste(base, (0, 0), round_mask(1024, 0.225))
out.save(OUT / "app.png")
out.save(OUT / "app.ico", format="ICO",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
# 预览图：四个尺寸并排
sheet = Image.new("RGBA", (700, 200), (28, 30, 34, 255))
x = 20
for s in (32, 64, 128, 256):
    t = out.resize((s, s), Image.LANCZOS)
    sheet.paste(t, (x, 20 + (256 - s) // 2), t)
    x += s + 28
sheet.save(OUT / "app-icon-preview.png")
print("ok", (OUT / "app.ico").stat().st_size)

