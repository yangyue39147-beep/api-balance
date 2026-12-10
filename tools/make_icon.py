"""生成 icon.png。仓库里不放二进制文件，安装前跑一次：py -3 tools/make_icon.py"""

import os
import struct
import zlib

SIZE = 128


def rounded(x, y, radius):
    """圆角方形遮罩。"""
    if radius <= x < SIZE - radius and 0 <= y < SIZE:
        return True
    if radius <= y < SIZE - radius and 0 <= x < SIZE:
        return True
    for cx, cy in ((radius, radius), (SIZE - radius - 1, radius),
                   (radius, SIZE - radius - 1), (SIZE - radius - 1, SIZE - radius - 1)):
        if (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2:
            return True
    return False


def build():
    px = [[(0, 0, 0, 0) for _ in range(SIZE)] for _ in range(SIZE)]
    for y in range(SIZE):
        for x in range(SIZE):
            if not rounded(x, y, 26):
                continue
            # 深蓝到青色的竖向渐变
            t = y / (SIZE - 1)
            r = int(11 + (3 - 11) * t)
            g = int(105 + (105 - 105) * t)
            b = int(133 + (161 - 133) * t)
            px[y][x] = (r, g, b, 255)

    white = (255, 255, 255, 255)

    def put(x, y):
        if 0 <= x < SIZE and 0 <= y < SIZE and px[y][x][3]:
            px[y][x] = white

    def line(x0, y0, x1, y1, weight=6):
        steps = max(abs(x1 - x0), abs(y1 - y0)) * 2 + 1
        for i in range(steps + 1):
            x = x0 + (x1 - x0) * i / steps
            y = y0 + (y1 - y0) * i / steps
            for dx in range(-weight // 2, weight // 2 + 1):
                for dy in range(-weight // 2, weight // 2 + 1):
                    if dx * dx + dy * dy <= (weight / 2) ** 2:
                        put(int(round(x)) + dx, int(round(y)) + dy)

    # ￥ 符号：两条斜线汇成 V，一根竖线，两道横杠
    line(40, 34, 64, 70)
    line(88, 34, 64, 70)
    line(64, 70, 64, 98)
    for y in (66, 78):
        line(44, y, 84, y, weight=7)

    raw = b""
    for y in range(SIZE):
        raw += b"\x00"
        for x in range(SIZE):
            raw += bytes(px[y][x])

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    target = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icon.png")
    data = build()
    with open(target, "wb") as handle:
        handle.write(data)
    print("wrote %s (%d bytes)" % (target, len(data)))


if __name__ == "__main__":
    main()
