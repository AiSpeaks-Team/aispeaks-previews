#!/usr/bin/env python3
"""Ai Speaks preview engine.

Fills a niche pack's templates with one prospect's facts and writes:
  <out>/<slug>/index.html        chosen theme
  <out>/<slug>/t1/ ... t7/       every theme, for the switcher

Usage:
  python3 engine/build.py PROSPECT.json [--out REPO_ROOT] [--today YYYY-MM-DD]

Rules the engine enforces:
  - Only facts in the prospect file are shown. Unknown facts become a
    labeled "confirm on call" chip, never an invented number.
  - Every page is noindex and carries the Ai Speaks preview bar, the
    16-day countdown, the expired state and the theme switcher.
  - Template designs are not changed; only data, colors and the
    preview layer are added.
"""
import argparse
import colorsys
import datetime as dt
import html
import json
import os
import re
import urllib.parse
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEW_DAYS = 16
BOOKING_URL = "https://api.leadconnectorhq.com/widget/booking/YhuZbXDNMGYocFzZ39Zn"
AISPEAKS_PHONE = "(281) 800-5080"
AISPEAKS_TEL = "tel:+12818005080"

SEG_RE = re.compile(r"(<script[\s\S]*?</script>|<style[\s\S]*?</style>|<!--[\s\S]*?-->|<[^>]+>)", re.I)


# ---------- helpers ----------

def slugify(s):
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return re.sub(r"-+", "-", s)


def safe_text(s):
    """Name text safe inside JS strings and attributes: curly quotes."""
    return s.replace("'", "’").replace('"', "”").replace("\\", "")


def hex_to_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#" + "".join("%02X" % max(0, min(255, round(c * 255))) for c in rgb)


def luminance(h):
    def ch(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def shade(h, mode):
    r, g, b = hex_to_rgb(h)
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    if mode == "base":
        return rgb_to_hex((r, g, b))
    if mode == "darken":
        return rgb_to_hex(colorsys.hls_to_rgb(hh, max(0, ll * 0.82), ss))
    if mode == "lighten":
        return rgb_to_hex(colorsys.hls_to_rgb(hh, min(1, ll + (1 - ll) * 0.14), ss))
    if mode.startswith("tint"):
        t = int(mode[4:]) / 100
        return rgb_to_hex(tuple(c + (1 - c) * t for c in (r, g, b)))
    raise ValueError(mode)


def root_vars(htmltext):
    m = re.search(r":root\{([^}]*)\}", htmltext)
    out = {}
    if m:
        for part in m.group(1).split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                out[k.strip()] = v.strip()
    return out


# ---------- facts ----------

def load_prospect(path):
    with open(path) as f:
        p = json.load(f)
    for k in ("name", "phone", "city", "state"):
        if not p.get(k):
            sys.exit(f"prospect missing required field: {k}")
    p.setdefault("short_name", p["name"].split()[0])
    p.setdefault("slug", slugify(p["name"]))
    p.setdefault("areas", [])
    p.setdefault("neighborhoods", [])
    p.setdefault("theme", "t2")
    digits = re.sub(r"\D", "", p["phone"])[-10:]
    if len(digits) != 10:
        sys.exit("phone must have 10 digits")
    p["_digits"] = digits
    p["_display_phone"] = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    words = [w for w in re.split(r"\W+", p["short_name"]) if w]
    p["_i1"] = (words[0][0] if words else p["name"][0]).upper()
    p["_i2"] = "".join(w[0] for w in re.split(r"\W+", p["name"]) if w)[:2].upper()
    return p


def chip(label, plain):
    if plain:
        return label
    return f'<span class="asx-fill" title="Confirmed with you on our call">{html.escape(label)}</span>'


def token_value(tok, p, plain):
    """Return replacement for one bracket token (without brackets), or None to leave it."""
    t = tok.strip()
    if plain and re.fullmatch(r"\d+", t) and t != "00000":
        return None  # array index inside code, e.g. s[0] ("00000" is the license placeholder, not an index)
    areas = p["areas"]
    hoods = p["neighborhoods"] or areas
    m = re.fullmatch(r"City ([A-H])", t)
    if m:
        i = ord(m.group(1)) - 65
        return html.escape(areas[i]) if i < len(areas) else "\x00DROP\x00"
    m = re.fullmatch(r"Neighborhood ([A-H])", t)
    if m:
        i = ord(m.group(1)) - 65
        return html.escape(hoods[i]) if i < len(hoods) else "\x00DROP\x00"
    if t == "City":
        return html.escape(p["city"])
    if t == "Neighborhood":
        return html.escape(hoods[0] if hoods else p["city"])
    if t == "ST":
        return html.escape(p["state"])
    if t == "ZIP":
        return html.escape(p.get("zip", ""))
    if t == "City, ST ZIP":
        return html.escape(f'{p["city"]}, {p["state"]} {p.get("zip", "")}'.strip())
    if t == "Street Address":
        return html.escape(p["address"]) if p.get("address") else "\x00NOADDR\x00"
    if t == "Street":
        return html.escape(p["address"]) if p.get("address") else ""
    if t == "Region":
        return html.escape(p.get("region") or f'{p["city"]} area')
    if t in ("Year", "YEAR"):
        return html.escape(str(p["year_founded"])) if p.get("year_founded") else chip("year founded", plain)
    if t == "Owner Name":
        return html.escape(p["owner"]) if p.get("owner") else chip("owner name", plain)
    if t == "4.9":
        return html.escape(str(p["rating"])) if p.get("rating") else chip("rating", plain)
    if t == "000":
        return html.escape(str(p["review_count"])) if p.get("review_count") else chip("#", plain)
    if t == "00000":
        return html.escape(p["license"]) if p.get("license") else chip("license #", plain)
    if re.fullmatch(r"\$[\d,]+\+?", t):
        return chip("your price", plain)
    if re.fullmatch(r"1[- ]?(year|Year|yr)", t):
        return html.escape(p["warranty"]) if p.get("warranty") else chip("warranty term", plain)
    if re.fullmatch(r"\d+%?", t):
        return chip("your #", plain)
    if t.startswith("Edit to match"):
        return ""
    if t.startswith("Company story") or t.startswith("Founder"):
        return html.escape(p.get("about") or
                           f'{p["name"]} is a local plumbing company serving {p["city"]} and nearby communities.')
    if t.startswith("Photo") or t.startswith("Before") or t.startswith("Blog photo") or "map" in t.lower():
        return None  # media slot, leave as designed
    return None


TOKEN_RE = re.compile(r"\[([^\[\]<>{}=;'\"]{1,400})\]")


def fill_segment(seg, p, plain):
    def rep(m):
        v = token_value(m.group(1), p, plain)
        if v is None:
            return m.group(0)
        if plain:
            v = v.replace("\x00DROP\x00", "").replace("\x00NOADDR\x00", "")
        return v
    return TOKEN_RE.sub(rep, seg)


def apply_names(s, cfg, p, mode):
    """mode: text | attr | script"""
    full, short = p["name"], p["short_name"]
    if mode == "text":
        full_v, short_v = html.escape(full, quote=False), html.escape(short, quote=False)
    else:
        full_v, short_v = safe_text(full), safe_text(short)
    demo_full = cfg["demo_full"]
    demo_short = cfg["demo_short"]
    for a, b in (
        (demo_full, full_v),
        (demo_full.replace("&", "&amp;"), full_v),
        (demo_short, short_v),
        (demo_short.replace("&", "&amp;"), short_v),
        (cfg["demo_upper"], short_v.upper()),
        (cfg["demo_upper"].replace("&", "&amp;"), short_v.upper()),
    ):
        s = s.replace(a, b)
    tail = cfg["demo_phone_tail"]
    d = p["_digits"]
    s = s.replace(f"(555) {tail}", p["_display_phone"])
    s = s.replace(f"+1-555-{tail}", f"+1-{d[:3]}-{d[3:6]}-{d[6:]}")
    s = s.replace("+1555" + tail.replace("-", ""), "+1" + d)
    return s


def build_jsonld(p, schema_type):
    data = {
        "@context": "https://schema.org",
        "@type": schema_type,
        "name": p["name"],
        "telephone": f'+1-{p["_digits"][:3]}-{p["_digits"][3:6]}-{p["_digits"][6:]}',
        "address": {"@type": "PostalAddress", "addressLocality": p["city"], "addressRegion": p["state"]},
        "areaServed": [p["city"]] + [a for a in p["areas"] if a != p["city"]],
    }
    if p.get("address"):
        data["address"]["streetAddress"] = p["address"]
    if p.get("zip"):
        data["address"]["postalCode"] = p["zip"]
    if p.get("website"):
        data["url"] = p["website"]
    if p.get("year_founded"):
        data["foundingDate"] = str(p["year_founded"])
    if p.get("hours_schema"):
        data["openingHours"] = p["hours_schema"]
    if p.get("services"):
        data["hasOfferCatalog"] = {"@type": "OfferCatalog", "name": "Services",
                                   "itemListElement": [{"@type": "Offer", "itemOffered": {"@type": "Service", "name": sv}}
                                                       for sv in p["services"][:12]]}
    if p.get("logo_url", "").startswith("https://"):
        data["logo"] = p["logo_url"]
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def match_luminance(hex_color, target):
    """Keep the brand hue and saturation, move lightness until the color is
    as bright as the template's original (so contrast stays as designed)."""
    r, g, b = hex_to_rgb(hex_color)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if luminance(rgb_to_hex(colorsys.hls_to_rgb(h, mid, s))) < target:
            lo = mid
        else:
            hi = mid
    return rgb_to_hex(colorsys.hls_to_rgb(h, (lo + hi) / 2, s))


def color_overrides(tpl_html, cfg, p):
    orig = root_vars(tpl_html)
    out = {}
    for role in ("primary", "accent"):
        val = (p.get("colors") or {}).get(role)
        if not val or not re.fullmatch(r"#?[0-9A-Fa-f]{3}([0-9A-Fa-f]{3})?", val.strip()):
            continue
        base = shade(val, "base")
        mapping = cfg["colors"].get(role, {})
        base_var = next((v for v, m in mapping.items() if m == "base"), None)
        o = orig.get(base_var) if base_var else None
        if o and re.fullmatch(r"#[0-9A-Fa-f]{3}([0-9A-Fa-f]{3})?", o):
            lo_, ln = luminance(o), luminance(base)
            # brand color much darker or lighter than the design expects: match its brightness
            if ln < lo_ * 0.7 or ln > lo_ * 1.45 + 0.02:
                adj = match_luminance(base, lo_)
                l_old = colorsys.rgb_to_hls(*hex_to_rgb(base))[1]
                l_new = colorsys.rgb_to_hls(*hex_to_rgb(adj))[1]
                if role == "accent" and abs(l_new - l_old) > 0.15:
                    continue  # would turn the accent muddy: keep the design's own accent
                base = adj
        for var, mode in mapping.items():
            out[var] = shade(base, mode)
    if not out:
        return ""
    return ":root{" + ";".join(f"{k}:{v}" for k, v in out.items()) + "}"


# ---------- preview layer ----------

PREVIEW_CSS = """
.asx-bar{position:relative;z-index:9999;background:#0b0f19;color:#fff;font:600 13px/1.35 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:10px 14px;display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;justify-content:center;text-align:center}
.asx-bar b{color:#fff}.asx-bar .asx-dim{opacity:.75;font-weight:500}
.asx-bar a.asx-cta{background:#FF6B1A;color:#fff;text-decoration:none;padding:7px 12px;border-radius:999px;font-weight:700;white-space:nowrap}
.asx-themes{display:flex;gap:4px;align-items:center;flex-wrap:wrap;justify-content:center}
.asx-themes span{opacity:.75;font-weight:500;margin-right:2px}
.asx-themes a{color:#fff;text-decoration:none;border:1px solid rgba(255,255,255,.35);border-radius:999px;padding:6px 0;min-width:34px;text-align:center;font-weight:700;font-size:14px;line-height:20px;touch-action:manipulation}
.asx-themes a.on{background:#fff;color:#0b0f19;border-color:#fff}
.asx-logo{height:40px;width:auto;max-width:150px;object-fit:contain;background:#fff;border-radius:8px;padding:3px;margin-right:8px;vertical-align:middle;flex:none}
.asx-hero{position:relative;overflow:hidden;isolation:isolate}
.asx-hm{position:absolute;inset:0;z-index:-1;pointer-events:none}
.asx-hm img,.asx-hm video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block}
.asx-hm::after{content:"";position:absolute;inset:0;background:var(--asx-ov);opacity:var(--asx-op)}
@media (prefers-reduced-motion:reduce){.asx-hm video{display:none}}
.asx-photo{background-size:cover!important;background-position:center!important;color:transparent!important;border:0!important}
.asx-photo>*:not(em):not(.smp):not(.play):not(b):not(small){display:none}
.asx-map{padding:0!important;overflow:hidden;background:#dfe4ec!important}
.asx-map iframe{width:100%;height:100%;min-height:inherit;border:0;display:block}
.asx-vid{background-size:cover!important;background-position:center!important}
.asx-tile{background-size:cover!important;background-position:center!important;color:#fff!important}
.asx-tile h3,.asx-tile p{color:#fff!important}
.asx-fill{border-bottom:2px dashed currentColor;opacity:.85;font-style:italic;cursor:help;white-space:nowrap}
.asx-exp{position:fixed;inset:0;z-index:100000;background:rgba(8,12,22,.92);display:none;align-items:center;justify-content:center;padding:24px;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.asx-exp.on{display:flex}
.asx-exp div{background:#fff;color:#0b0f19;max-width:460px;border-radius:16px;padding:28px;text-align:center}
.asx-exp h2{font-size:24px;margin:0 0 10px}.asx-exp p{margin:0 0 18px;color:#475569}
.asx-exp a{display:inline-block;background:#FF6B1A;color:#fff;text-decoration:none;padding:12px 18px;border-radius:10px;font-weight:700;margin:4px}
.asx-exp a.alt{background:#0b0f19}
"""


def preview_bar(p, cfg_all, current, expires, sub=""):
    exp_label = expires.strftime("%b %-d")
    links = []
    for key, c in cfg_all.items():
        on = ' class="on"' if key == current else ""
        links.append(f'<a href="/{p["slug"]}/{key}/{sub}"{on} title="{html.escape(c["name"])}">{key[1:]}</a>')
    name = html.escape(p["name"])
    return (
        f'<div class="asx-bar" role="region" aria-label="Ai Speaks preview">'
        f'<span>Preview built for <b>{name}</b> by Ai Speaks</span>'
        f'<span class="asx-dim">Live through {exp_label} · <span id="asx-left"></span></span>'
        f'<span class="asx-themes"><span>Try a design:</span>{"".join(links)}</span>'
        f'<a class="asx-cta" href="{BOOKING_URL}" target="_blank" rel="noopener">Keep this site: book a free Mic Check</a>'
        f'</div>'
    )


def expired_box(p):
    name = html.escape(p["name"])
    return (
        f'<div class="asx-exp" id="asx-exp" role="dialog" aria-label="Preview expired"><div>'
        f'<h2>This preview has expired</h2>'
        f'<p>The site we built for {name} is on pause. Want it back? Book a free 15-minute Mic Check and we will turn it back on.</p>'
        f'<a href="{BOOKING_URL}" target="_blank" rel="noopener">Book a free Mic Check</a>'
        f'<a class="alt" href="{AISPEAKS_TEL}">Call {AISPEAKS_PHONE}</a>'
        f'</div></div>'
    )


# Demo-opened ping: tells GHL ("[CoWork] Demo Opened -> Engaged", workflow 4a24f9fd) that a prospect
# opened their demo. Sends only the page slug, which template and a timestamp: no personal data,
# no cookies. Once per browser per demo. Empty URL = switched off.
OPEN_PING_URL = "https://services.leadconnectorhq.com/hooks/KD3tDIseBZEDisAbrLRN/webhook-trigger/7d3e9a52-4b1f-5c8e-9a61-2f0b7c4d8e15"


def open_ping_script(slug, key):
    if not OPEN_PING_URL or re.match(r"(sample|test)-", slug):
        return ""
    return (
        "<script>(function(){try{var U=" + json.dumps(OPEN_PING_URL) + ",S=" + json.dumps(slug) + ",K='asx-opened-'+S;"
        "if(!U||location.protocol!=='https:'||location.hostname!=='demo.aispeaks.io'||/[?&]noping\\b/.test(location.search)||localStorage.getItem(K))return;localStorage.setItem(K,'1');"
        "fetch(U,{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,"
        "body:JSON.stringify({slug:S,page:" + json.dumps(key) + ",opened_at:new Date().toISOString()})}).catch(function(){})"
        "}catch(e){}})();</script>"
    )


def preview_script(expires):
    # expiry at 11:59 pm Central on the last day
    iso = expires.strftime("%Y-%m-%d") + "T23:59:59-06:00"
    return (
        "<script>(function(){var E=new Date('" + iso + "').getTime();"
        "function t(){var n=Date.now(),l=E-n,el=document.getElementById('asx-left');"
        "if(l<=0){document.getElementById('asx-exp').classList.add('on');if(el)el.textContent='expired';return}"
        "var d=Math.floor(l/864e5),h=Math.floor(l%864e5/36e5);"
        "if(el)el.textContent=d+' days '+h+' hrs left'}t();setInterval(t,60000)})();</script>"
    )


# ---------- build ----------

def apply_copy(tpl_html, key, p, cfg):
    """Copy overrides: exact template text -> replacement.
    Niche defaults first (neutral wording for business-specific claims),
    then the prospect's "copy": {"all": {...}, "t3": {...}}; prospect wins."""
    copy = p.get("copy") or {}
    merged = dict(cfg.get("default_copy", {}))
    merged.update(copy.get("all", {}))
    merged.update(copy.get(key, {}))
    for a, b in merged.items():
        tpl_html = tpl_html.replace(a, b)
    return tpl_html



SERVICE_NAMES = [("water heater", "Water heater repair and replacement"), ("drain", "Drain cleaning"),
                 ("leak", "Leak detection and repair"), ("sewer", "Sewer line repair"), ("repip", "Repiping"),
                 ("toilet", "Toilet and fixture repair"), ("gas line", "Gas line service"), ("tankless", "Tankless water heaters"),
                 ("backflow", "Backflow testing"), ("water softener", "Water softeners and filtration")]
CHIP_LABELS = ("owner name", "year founded", "license #", "your price", "warranty term", "your #", "rating")


def _clean_text(h):
    t = re.sub(r"<[^>]+>", " ", h)
    t = html.unescape(re.sub(r"\s+", " ", t)).strip()
    return t


def _faq_ok(q, a):
    if not q or not a or "?" not in q:
        return False
    low = a.lower()
    return "[" not in a and not any(c in low for c in CHIP_LABELS)


def extract_faqs(doc):
    """Visible Q&As in the built page: <details>, .fq h3/p pairs, and JS F=[[q,a],...] arrays."""
    out = []
    for q, a in re.findall(r"<details[^>]*>\s*<summary[^>]*>([\s\S]*?)</summary>([\s\S]*?)</details>", doc):
        out.append((_clean_text(q), _clean_text(a), "html"))
    for blk in re.findall(r'<div class="fq">([\s\S]*?)</section>', doc):
        for q, a in re.findall(r"<h3>([\s\S]*?)</h3>\s*<p>([\s\S]*?)</p>", blk):
            out.append((_clean_text(q), _clean_text(a), "html"))
    m = re.search(r"const F=(\[\[[\s\S]*?\]\]);", doc)
    if m:
        try:
            arr = json.loads(m.group(1).replace("\\'", "\u2019").replace("'", '"'))
            for q, a in arr:
                out.append((_clean_text(q), _clean_text(a), "js"))
        except Exception:
            pass
    seen, res = set(), []
    for q, a, src in out:
        if q not in seen:
            seen.add(q)
            res.append((q, a, src))
    return res


def prerender_js_faqs(doc):
    """FAQs drawn only by JavaScript are invisible to most crawlers: write the same markup into the page."""
    m = re.search(r"const F=(\[\[[\s\S]*?\]\]);", doc)
    if not m:
        return doc
    try:
        arr = json.loads(m.group(1).replace("\\'", "\u2019").replace("'", '"'))
    except Exception:
        return doc
    if 'id="faqs"' in doc:
        inner = "".join(f'<div class="q"><button>{q}</button><div>{a}</div></div>' for q, a in arr)
        doc = doc.replace('id="faqs" style="text-align:left"></div>', f'id="faqs" style="text-align:left">{inner}</div>', 1)
        doc = doc.replace('id="faqs"></div>', f'id="faqs">{inner}</div>', 1)
    if '<div id="accs"></div>' in doc:
        inner = "".join(f'<div class="acc"><button>{q}<i>+</i></button><div class="a"><div>{a}</div></div></div>' for q, a in arr)
        doc = doc.replace('<div id="accs"></div>', f'<div id="accs">{inner}</div>', 1)
    return doc


def faq_jsonld(faqs):
    items = [{"@type": "Question", "name": q,
              "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a, _ in faqs if _faq_ok(q, a)]
    if not items:
        return ""
    data = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": items}
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def meta_description(p, niche):
    areas = [a for a in p["areas"] if a != p["city"]][:3]
    where = p["city"] + (", " + ", ".join(areas) if areas else "")
    pro = niche.get("ghl_fields", {}).get("niche_pro", "pro")
    svc = ", ".join((p.get("services") or [])[:3])
    d = f'{p["name"]}: local {pro} in {p["city"]}, {p["state"]} serving {where}.'
    if svc:
        d += f" {svc}."
    if p.get("emergency_24_7"):
        d += " Emergency service 24/7."
    d += f' Call {p["_display_phone"]}.'
    return d[:300]


LICENSE_ANSWER = "License #[00000]. We are happy to share our license and insurance details before any work starts."

# Template trust claims we can't verify for a prospect. Each is kept only if the prospect file says so.
CLAIM_SCRUB = [
    # (fact key that unlocks the original text, original, neutral replacement)
    ("background_checks", "<div>✔ Background-checked techs</div>", ""),
    ("background_checks", "Every plumber is state licensed, insured and background-checked. License #[00000].", LICENSE_ANSWER),
    ("background_checks", "Yes. Every plumber is state licensed (Lic. #[00000]), insured and background-checked.", LICENSE_ANSWER),
    ("background_checks", "<div>Background-Checked<small>Every technician</small></div>", ""),
    ("background_checks", "Yes. State license #[00000], fully insured, and every technician is background-checked.", LICENSE_ANSWER),
    ("background_checks", "Yes. State Lic. #[00000]. Insured, background-checked techs.", LICENSE_ANSWER),
    ("background_checks", "Yes. State Lic. #[00000], bonded and insured, with background-checked techs.", LICENSE_ANSWER),
    ("background_checks", "Licensed, insured, background-checked", "Licensed and insured"),
    ("background_checks", "Yes. State Lic. #[00000]. Every tech is insured and background-checked.", LICENSE_ANSWER),
    ("background_checks", "Yes. State Lic. #[00000]. Insured, background-checked technicians.", LICENSE_ANSWER),
    ("bonded", "State Lic. #[00000] · Bonded &amp; Insured · ", "State Lic. #[00000] · "),
    ("bonded", "<summary>Are you licensed, bonded and insured?</summary>", "<summary>Are you licensed and insured?</summary>"),
    ("financing", "<div class=\"hot\"><h3>Big repair? Pay over time.</h3><p>Water heaters, repipes and sewer lines with monthly payments. Check your rate without touching your credit score.</p><br><a class=\"btn btn-dark\" href=\"#book\">Check Financing</a></div>",
     "<div class=\"hot\"><h3>Big repair? Get a written price first.</h3><p>Water heaters, repipes and sewer lines are quoted in writing before any work starts, so you can plan.</p><br><a class=\"btn btn-dark\" href=\"#book\">Get a Quote</a></div>"),
    ("financing", " Financing available on jobs over [$000].", ""),
    ("financing", "<div>Financing<small>Easy monthly payments</small></div>", ""),
    ("financing", "['Up-front install price','Financing available']", "['Up-front install price','Haul-away included']"),
    ("financing", "['Do you offer financing?','Yes, on larger jobs like water heaters, repipes and sewer lines. Ask your technician or call us.'],", ""),
    ("financing", " Financing available.</p>", "</p>"),
    ("financing", "<div><h3>Can I pay over time?</h3><p>Yes. Financing is available on water heaters, repipes and sewer work.</p></div>", ""),
]


def scrub_claims(tpl_html, p):
    """Drop trust claims (background checks, bonding, financing) the prospect hasn't confirmed."""
    for fact, a, b in CLAIM_SCRUB:
        if not p.get(fact):
            tpl_html = tpl_html.replace(a, b)
    if not p.get("license"):
        tpl_html = tpl_html.replace(LICENSE_ANSWER, LICENSE_ANSWER.replace("License #[00000]. ", ""))
        tpl_html = tpl_html.replace("<span>State Lic. #[00000] · Licensed &amp; Insured</span>", "<span></span>")
    # review counts carry the platform they came from; never label Birdeye/Angi counts as Google
    src = html.escape(p.get("review_source") or "online")
    for a, b in [("[000]+ Google reviews", f"[000]+ {src} reviews"),
                 ("★ on Google<small>", f"★ on {src}<small>"),
                 ("[000] Google reviews", f"[000] {src} reviews")]:
        tpl_html = tpl_html.replace(a, b)
    # founding year and "family-owned": say only what a source backs up, never show a blank to fill
    fam = "Family-owned" if p.get("family_owned") or (p.get("cues") or {}).get("family_owned") else ""
    if p.get("year_founded"):
        if not fam:
            tpl_html = tpl_html.replace("Family-owned since [Year]", "Serving [City] since [Year]")
    else:
        tpl_html = tpl_html.replace("PLUMBING · EST. [YEAR]", "PLUMBING")
        tpl_html = tpl_html.replace("Family-owned since [Year]", f"{fam} · Serving [City]" if fam else "Serving [City]")
        tpl_html = tpl_html.replace("Serving [City] since [Year]", "Serving [City]")
    # years-in-business tile: compute from the sourced founding year, or drop the tile
    yf = p.get("year_founded")
    yrs_tile = "<div><b>[25] yrs</b><small>Serving [City]</small></div>"
    if yf and str(yf).isdigit():
        tpl_html = tpl_html.replace(yrs_tile, f"<div><b>{dt.date.today().year - int(yf)} yrs</b><small>Serving [City]</small></div>")
    else:
        tpl_html = tpl_html.replace(yrs_tile, "")
    # promise tiles we can't back up
    if not p.get("same_day"):
        tpl_html = tpl_html.replace("Same-day appointments open today", "Book online in under a minute")
    if not p.get("arrival_window"):
        tpl_html = tpl_html.replace("<div><b>2-hr</b><small>Arrival windows</small></div>", "")
    if not p.get("upfront_pricing"):
        tpl_html = tpl_html.replace("<div><b>$0</b><small>Surprise fees</small></div>", "")
        tpl_html = tpl_html.replace("<div><b>FLAT</b>Rate pricing</div>", "")
    # 24/7 answering is our AI's job (true once they're a client); 24/7 emergency service is theirs to claim
    tpl_html = tpl_html.replace("<div><b>24/7</b>Live answering</div>", "<div><b>24/7</b>AI call answering</div>")
    tpl_html = tpl_html.replace("Reach a real person or our AI assistant 24/7.", "Call us, or text our AI assistant any time.")
    if not p.get("emergency_24_7"):
        tpl_html = tpl_html.replace("<span class=\"tag\">24/7 Emergency</span>", "<span class=\"tag\">Urgent</span>")
        tpl_html = tpl_html.replace("<span class=\"e\">24/7 · CALL FOR FASTEST</span>", "<span class=\"e\">CALL FOR FASTEST</span>")
    return tpl_html


def render(tpl_html, key, cfg, niche, p, expires, generated):
    tpl_html = scrub_claims(tpl_html, p)
    tpl_html = apply_copy(tpl_html, key, p, cfg)
    segs = SEG_RE.split(tpl_html)
    out = []
    for seg in segs:
        if not seg:
            continue
        low = seg[:40].lower()
        if low.startswith("<style"):
            out.append(seg)
            continue
        if low.startswith('<script type="application/ld+json"'):
            out.append('<script type="application/ld+json">' + build_jsonld(p, niche["schema_type"]) + "</script>")
            continue
        if low.startswith("<script"):
            s = apply_names(seg, cfg, p, "script")
            out.append(fill_segment(s, p, plain=True))
            continue
        if seg.startswith("<"):
            s = apply_names(seg, cfg, p, "attr")
            out.append(fill_segment(s, p, plain=True))
            continue
        s = apply_names(seg, cfg, p, "text")
        for a, b in cfg.get("subtitles", {}).items():
            if a == "PLUMBING · 24/7" and not p.get("emergency_24_7"):
                b = "PLUMBING"
            s = s.replace(a, b)
        out.append(fill_segment(s, p, plain=False))
    doc = "".join(out)

    for a, b in cfg.get("monograms", {}).items():
        doc = doc.replace(a, b.replace("{I1}", html.escape(p["_i1"])).replace("{I2}", html.escape(p["_i2"])))

    # real logo: swap the header logo's icon (svg / monogram) for the prospect's logo image
    if p.get("logo_url") and re.match(r"https://", p["logo_url"]):
        img = (f'<img class="asx-logo" src="{html.escape(p["logo_url"], quote=True)}" '
               f'alt="{html.escape(p["name"], quote=True)} logo" onerror="this.remove()">')
        bstart = doc.find("<body")
        m = re.compile(r'<a\b[^>]*class="(?:logo|mark)"[^>]*>([\s\S]*?)</a>').search(doc, bstart)
        if m:
            inner = m.group(1)
            new_inner, n = re.subn(r'<svg[\s\S]*?</svg>|<i>[\s\S]*?</i>|<span class="sq">[\s\S]*?</span>',
                                   img, inner, count=1)
            if not n:
                new_inner = img + inner
            doc = doc[:m.start(1)] + new_inner + doc[m.end(1):]

    # hero media: looping video behind the hero (image fallback), tinted in the template's own colors
    hm = cfg.get("hero_media")
    if hm and hm.get("image"):
        bstart = doc.find("<body")
        mh = re.compile(r'<(section|div)\b([^>]*\bclass="hero"[^>]*)>').search(doc, bstart)
        if mh:
            img_u = html.escape(hm["image"], quote=True)
            vid = ""
            if hm.get("loop"):
                vid = (f'<video autoplay muted loop playsinline preload="auto" poster="{img_u}" aria-hidden="true">'
                       f'<source src="{html.escape(hm["loop"], quote=True)}" type="video/mp4"></video>')
            style = (f'--asx-ov:{hm.get("overlay", "#000")};'
                     f'--asx-op:{hm.get("overlay_opacity", 0.75)}')
            media = (f'<div class="asx-hm" aria-hidden="true" style="{html.escape(style, quote=True)}">'
                     f'<img src="{img_u}" alt="" loading="eager">{vid}</div>')
            attrs = mh.group(2).replace('class="hero"', 'class="hero asx-hero"', 1)
            doc = doc[:mh.start()] + f"<{mh.group(1)}{attrs}>" + media + doc[mh.end():]

    # section media: fill photo slots with the niche's own photo set (never this page's hero first),
    # maps with a live map of the prospect's city, video-review slots and service tiles with photos
    pool = [t.get("hero_media", {}).get("image") for t in niche["templates"].values() if t.get("hero_media", {}).get("image")]
    own = (cfg.get("hero_media") or {}).get("image")
    if pool:
        if own in pool:
            i = pool.index(own)
            pool = pool[i + 1:] + pool[:i] + [own]
        nxt = iter(pool * 4)
        slots = list(cfg.get("section_slots", []))
        urls = niche.get("section_media_urls", {})
        def bg(extra=""):
            sid = slots.pop(0) if slots else None
            named = urls.get(f'aispeaks-{niche["niche"]}-{key}-{sid}.jpg') if sid else None
            u = html.escape(named or next(nxt), quote=True)
            return f"background-image:{extra}url('{u}')"
        bstart = doc.find("<body")
        head, body = doc[:bstart], doc[bstart:]
        city_q = urllib.parse.quote(f'{p["city"]}, {p["state"]}')
        def ph(m):
            tag, attrs, inner = m.group(1), m.group(2), m.group(3)
            txt = re.sub(r"<[^>]+>", "", inner)
            if not re.search(r"\[\s*(Photo|Blog photo|Before|Service area map|Map)", txt, re.I):
                return m.group(0)
            if re.search(r"map", txt, re.I):
                frame = (f'<iframe title="Service area map" loading="lazy" referrerpolicy="no-referrer-when-downgrade" '
                         f'src="https://maps.google.com/maps?q={city_q}&amp;z=10&amp;output=embed"></iframe>')
                attrs2 = re.sub(r'class="([^"]*)"', r'class="\1 asx-map"', attrs, count=1)
                return f"<{tag}{attrs2}>{frame}</{tag}>"
            inner2 = re.sub(r"\[\s*(Photo|Blog photo|Before)[^\]]*\]", "", inner)
            attrs2 = re.sub(r'class="([^"]*)"', r'class="\1 asx-photo"', attrs, count=1)
            st = bg()
            if 'style="' in attrs2:
                attrs2 = attrs2.replace('style="', f'style="{st};', 1)
            else:
                attrs2 += f' style="{st}"'
            return f'<{tag}{attrs2} role="img" aria-label="Sample job photo">{inner2}</{tag}>'
        body = re.sub(r'<(div)\b([^>]*\bclass="(?:ph|ba)"[^>]*)>([\s\S]*?)</div>', ph, body)
        def vid(m):
            n = m.group(2)
            return (f'<div class="vid asx-vid" style="{bg("linear-gradient(180deg,rgba(0,0,0,.15),rgba(0,0,0,.75)),")}">'
                    + m.group(1).replace(f"“Video review #{n}”", "Your customer’s video review"))
        body = re.sub(r'<div class="vid">((?:(?!</div>)[\s\S])*?“Video review #(\d)”)', vid, body)
        body = re.sub(r'<a class="bx( big| wide)?"',
                      lambda m: f'<a class="bx{m.group(1) or ""} asx-tile" style="{bg("linear-gradient(180deg,rgba(15,23,32,.25),rgba(15,23,32,.82)),")}"', body)
        doc = head + body

    # long-form placeholders containing apostrophes (missed by TOKEN_RE)
    about = html.escape(p.get("about") or
                        f'{p["name"]} is a local plumbing company serving {p["city"]} and nearby communities.')
    doc = re.sub(r"\[(?:Company story|Founder(?:'|&#x27;|&#39;)s story)[^\]<]*\]", about, doc)

    # hours + 24/7 claims: never invent hours; strip 24/7 promises unless the prospect states them
    hrs = html.escape(p["hours"]) if p.get("hours") else "Call for hours"
    doc = re.sub(r"Mon–Fri [^<·]{1,20} · Sat [^<·]{1,20}", hrs, doc)
    if not p.get("emergency_24_7"):
        for a, b in [
            (" · Emergency line answered 24/7", ""),
            (" · Emergencies 24/7", ""),
            ("<br>Emergencies 24/7", ""),
            ("We answer 24/7.", "Call us right away."),
            ("A real neighbor answers 24/7", "Call a real neighbor"),
            ('<span class="em">24/7</span>', ""),
            (" any time for burst pipes, backups or a leaking water heater.",
             " for burst pipes, backups or a leaking water heater."),
            ("Do you handle emergencies?','Yes. Call", "Do you handle emergencies?','Call"),
            ("Yes. Our phone is answered 24/7 and an on-call plumber handles true emergencies like burst pipes and sewer backups.",
             "Call us and we will get you the right help fast. Ask about after-hours service."),
        ]:
            doc = doc.replace(a, b)
        # footer / utility-bar variants left after the hours swap (spacing differs per template)
        doc = re.sub(r"\s*·\s*(?:Emergency line answered 24/7|Emergencies 24/7|Open 24/7|24/7)(?=\s*<)", "", doc)
        doc = re.sub(r"\s*·\s*(?:Open|answered) 24/7", "", doc)

    # unused city / neighborhood slots: drop the smallest element holding them
    doc = re.sub(r"<(span|li|a|button|b|label|option)\b[^>]*>\s*\x00DROP\x00\s*</\1>", "", doc)
    doc = re.sub(r"(,\s*)?\x00DROP\x00", "", doc)
    # no street address: drop the line
    doc = re.sub(r"\x00NOADDR\x00(<br>|,\s*)", "", doc)
    doc = doc.replace("\x00NOADDR\x00", "")

    # title + legal line
    city_st = f'{p["city"]}, {p["state"]}'
    doc = re.sub(r"<title>[\s\S]*?</title>",
                 f"<title>{html.escape(p['name'])} | Plumber in {html.escape(city_st)}</title>", doc, count=1)
    doc = re.sub(r'(<div class="legal"><span>)[\s\S]*?(</span>)',
                 lambda m: m.group(1) + f"© {generated.year} {html.escape(p['name'])}. Preview site built by Ai Speaks." + m.group(2),
                 doc, count=1)

    # head additions
    colors = color_overrides(tpl_html, cfg, p)
    doc = prerender_js_faqs(doc)
    # services in structured data: the prospect's own list, else the services this page visibly names
    if not p.get("services"):
        vis = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>", " ", doc).lower()
        named = [nm for kw, nm in SERVICE_NAMES if kw in vis]
        if named:
            def add_svc(m):
                try:
                    d = json.loads(m.group(1).replace("<\\/", "</"))
                except Exception:
                    return m.group(0)
                d["hasOfferCatalog"] = {"@type": "OfferCatalog", "name": "Services", "itemListElement": [
                    {"@type": "Offer", "itemOffered": {"@type": "Service", "name": nm}} for nm in named]}
                return '<script type="application/ld+json">' + json.dumps(d, ensure_ascii=False).replace("</", "<\\/") + "</script>"
            doc = re.sub(r'<script type="application/ld\+json">(\{"@context": "https://schema.org", "@type": "(?:Plumber|LocalBusiness)"[\s\S]*?)</script>',
                         add_svc, doc, count=1)
    desc = html.escape(meta_description(p, niche), quote=True)
    doc = re.sub(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{desc}">', doc, count=1)
    if '<meta name="description"' not in doc:
        doc = doc.replace("</title>", f'</title><meta name="description" content="{desc}">', 1)
    canon = f'https://demo.aispeaks.io/{p["slug"]}/' + ("" if key == p["theme"] else f"{key}/")
    robots = "index,follow" if p.get("launch_indexable") else "noindex,nofollow"  # flipped only at client launch
    shot = f'https://demo.aispeaks.io/{p["slug"]}/preview.jpg'  # made by .github/workflows/previews.yml
    og_title = html.escape(f'{p["name"]}: your new website preview', quote=True)
    head_add = (f'<meta name="robots" content="{robots}">'
                f'<link rel="canonical" href="{canon}">'
                f'<meta property="og:type" content="website"><meta property="og:url" content="{canon}">'
                f'<meta property="og:title" content="{og_title}"><meta property="og:description" content="{desc}">'
                f'<meta property="og:image" content="{shot}"><meta property="og:image:width" content="1200">'
                f'<meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">'
                + faq_jsonld(extract_faqs(doc)) +
                f"<style>{PREVIEW_CSS}{colors}</style>")
    doc = doc.replace("</head>", head_add + "</head>", 1)

    # body additions
    doc = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + preview_bar(p, niche["templates"], key, expires), doc, count=1)
    doc = doc.replace("</body>", expired_box(p) + preview_script(expires) + open_ping_script(p["slug"], key) + "</body>", 1)
    return doc


def write_launch_pack(base, p, niche):
    """Files the client's LIVE site ships with (the demo itself stays noindex). Kept in <slug>/_launch/."""
    d = os.path.join(base, "_launch")
    os.makedirs(d, exist_ok=True)
    site = (p.get("website") or "https://www.example-client-site.com").rstrip("/")
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "PerplexityBot",
            "Google-Extended", "Bingbot", "Googlebot", "Applebot"]
    robots = "".join(f"User-agent: {b}\nAllow: /\n\n" for b in bots) + "User-agent: *\nAllow: /\n\n" + f"Sitemap: {site}/sitemap.xml\n"
    pages = ["/"] + [u for u in (p.get("site_pages") or []) if u != "/"]
    sm = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"  <url><loc>{html.escape(site + u)}</loc></url>\n" for u in pages) + "</urlset>\n")
    pro = niche.get("ghl_fields", {}).get("niche_pro", "pro")
    lines = [f"# {p['name']}", "", f"> Local {pro} in {p['city']}, {p['state']}.", "",
             "## Facts", f"- Phone: {p['_display_phone']}",
             f"- Service area: {', '.join([p['city']] + [a for a in p['areas'] if a != p['city']])}"]
    if p.get("address"):
        lines.append(f"- Address: {p['address']}, {p['city']}, {p['state']} {p.get('zip', '')}".rstrip())
    if p.get("hours"):
        lines.append(f"- Hours: {p['hours']}")
    if p.get("emergency_24_7"):
        lines.append("- Emergency service: 24/7")
    if p.get("year_founded"):
        lines.append(f"- In business since: {p['year_founded']}")
    if p.get("services"):
        lines += ["", "## Services"] + [f"- {sv}" for sv in p["services"]]
    lines += ["", "## Pages"] + [f"- [{u.strip('/') or 'Home'}]({site}{u})" for u in pages]
    for name, body in (("robots.txt", robots), ("sitemap.xml", sm), ("llms.txt", "\n".join(lines) + "\n")):
        with open(os.path.join(d, name), "w") as fh:
            fh.write(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prospect")
    ap.add_argument("--niche", default="plumbing")
    ap.add_argument("--out", default=ROOT)
    ap.add_argument("--today")
    a = ap.parse_args()

    niche_dir = os.path.join(ROOT, "niches", a.niche)
    with open(os.path.join(niche_dir, "niche.json")) as f:
        niche = json.load(f)
    p = load_prospect(a.prospect)
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    expires = dt.date.fromisoformat(p["expires"]) if p.get("expires") else today + dt.timedelta(days=PREVIEW_DAYS)

    if p["theme"] not in niche["templates"]:
        sys.exit(f"unknown theme {p['theme']}")

    base = os.path.join(a.out, p["slug"])
    leftovers = {}
    import pages as PG
    content = PG.load_content(niche_dir)
    sv = PG.services_for(p, content)
    p_ld = dict(p)
    if not p.get("services"):
        p_ld["services"] = [s["label"] for s in sv]
    biz_json = '<script type="application/ld+json">' + build_jsonld(p_ld, niche["schema_type"]) + "</script>"
    page_count = 0
    for key, cfg in niche["templates"].items():
        with open(os.path.join(niche_dir, "templates", cfg["file"])) as f:
            tpl = f.read()
        doc = render(tpl, key, cfg, niche, p, expires, today)
        trees = [(os.path.join(base, key), f"/{p['slug']}/{key}/")]
        if key == p["theme"]:
            trees.insert(0, (base, f"/{p['slug']}/"))
        for tdir, url in trees:
            os.makedirs(tdir, exist_ok=True)
            with open(os.path.join(tdir, "index.html"), "w") as f:
                f.write(PG.add_explore_to_home(doc, p, url, sv, key))
            subs = PG.build_pages(doc, key, p, niche, niche_dir, url, today, chip, biz_json,
                                  lambda sub, key=key: preview_bar(p, niche["templates"], key, expires, sub))
            for rel, html_ in subs.items():
                pd = os.path.join(tdir, rel)
                os.makedirs(pd, exist_ok=True)
                with open(os.path.join(pd, "index.html"), "w") as f:
                    f.write(html_)
                page_count += 1
        body = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", "", doc)
        left = sorted(set(t for t in TOKEN_RE.findall(body)
                          if not re.match(r"\s*(Photo|Before|Blog photo)|.*map", t, re.I)))
        demo_left = [n for n in (cfg["demo_full"], cfg["demo_short"], "555") if n in body]
        if left or demo_left:
            leftovers[key] = left + demo_left

    p["site_pages"] = ["/" + x for x in PG.page_paths(p, content)]
    write_launch_pack(base, p, niche)

    report = {
        "slug": p["slug"],
        "url": f"https://demo.aispeaks.io/{p['slug']}/",
        "theme": p["theme"],
        "expires": expires.isoformat(),
        "unfilled": leftovers,
        "pages_per_theme": 1 + len(p["site_pages"]) - 1,
        "files_written": page_count,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
