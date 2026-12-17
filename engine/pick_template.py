#!/usr/bin/env python3
"""
Pick the best plumbing template (t1-t7) and safe brand colors for a prospect.

Reads the prospect JSON's "cues" block (research facts only; see
niches/plumbing/matching.md) and prints the pick, the reasons and any
review flag. With --write it stores "theme" (and cleaned "colors") back into
the prospect file.

    python3 engine/pick_template.py prospect.json [--write] [--today 2026-12-17]
"""
import argparse
import colorsys
import datetime as dt
import json
import re

ORDER = ["t3", "t1", "t4", "t2", "t6", "t7", "t5"]
EMERGENCY_ONLY = {"t1", "t4", "t5", "t6"}
REPAIR = re.compile(r"repip|slab|leak|sewer line|sewer repair|water line|pipe repair", re.I)
HEATER = re.compile(r"water heater|tankless", re.I)
INSTALL = re.compile(r"install|fixture|repip|replace", re.I)


def score(c, year):
    s = {k: 0 for k in ORDER}
    why = {k: [] for k in ORDER}

    def add(t, n, r):
        s[t] += n
        why[t].append(r)

    services = c.get("services") or []
    text = " | ".join(services)
    emerg247, emerg = bool(c.get("emergency_24_7")), bool(c.get("emergency"))
    if emerg247:
        add("t1", 3, "advertises 24/7 service")
    elif emerg:
        add("t1", 1, "offers emergency calls")
    add("t2", 1, "clean default")
    if c.get("has_website") and len(services) >= 4:
        add("t2", 1, "has a site and a clear service list")
    if c.get("family_owned"):
        add("t3", 3, "family owned")
    fy = c.get("year_founded")
    if fy:
        age = year - int(fy)
        if age >= 25:
            add("t3", 2, f"in business since {fy}")
        elif age >= 10:
            add("t3", 1, f"in business since {fy}")
    if REPAIR.search(text):
        add("t4", 2, "repair-heavy services (repipe/leak/sewer)")
    if emerg or emerg247:
        add("t4", 1, "emergency work")
    if c.get("commercial"):
        add("t5", 3, "commercial work")
    if c.get("online_booking"):
        add("t5", 1, "books online")
    if services and HEATER.search(services[0]) or c.get("water_heater_lead"):
        add("t6", 2, "water heaters are a lead service")
    if not c.get("has_website"):
        add("t7", 2, "no website found")
    if INSTALL.search(text):
        add("t7", 1, "install-heavy services")
    return s, why


def pick(p, year):
    c = p.get("cues") or {}
    if c.get("niche_mismatch"):
        return {"theme": None, "skip": True, "reasons": [c.get("niche_mismatch_note", "not a plumbing business")],
                "needs_review": True, "scores": {}}
    s, why = score(c, year)
    ranked = sorted(ORDER, key=lambda t: (-s[t], ORDER.index(t)))
    best = ranked[0]
    review = False
    no_emerg = not (c.get("emergency") or c.get("emergency_24_7"))
    if no_emerg and best in EMERGENCY_ONLY:
        safe = next(t for t in ranked if t not in EMERGENCY_ONLY)
        if s[best] - s[safe] >= 3:
            review = True
        else:
            best = safe
    reasons = why[best] or ["clean default"]
    return {"theme": best, "skip": False, "reasons": reasons, "needs_review": review, "scores": s}


def hex_ok(v):
    return isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v.strip())


def lum(h):
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda x: x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_white(h):
    return 1.05 / (lum(h) + 0.05)


def to_hex(rgb):
    return "#" + "".join(f"{round(x * 255):02X}" for x in rgb)


def clean_colors(colors):
    """Return safe {primary, accent} or {} (template keeps its palette)."""
    colors = colors or {}
    out = {}
    pr = colors.get("primary")
    if hex_ok(pr):
        r, g, b = (int(pr[i:i + 2], 16) / 255 for i in (1, 3, 5))
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        while contrast_white(to_hex(colorsys.hls_to_rgb(h, l, s))) < 4.5 and l > 0.05:
            l -= 0.03
        out["primary"] = to_hex(colorsys.hls_to_rgb(h, l, s))
    ac = colors.get("accent")
    if hex_ok(ac) and out.get("primary"):
        def hls(x):
            return colorsys.rgb_to_hls(*(int(x[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        h1, l1, _ = hls(out["primary"])
        h2, l2, _ = hls(ac)
        dh = min(abs(h1 - h2), 1 - abs(h1 - h2)) * 360
        if dh >= 30 or abs(l1 - l2) >= 0.2:
            out["accent"] = ac.upper()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prospect")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--today")
    a = ap.parse_args()
    year = (dt.date.fromisoformat(a.today) if a.today else dt.date.today()).year
    with open(a.prospect) as f:
        p = json.load(f)
    res = pick(p, year)
    res["colors"] = clean_colors(p.get("colors"))
    if a.write and res["theme"]:
        p["theme"] = res["theme"]
        if res["colors"]:
            p["colors"] = res["colors"]
        else:
            p.pop("colors", None)
        with open(a.prospect, "w") as f:
            json.dump(p, f, indent=2, ensure_ascii=False)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
