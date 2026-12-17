#!/usr/bin/env python3
"""生成看板 PWA 图标：深色圆角底 + 三张白卡片（蓝/橙/青竖条，对应三个分区）。

输出到 ../icons/：
  icon-192.png / icon-512.png        普通图标（带圆角、透明外角）
  icon-maskable-512.png              可裁切图标（满底，内容收在安全区）
  apple-touch-icon.png               180px 满底
"""
import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "icons"))
SS = 2          # 超采样倍数（按 512 的 2 倍 = 1024 画）
BASE = 512

BG_TOP = (30, 39, 54)      # #1e2736
BG_BOTTOM = (15, 20, 29)   # #0f141d
CARD = (255, 255, 255)
LINE = (203, 213, 225)     # #cbd5e1
BARS = [(59, 130, 246), (245, 158, 11), (20, 184, 166)]  # 蓝 / 橙 / 青
LINE_W = [150, 112, 176]   # 三条灰线的长度（设计坐标，512 基准）


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def draw_icon(size, rounded=True, scale=1.0):
    S = size * SS
    k = S / 512.0  # 设计坐标 → 画布像素

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 背景：竖向渐变；普通图标裁成圆角，maskable 满底
    bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bgd = ImageDraw.Draw(bg)
    for y in range(S):
        bgd.line([(0, y), (S, y)], fill=lerp(BG_TOP, BG_BOTTOM, y / max(1, S - 1)) + (255,))
    if rounded:
        mask = Image.new("L", (S, S), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(112 * k), fill=255)
        img.paste(bg, (0, 0), mask)
    else:
        img.paste(bg, (0, 0))
    d = ImageDraw.Draw(img)

    # 三张卡片（设计坐标以中心为原点缩放，方便 maskable 收进安全区）
    cx = cy = 256 * k
    card_w, card_h, gap = 300 * k * scale, 76 * k * scale, 26 * k * scale
    total = 3 * card_h + 2 * gap
    y0 = cy - total / 2
    for i in range(3):
        top = y0 + i * (card_h + gap)
        left = cx - card_w / 2
        d.rounded_rectangle([left, top, left + card_w, top + card_h],
                            radius=20 * k * scale, fill=CARD + (255,))
        # 左侧色条
        bar_w = 14 * k * scale
        bx = left + 22 * k * scale
        d.rounded_rectangle([bx, top + 18 * k * scale, bx + bar_w, top + card_h - 18 * k * scale],
                            radius=bar_w / 2, fill=BARS[i] + (255,))
        # 右侧灰线（任务标题占位）
        lx = bx + bar_w + 20 * k * scale
        lw = LINE_W[i] * k * scale
        d.rounded_rectangle([lx, top + card_h / 2 - 7 * k * scale, lx + lw, top + card_h / 2 + 7 * k * scale],
                            radius=7 * k * scale, fill=LINE + (255,))

    return img.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    jobs = [
        ("icon-192.png", 192, True, 1.0),
        ("icon-512.png", 512, True, 1.0),
        ("icon-maskable-512.png", 512, False, 0.80),
        ("apple-touch-icon.png", 180, False, 0.92),
    ]
    for name, size, rounded, scale in jobs:
        img = draw_icon(size, rounded=rounded, scale=scale)
        path = os.path.join(OUT, name)
        img.save(path, "PNG", optimize=True)
        print(name, img.size, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()
