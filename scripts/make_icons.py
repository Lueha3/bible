#!/usr/bin/env python3
"""static/icon.svg와 같은 도형(흰 배경 + 검은 선 펼친 책)을 표준 라이브러리만으로 PNG로 그린다.
    python3 scripts/make_icons.py [출력 폴더=static]
"""
import struct
import sys
import zlib
from pathlib import Path

VIEW = 64.0                      # icon.svg viewBox
OFFSET, SCALE = 5.0, 2.25        # <g transform="translate(5 5) scale(2.25)">
HALF = 1.8 * SCALE / 2           # stroke-width 1.8 → 반폭
INK = 0x11                       # #111111
SS = 4                           # 축당 슈퍼샘플


def quad(p0, c, p1, steps=24):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1])
            for t in (i / steps for i in range(1, steps + 1))]


def segments(shrink=1.0):
    """M2 4.5Q7 3 12 6Q17 3 22 4.5V19Q17 17.5 12 20.5Q7 17.5 2 19ZM12 6V20.5"""
    outline = [(2, 4.5)] + quad((2, 4.5), (7, 3), (12, 6)) + quad((12, 6), (17, 3), (22, 4.5))
    outline += [(22, 19)] + quad((22, 19), (17, 17.5), (12, 20.5)) + quad((12, 20.5), (7, 17.5), (2, 19))
    outline.append((2, 4.5))
    spine = [(12, 6), (12, 20.5)]
    def place(p):
        x, y = p[0] * SCALE + OFFSET, p[1] * SCALE + OFFSET
        return (32 + (x - 32) * shrink, 32 + (y - 32) * shrink)
    result = []
    for line in (outline, spine):
        pts = [place(p) for p in line]
        result += list(zip(pts, pts[1:]))
    return result


def render(size, shrink=1.0):
    segs = segments(shrink)
    half2 = (HALF * shrink) ** 2
    unit = VIEW / (size * SS)
    rows = bytearray()
    for py in range(size):
        rows.append(0)
        ys = [(py * SS + j + 0.5) * unit for j in range(SS)]
        near = [s for s in segs if min(s[0][1], s[1][1]) - HALF - 1 <= ys[-1] and ys[0] <= max(s[0][1], s[1][1]) + HALF + 1]
        for px in range(size):
            hit = 0
            if near:
                for y in ys:
                    for i in range(SS):
                        x = (px * SS + i + 0.5) * unit
                        for (ax, ay), (bx, by) in near:
                            dx, dy = bx - ax, by - ay
                            t = ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)
                            t = 0 if t < 0 else 1 if t > 1 else t
                            ex, ey = x - ax - t * dx, y - ay - t * dy
                            if ex * ex + ey * ey <= half2:
                                hit += 1
                                break
            v = round(255 - (255 - INK) * hit / (SS * SS))
            rows += bytes((v, v, v))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "static")
    for name, size, shrink in (("apple-touch-icon.png", 180, 1.0), ("icon-192.png", 192, 1.0),
                               ("icon-512.png", 512, 1.0), ("icon-maskable-512.png", 512, 0.8)):
        (out / name).write_bytes(render(size, shrink))
        print(name, size)


if __name__ == "__main__":
    main()
