"""Generates icon.ico (an original, generic design: a screen with waves and a play triangle)."""
import os
from PIL import Image, ImageDraw


def draw(size):
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = s // 5
    # background: vertical night-blue gradient
    grad = Image.new("RGBA", (s, s))
    gd = ImageDraw.Draw(grad)
    for y in range(s):
        t = y / (s - 1)
        gd.line([(0, y), (s, y)], fill=(int(18 + 20 * t), int(28 + 30 * t), int(58 + 60 * t), 255))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=r, fill=255)
    im.paste(grad, (0, 0), mask)
    # screen
    m = s // 7
    d.rounded_rectangle([m, int(s * 0.22), s - m, int(s * 0.72)], radius=s // 24, outline=(235, 240, 255, 255),
                        width=max(2, s // 28))
    d.rectangle([int(s * 0.42), int(s * 0.72), int(s * 0.58), int(s * 0.80)], fill=(235, 240, 255, 255))
    d.rounded_rectangle([int(s * 0.30), int(s * 0.79), int(s * 0.70), int(s * 0.84)], radius=s // 60,
                        fill=(235, 240, 255, 255))
    # soft waves inside the screen
    for k, col in enumerate(((120, 170, 255, 170), (90, 140, 240, 130))):
        pts = []
        for i in range(41):
            x = m + (s - 2 * m) * i / 40
            import math
            y = s * (0.55 + 0.05 * k) + s * 0.05 * math.sin(i / 40 * math.pi * 2 + k)
            pts.append((x, y))
        d.line(pts, fill=col, width=max(2, s // 40))
    # play triangle
    cx, cy, h = s * 0.5, s * 0.43, s * 0.16
    d.polygon([(cx - h * 0.45, cy - h * 0.55), (cx - h * 0.45, cy + h * 0.55), (cx + h * 0.6, cy)],
              fill=(255, 255, 255, 255))
    return im.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icon.ico")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = draw(256)
    big.save(out, sizes=[(n, n) for n in sizes])
    big.save(out.replace(".ico", ".png"))
    print(out)
