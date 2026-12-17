#!/usr/bin/env python3
"""
Two brand colors from a logo image, no browser needed.

  python3 engine/logo_colors.py <https-url | local file>

colors_from_logo() returns {"primary": "#RRGGBB", "accent": "#RRGGBB"} or None when the image can't be
downloaded or read (the caller then keeps the template palette and flags colors_pending). Near-white,
near-black-on-transparent and gray pixels are ignored; primary = most common saturated color, accent =
the next most common color at least 30 degrees of hue away (or clearly lighter/darker).
pick_template.clean_colors() still enforces contrast before a color reaches a page.
"""
import colorsys
import io
import json
import os
import sys
import urllib.request


def _load(src, timeout=8):
    from PIL import Image
    if os.path.exists(src):
        return Image.open(src)
    if not src.startswith("https://"):
        return None
    req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0 (AiSpeaks logo color check)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if int(r.headers.get("Content-Length") or 0) > 5_000_000:
            return None
        data = r.read(5_000_001)
    return Image.open(io.BytesIO(data))


def colors_from_logo(src):
    try:
        img = _load(src)
    except Exception:
        return None
    if img is None:
        return None
    try:
        img = img.convert("RGBA")
        img.thumbnail((160, 160))
        buckets = {}
        px = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()
        for r, g, b, a in px:
            if a < 128:
                continue
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            if l > 0.93 or l < 0.06 or s < 0.18:
                continue  # white, black, gray: background or text, not brand
            key = (r // 24, g // 24, b // 24)
            n, sr, sg, sb = buckets.get(key, (0, 0, 0, 0))
            buckets[key] = (n + 1, sr + r, sg + g, sb + b)
    except Exception:
        return None
    if not buckets:
        return None
    ranked = sorted(buckets.values(), key=lambda v: -v[0])
    cols = [(sr / n, sg / n, sb / n) for n, sr, sg, sb in ranked]

    def hx(c):
        return "#" + "".join(f"{round(x):02X}" for x in c)

    def hls(c):
        return colorsys.rgb_to_hls(*(x / 255 for x in c))

    primary = cols[0]
    h1, l1, _ = hls(primary)
    accent = None
    for c in cols[1:]:
        h2, l2, _ = hls(c)
        dh = min(abs(h1 - h2), 1 - abs(h1 - h2)) * 360
        if dh >= 30 or abs(l1 - l2) >= 0.2:
            accent = c
            break
    out = {"primary": hx(primary)}
    if accent:
        out["accent"] = hx(accent)
    return out


if __name__ == "__main__":
    print(json.dumps(colors_from_logo(sys.argv[1])))
