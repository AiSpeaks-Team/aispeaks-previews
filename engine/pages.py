"""Multi-page demo builder.

Turns one rendered template home page into a full answer-first site:
  services/ + one page per core service, areas/ + one page per service-area city,
  about/, faq/, blog/ + 3 starter posts, contact/.

Every page keeps the template's own header, footer, colors, fonts, preview bar and the
"Ask a plumber" chat. Only the <main> content is swapped for generated, answer-first content:
a direct answer (what, where, phone) up top, quick facts, H2 sections, a "Questions homeowners
ask" block, related links and a call/book band. Each page gets its own title, description,
canonical, and JSON-LD (business + BreadcrumbList + FAQPage matching the visible Q&As, plus
Service on service pages).

Honesty rules match build.py: only facts in the prospect file; cost ranges are labeled typical
planning ranges to confirm; no ratings, years, license numbers or 24/7 unless the prospect states them.
"""
import datetime as dt
import html
import json
import os
import re

H = html.escape

# primary color var, accent color var, text color on accent, per template
VARMAP = {
    "t1": ("--brand", "--accent", "#fff"),
    "t2": ("--navy", "--brand", "#fff"),
    "t3": ("--green", "--brass", "#fff"),
    "t4": ("--char", "--red", "#fff"),
    "t5": ("--k", "--y", "#111214"),
    "t6": ("--navy", "--red", "#fff"),
    "t7": ("--steel", "--sky", "#fff"),
}

PAGE_CSS = """
.asx-pg{max-width:1080px;margin:0 auto;padding:22px 20px 56px;color:var(--ink,#111);line-height:1.6;font-size:17px}
.asx-pg *{box-sizing:border-box}
.asx-pg a{color:var(--P)}
.asx-crumbs{font-size:13px;color:var(--muted,#555);margin:0 0 10px}
.asx-crumbs a{color:inherit}
.asx-sub{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 22px;padding:0;list-style:none}
.asx-sub a{display:inline-block;padding:7px 13px;border:1px solid var(--line,#ddd);border-radius:999px;text-decoration:none;color:var(--ink,#111);font-weight:600;font-size:14px;background:#fff}
.asx-sub a.on{background:var(--P);border-color:var(--P);color:#fff}
.asx-pg h1{font-size:clamp(30px,4.4vw,46px);line-height:1.08;margin:6px 0 14px;color:var(--P)}
.asx-pg h2{font-size:clamp(22px,2.6vw,30px);line-height:1.15;margin:40px 0 12px;color:var(--P)}
.asx-pg h3{font-size:18px;margin:0 0 6px}
.asx-ans{border-left:5px solid var(--A);background:#fff;padding:16px 18px;border-radius:10px;font-size:18px;box-shadow:0 1px 0 var(--line,#e5e5e5)}
.asx-ans b{color:var(--P)}
.asx-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:16px 0 0;padding:0;list-style:none}
.asx-facts li{background:#fff;border:1px solid var(--line,#e5e5e5);border-radius:10px;padding:10px 12px;font-size:15px}
.asx-facts li span{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted,#666);font-weight:700}
.asx-btns{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0 0}
.asx-btn{display:inline-block;background:var(--A);color:var(--ON)!important;text-decoration:none;font-weight:800;padding:12px 18px;border-radius:10px}
.asx-btn.alt{background:var(--P);color:#fff!important}
.asx-pg ul.asx-list{padding-left:20px;margin:8px 0}
.asx-pg ul.asx-list li{margin:4px 0}
.asx-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin:12px 0 0}
.asx-card{display:block;background:#fff;border:1px solid var(--line,#e5e5e5);border-radius:12px;padding:14px 16px;text-decoration:none;color:var(--ink,#111)!important}
.asx-card b{display:block;color:var(--P);font-size:17px;margin-bottom:4px}
.asx-card small{color:var(--muted,#666);font-size:14px}
.asx-qa details{background:#fff;border:1px solid var(--line,#e5e5e5);border-radius:10px;margin:8px 0;padding:0}
.asx-qa summary{cursor:pointer;font-weight:700;padding:13px 16px;list-style:none}
.asx-qa summary::-webkit-details-marker{display:none}
.asx-qa summary:after{content:"+";float:right;color:var(--A);font-weight:800}
.asx-qa details[open] summary:after{content:"\\2212"}
.asx-qa details p{margin:0;padding:0 16px 14px}
.asx-cost{background:#fff;border:1px dashed var(--A);border-radius:10px;padding:12px 14px;font-size:15px}
.asx-cost small{display:block;color:var(--muted,#666);margin-top:6px}
.asx-sec{margin:0;padding:0}
.asx-band{background:var(--P);color:#fff;border-radius:14px;padding:22px;margin:44px 0 0}
.asx-band h2{color:#fff;margin:0 0 6px}
.asx-band p{margin:0}
.asx-meta{font-size:14px;color:var(--muted,#666)}
.asx-explore{max-width:1100px;margin:0 auto;padding:40px 20px}
@media(max-width:640px){.asx-pg{font-size:16px}.asx-ans{font-size:16px}}
"""

# Keeps template scripts working on pages where their home-page widgets are absent: a missing
# element is rebuilt (hidden, off-page) from the home page's own markup, so selects, inputs and
# buttons behave like the originals; anything else gets an empty element.
def shim(id_html):
    data = json.dumps(id_html, ensure_ascii=False).replace("<", "\\u003c")
    return ("<script>(function(){var d=document,g=d.getElementById.bind(d),q=d.querySelector.bind(d),M=" + data + ",C={},h=null;"
            "function hold(){if(!h){h=d.createElement('div');h.hidden=true;h.setAttribute('aria-hidden','true');(d.body||d.documentElement).appendChild(h)}return h}"
            "function make(i){if(C[i])return C[i];var e;if(M[i]){var t=d.createElement('template');t.innerHTML=M[i];e=t.content.firstElementChild}"
            "if(!e)e=d.createElement('div');hold().appendChild(e);C[i]=e;return e}"
            "window.__asxMake=make;window.__asxHas=function(i){return !!g(i)};"
            "d.getElementById=function(i){return g(i)||make(i)};"
            "d.querySelector=function(s){var r=q(s);if(r)return r;var m=/^#([\\w-]+)$/.exec(s);return m?make(m[1]):d.createElement('div')};})();</script>")


def ids_html(region):
    """id -> outerHTML for small elements with an id in the removed home content."""
    out = {}
    for m in re.finditer(r'<([a-zA-Z][\w-]*)\b[^>]*\bid="([^"]+)"[^>]*>', region):
        tag, i = m.group(1).lower(), m.group(2)
        if tag in ("input", "img", "br", "hr", "source"):
            out[i] = m.group(0)
            continue
        depth, pos = 1, m.end()
        pat = re.compile(r"<(/?)" + tag + r"\b[^>]*>", re.I)
        while depth:
            n = pat.search(region, pos)
            if not n:
                break
            depth += -1 if n.group(1) else 1
            pos = n.end()
        if depth == 0 and pos - m.start() <= 6000:
            out[i] = region[m.start():pos]
    return out


def slugify(s):
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return re.sub(r"-+", "-", s)


def load_content(niche_dir):
    with open(os.path.join(niche_dir, "content.json")) as f:
        return json.load(f)


def services_for(p, content):
    allsv = content["services"]
    if p.get("services"):
        text = " ".join(p["services"]).lower()
        picked = [s for s in allsv if any(k in text for k in s["match"])]
        if len(picked) >= 4:
            return picked
    return list(allsv)


def cities_for(p):
    out = []
    for c in [p["city"]] + list(p.get("areas") or []):
        if c and c not in out:
            out.append(c)
    return out[:12]


def page_paths(p, content):
    sv = services_for(p, content)
    paths = ["services/"] + [f"services/{s['slug']}/" for s in sv]
    paths += ["areas/"] + [f"areas/{slugify(c)}/" for c in cities_for(p)]
    paths += ["about/", "faq/", "blog/"] + [f"blog/{b['slug']}/" for b in content["blog"]]
    paths += ["contact/"]
    return paths


# ---------- small builders ----------

def _brand(p):
    return p["name"] if re.search(r"plumb", p["name"], re.I) else f'{p["name"]}, local plumber'


def make_title(label, p, where=True):
    st = f'{p["city"]}, {p["state"]}'
    cands = []
    for brand in (_brand(p), p["short_name"] + (" Plumbing" if not re.search(r"plumb", p["short_name"], re.I) else ""), ""):
        t = f"{label} in {st}" if where else label
        if brand:
            t += f" | {brand}"
        cands.append(t)
    for t in cands:
        if len(t) <= 65 and re.search(r"plumb", t, re.I):
            return t
    t = f"Plumber: {label} in {st}" if where else f"Plumber: {label}"
    return t[:65]


def tel(p):
    return f'tel:+1{p["_digits"]}'


def qa_block(faqs, heading):
    items = "".join(f"<details><summary>{H(q)}</summary><p>{a}</p></details>" for q, a in faqs)
    return f'<div class="asx-sec asx-qa"><h2>{H(heading)}</h2>{items}</div>'


def plain(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def hours_text(p):
    if p.get("hours"):
        return H(p["hours"])
    return f'Call {H(p["_display_phone"])} for current hours'


def facts(p, chip):
    cities = cities_for(p)
    lic = H(p["license"]) if p.get("license") else chip("license #", False)
    items = [
        ("Call", f'<a href="{tel(p)}">{H(p["_display_phone"])}</a>'),
        ("Service area", H(", ".join(cities))),
        ("Hours", hours_text(p) + (" · emergencies 24/7" if p.get("emergency_24_7") else "")),
        ("Licensed & insured", f"License # {lic}" if p.get("license") else lic),
    ]
    if p.get("year_founded"):
        items.append(("Serving the area since", H(str(p["year_founded"]))))
    return '<ul class="asx-facts">' + "".join(f"<li><span>{a}</span>{b}</li>" for a, b in items) + "</ul>"


def answer(p, text):
    return f'<div class="asx-ans">{text}</div>'


def lead(p, what, where=None):
    where = where or p["city"]
    others = [c for c in cities_for(p) if c != where][:4]
    near = f" and nearby {H(', '.join(others))}" if others else ""
    base = f"based in {H(p['city'])}, " if where != p["city"] else ""
    return (f'<b>{H(p["name"])}</b> is a local plumber {base}serving <b>{H(where)}, {H(p["state"])}</b>{near}, and {what}. '
            f'Call <a href="{tel(p)}"><b>{H(p["_display_phone"])}</b></a> to book.')


def buttons(p, base):
    return (f'<div class="asx-btns"><a class="asx-btn" href="{tel(p)}">Call {H(p["_display_phone"])}</a>'
            f'<a class="asx-btn alt" href="{base}contact/">Book or ask a question</a></div>')


def band(p, base, line):
    return (f'<div class="asx-sec asx-band"><h2>Talk to a plumber</h2><p>{line}</p>{buttons(p, base)}</div>')


def subnav(base, on, p):
    items = [("", "Home"), ("services/", "Services"), ("areas/", "Areas"), ("about/", "About"),
             ("faq/", "FAQ"), ("blog/", "Tips"), ("contact/", "Contact")]
    return ('<nav aria-label="Site"><ul class="asx-sub">'
            + "".join(f'<li><a href="{base}{u}"{" class=\"on\"" if u == on else ""}>{t}</a></li>' for u, t in items)
            + "</ul></nav>")


def crumbs(base, trail):
    parts = [f'<a href="{base}">Home</a>']
    for url, name in trail[:-1]:
        parts.append(f'<a href="{base}{url}">{H(name)}</a>')
    parts.append(H(trail[-1][1]))
    return '<p class="asx-crumbs">' + " › ".join(parts) + "</p>"


def cost_box(content, cost):
    return f'<div class="asx-cost"><b>{H(cost)}</b><small>{H(content["cost_label"])}</small></div>'


def svc_cards(base, sv, city=None):
    tail = f" in {city}" if city else ""
    return '<div class="asx-cards">' + "".join(
        f'<a class="asx-card" href="{base}services/{s["slug"]}/"><b>{H(s["short"])}{H(tail)}</b><small>{H(s["intro"].split(". ")[0])}.</small></a>'
        for s in sv) + "</div>"


def city_cards(base, p):
    return '<div class="asx-cards">' + "".join(
        f'<a class="asx-card" href="{base}areas/{slugify(c)}/"><b>Plumber in {H(c)}</b><small>Services, questions and how to book in {H(c)}, {H(p["state"])}.</small></a>'
        for c in cities_for(p)) + "</div>"


def general_faqs(p, base):
    cities = cities_for(p)
    emerg = (f"Yes. Call {p['_display_phone']} any time." if p.get("emergency_24_7") else
             f"Call {p['_display_phone']} and say it is urgent; you will get an honest answer on how fast someone can come out. "
             f"In the meantime, turn off your main water shutoff.")
    return [
        ("What areas do you serve?", H(f"{', '.join(cities)}, {p['state']}. Not sure if you are in range? Call {p['_display_phone']}.")),
        ("How do I book a plumber?", f'Call <a href="{tel(p)}">{H(p["_display_phone"])}</a> or use the contact page. Tell us what is going on and when works for you.'),
        ("What are your hours?", (H(p["hours"]) if p.get("hours") else H(f"Call {p['_display_phone']} for current hours."))
         + (" Emergencies 24/7." if p.get("emergency_24_7") else "")),
        ("Do you handle plumbing emergencies?", H(emerg)),
        ("Will I know the price before work starts?", "Ask for a written quote before any work begins. A good plumber explains the problem and the price first, so there are no surprises."),
    ]


def city_faqs(p, c, sv, content):
    hoods = [n for n in (p.get("neighborhoods") or [])][:6]
    ex = {s["slug"]: s for s in sv}
    wh = ex.get("water-heaters") or sv[0]
    dr = ex.get("drain-cleaning") or sv[min(1, len(sv) - 1)]
    out = [
        (f"Do you serve {c}, {p['state']}?", H(f"Yes. {p['name']} serves {c} and nearby "
                                              f"{', '.join([x for x in cities_for(p) if x != c][:4]) or 'areas'}. Call {p['_display_phone']} to book.")),
        (f"How do I get a plumber to my {c} home?", f'Call <a href="{tel(p)}">{H(p["_display_phone"])}</a>. Tell us the problem and your address, and you get an arrival window for {H(c)}.'),
        (f"What plumbing jobs do you handle in {c}?", H("; ".join(s["short"] for s in sv) + ".")),
        (f"Is there a trip fee to {c}?", H(f"Ask when you call. Any service or trip fee for {c} is shared before anyone heads your way.")),
        (f"What does a water heater or drain job cost in {c}?",
         H(f"{wh['short']}: {wh['cost'].split('. What')[0]}. {dr['short']}: {dr['cost'].split('. What')[0]}. These are typical planning ranges to confirm; you get the real price for your {c} home before work starts.")),
    ]
    if hoods and c == p["city"]:
        out.insert(2, (f"Which {c} neighborhoods do you cover?", H(", ".join(hoods) + f", and the rest of {c}.")))
    return out[:6]


# ---------- page bodies ----------

def service_page(p, s, base, sv, content, chip):
    faqs = [(q, H(s["cost"]) + " <small>(" + H(content["cost_label"]) + ")</small>" if a == "COST" else H(a)) for q, a in s["faqs"]]
    faqs.append((f"Do you offer {s['short'].lower()} in {cities_for(p)[1] if len(cities_for(p)) > 1 else p['city']}?",
                 H(f"Yes. We handle {s['short'].lower()} in {', '.join(cities_for(p))}. Call {p['_display_phone']}.")))
    body = (
        crumbs(base, [("services/", "Services"), ("", s["label"])])
        + subnav(base, "services/", p)
        + f'<h1>{H(s["label"])} in {H(p["city"])}, {H(p["state"])}</h1>'
        + answer(p, lead(p, s["answer"]) + " " + H(s["intro"]))
        + facts(p, chip) + buttons(p, base)
        + f'<div class="asx-sec"><h2>What we handle</h2><ul class="asx-list">' + "".join(f"<li>{H(x)}</li>" for x in s["what"]) + "</ul></div>"
        + f'<div class="asx-sec"><h2>Signs you need {H(s["short"].lower())}</h2><ul class="asx-list">' + "".join(f"<li>{H(x)}</li>" for x in s["signs"]) + "</ul></div>"
        + f'<div class="asx-sec"><h2>Typical cost</h2>{cost_box(content, s["cost"])}</div>'
        + qa_block(faqs[:6], "Questions homeowners ask")
        + f'<div class="asx-sec"><h2>Where we do {H(s["short"].lower())}</h2>{city_cards(base, p)}</div>'
        + f'<div class="asx-sec"><h2>Other services</h2>{svc_cards(base, [x for x in sv if x is not s])}</div>'
        + band(p, base, f'{H(s["short"])} in {H(p["city"])} and nearby. Call or send a question.')
    )
    return body, faqs[:6]


def city_page(p, c, base, sv, content, chip):
    faqs = city_faqs(p, c, sv, content)
    others = [x for x in cities_for(p) if x != c]
    body = (
        crumbs(base, [("areas/", "Areas"), ("", f"Plumber in {c}")])
        + subnav(base, "areas/", p)
        + f'<h1>Plumber in {H(c)}, {H(p["state"])}</h1>'
        + answer(p, lead(p, "handles " + ", ".join(s["short"].lower() for s in sv[:5]) + " and more", where=c))
        + facts(p, chip) + buttons(p, base)
        + f'<div class="asx-sec"><h2>Plumbing services in {H(c)}</h2>{svc_cards(base, sv, c)}</div>'
        + qa_block(faqs, f"Questions {c} homeowners ask")
        + f'<div class="asx-sec"><h2>Typical costs in {H(c)}</h2><ul class="asx-list">'
        + "".join(f'<li><a href="{base}services/{s["slug"]}/">{H(s["short"])}</a>: {H(s["cost"].split(". What")[0])}.</li>' for s in sv[:5])
        + f'</ul><p class="asx-meta">{H(content["cost_label"])}</p></div>'
        + (f'<div class="asx-sec"><h2>Nearby areas we serve</h2><p>{" · ".join(f"<a href=\"{base}areas/{slugify(o)}/\">{H(o)}</a>" for o in others)}</p></div>' if others
           else f'<div class="asx-sec"><h2>Around {H(c)}</h2><p>Call {H(p["_display_phone"])} to check if your address is in range.</p></div>')
        + band(p, base, f'Need a plumber in {H(c)}? Call or send a question.')
    )
    return body, faqs


def services_index(p, base, sv, chip):
    faqs = general_faqs(p, base)
    body = (crumbs(base, [("", "Services")]) + subnav(base, "services/", p)
            + f'<h1>Plumbing services in {H(p["city"])}, {H(p["state"])}</h1>'
            + answer(p, lead(p, "handles " + ", ".join(s["short"].lower() for s in sv)))
            + facts(p, chip) + buttons(p, base)
            + f"<div class=\"asx-sec\"><h2>Our services</h2>{svc_cards(base, sv)}</div>"
            + '<div class="asx-sec"><h2>How it works</h2><ol class="asx-list"><li>Call or send a question.</li><li>We find the cause, not just the symptom.</li>'
              '<li>You hear the options and the price before work starts.</li><li>We do the work and walk you through it.</li></ol></div>'
            + qa_block(faqs, "Questions homeowners ask")
            + f"<div class=\"asx-sec\"><h2>Areas we serve</h2>{city_cards(base, p)}</div>"
            + band(p, base, "Tell us what is going on and we will point you to the right fix."))
    return body, faqs


def areas_index(p, base, sv, chip):
    faqs = general_faqs(p, base)
    body = (crumbs(base, [("", "Areas")]) + subnav(base, "areas/", p)
            + f'<h1>Areas we serve around {H(p["city"])}, {H(p["state"])}</h1>'
            + answer(p, lead(p, "serves homes and businesses across " + ", ".join(cities_for(p))))
            + facts(p, chip) + buttons(p, base)
            + f"<div class=\"asx-sec\"><h2>Cities we serve</h2>{city_cards(base, p)}</div>"
            + qa_block(faqs, "Questions homeowners ask")
            + f"<div class=\"asx-sec\"><h2>Services everywhere we work</h2>{svc_cards(base, sv)}</div>"
            + band(p, base, "Not sure if you are in range? Call and ask."))
    return body, faqs


def about_page(p, base, sv, chip):
    about = H(p.get("about") or f'{p["name"]} is a local plumbing company serving {p["city"]} and nearby communities.')
    faqs = [
        ("Where are you located?", H(f"We are based in {p['city']}, {p['state']}"
                                     + (f" at {p['address']}" if p.get("address") else "") + f" and serve {', '.join(cities_for(p))}.")),
        ("What services do you offer?", H("; ".join(s["short"] for s in sv) + ".")),
        ("Are you licensed and insured?", "Yes, licensed and insured. License details: " + (H(p["license"]) if p.get("license") else chip("license #", False)) + "."),
    ]
    if p.get("year_founded"):
        faqs.append(("How long have you been in business?", H(f"Since {p['year_founded']}.")))
    if p.get("owner"):
        faqs.append(("Who owns the company?", H(f"{p['owner']}.")))
    faqs += general_faqs(p, base)[1:4]
    faqs = faqs[:6]
    body = (crumbs(base, [("", "About")]) + subnav(base, "about/", p)
            + f'<h1>About {H(p["name"])}</h1>'
            + answer(p, lead(p, "helps homeowners with " + ", ".join(s["short"].lower() for s in sv[:4]) + " and more"))
            + facts(p, chip)
            + f"<div class=\"asx-sec\"><h2>Who we are</h2><p>{about}</p></div>"
            + f"<div class=\"asx-sec\"><h2>What we do</h2>{svc_cards(base, sv)}</div>"
            + f"<div class=\"asx-sec\"><h2>Where we work</h2>{city_cards(base, p)}</div>"
            + qa_block(faqs, "Questions about us")
            + band(p, base, "Questions about us or your plumbing? Call."))
    return body, faqs


def faq_page(p, base, sv, content, chip):
    groups, allq = [], []
    for s in sv:
        f = [(q, H(s["cost"]) + " <small>(" + H(content["cost_label"]) + ")</small>" if a == "COST" else H(a)) for q, a in s["faqs"]]
        allq += f
        groups.append(f'<div class="asx-sec asx-qa"><h2>{H(s["short"])}</h2>'
                      + "".join(f"<details><summary>{H(q)}</summary><p>{a}</p></details>" for q, a in f)
                      + f'<p><a href="{base}services/{s["slug"]}/">More about {H(s["short"].lower())} →</a></p></div>')
    gen = general_faqs(p, base)
    allq = gen + allq
    body = (crumbs(base, [("", "FAQ")]) + subnav(base, "faq/", p)
            + f'<h1>Plumbing questions, answered</h1>'
            + answer(p, lead(p, "answers the questions homeowners ask most, right here"))
            + facts(p, chip)
            + qa_block(gen, "Booking, hours and service area") + "".join(groups)
            + band(p, base, "Did not see your question? Call and ask."))
    return body, allq


def blog_index(p, base, content, today, chip):
    posts = content["blog"]
    faqs = [(q, H(a)) for b in posts for q, a in b["faqs"][:2]][:6]
    body = (crumbs(base, [("", "Tips")]) + subnav(base, "blog/", p)
            + f'<h1>Plumbing tips from {H(p["name"])}</h1>'
            + answer(p, lead(p, "shares plain-language tips that help you avoid emergencies and spot problems early"))
            + facts(p, chip)
            + '<div class="asx-sec"><h2>Latest tips</h2><div class="asx-cards">'
            + "".join(f'<a class="asx-card" href="{base}blog/{b["slug"]}/"><b>{H(b["title"])}</b><small>{today.strftime("%b %-d, %Y")} · {H(b["summary"])}</small></a>' for b in posts)
            + "</div></div>"
            + qa_block(faqs, "Quick answers")
            + f'<div class="asx-sec"><h2>Services</h2>{svc_cards(base, [s for s in content["services"]][:4])}</div>'
            + band(p, base, "Have a question that is not here? Call."))
    return body, faqs


def blog_post(p, b, base, today, chip):
    faqs = [(q, H(a)) for q, a in b["faqs"]]
    body = (crumbs(base, [("blog/", "Tips"), ("", b["title"])]) + subnav(base, "blog/", p)
            + f'<h1>{H(b["title"])}</h1>'
            + f'<p class="asx-meta">Published <time datetime="{today.isoformat()}">{today.strftime("%b %-d, %Y")}</time> · {H(p["name"])}</p>'
            + answer(p, H(b["summary"]) + f' Questions? {H(p["name"])} is a local plumber in {H(p["city"])}, {H(p["state"])}: '
                     f'call <a href="{tel(p)}"><b>{H(p["_display_phone"])}</b></a>.')
            + "".join(f"<div class=\"asx-sec\"><h2>{H(h)}</h2><p>{H(t)}</p></div>" for h, t in b["body"])
            + qa_block(faqs, "Questions homeowners ask")
            + band(p, base, "Rather have a plumber handle it? Call."))
    return body, faqs


def contact_page(p, base, chip):
    import urllib.parse
    q = urllib.parse.quote(f'{p["city"]}, {p["state"]}')
    faqs = general_faqs(p, base) + [("What should I have ready when I call?",
                                     "Your address, what is happening and when it started, and photos if you can take them. Know where your main water shutoff is in case you need it.")]
    body = (crumbs(base, [("", "Contact")]) + subnav(base, "contact/", p)
            + f'<h1>Contact {H(p["name"])}</h1>'
            + answer(p, lead(p, "is easy to reach"))
            + facts(p, chip) + buttons(p, base)
            + f'<div class="asx-sec"><h2>Call us</h2><p><a class="asx-btn" href="{tel(p)}">Call {H(p["_display_phone"])}</a></p></div>'
            + f'<div class="asx-sec"><h2>Hours</h2><p>{hours_text(p)}{" · emergencies 24/7" if p.get("emergency_24_7") else ""}</p></div>'
            + f'<div class="asx-sec"><h2>Where we work</h2><p>{H(", ".join(cities_for(p)))}</p>'
              f'<iframe title="Service area map" loading="lazy" style="width:100%;height:320px;border:0;border-radius:12px" '
              f'src="https://maps.google.com/maps?q={q}&amp;z=10&amp;output=embed"></iframe></div>'
            + qa_block(faqs[:6], "Questions before you call")
            + band(p, base, "Fastest way to a plumber: call."))
    return body, faqs[:6]


# ---------- JSON-LD ----------

def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def page_ld(p, niche, biz_json, url, trail, faqs, service=None, base_url=None):
    out = [biz_json]
    items = [{"@type": "ListItem", "position": 1, "name": "Home", "item": base_url}]
    for i, (u, name) in enumerate(trail, start=2):
        items.append({"@type": "ListItem", "position": i, "name": name, "item": base_url + u if u else url})
    out.append(ld({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}))
    if service:
        out.append(ld({"@context": "https://schema.org", "@type": "Service", "name": service["label"],
                       "serviceType": service["short"], "url": url,
                       "areaServed": cities_for(p),
                       "provider": {"@type": niche["schema_type"], "name": p["name"],
                                    "telephone": f'+1-{p["_digits"][:3]}-{p["_digits"][3:6]}-{p["_digits"][6:]}'}}))
    qs = [{"@type": "Question", "name": plain(q), "acceptedAnswer": {"@type": "Answer", "text": plain(a)}}
          for q, a in faqs if "asx-fill" not in a]
    if qs:
        out.append(ld({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": qs}))
    return "".join(out)


# ---------- assembling a page into the template shell ----------

def main_region(doc):
    """(start, end) of the swappable content in the template's home page."""
    b = doc.find("<body")
    m = re.compile(r"<main\b[^>]*>").search(doc, b)
    if m:
        return m.end(), doc.find("</main>", m.end())
    m = re.compile(r'<div class="main" id="top">').search(doc, b)  # t5: sidebar layout
    if m:
        ins = doc.find('<div class="in">', m.end())
        foot = doc.find("<footer", ins)
        close = doc.rfind("</div>", ins, foot)
        return ins + len('<div class="in">'), close
    raise ValueError("no main region")


def wrap_scripts(doc):
    def w(m):
        attrs, code = m.group(1), m.group(2)
        if "ld+json" in attrs or "src=" in attrs:
            return m.group(0)
        return f"<script{attrs}>try{{{code}\n}}catch(e){{}}</script>"
    return re.sub(r"<script([^>]*)>([\s\S]*?)</script>", w, doc)


def shell(home_doc, key, body_html, title, desc, canon, ld_html, home_url, bar_html):
    doc = home_doc
    s, e = main_region(doc)
    removed_ids = ids_html(doc[s:e])
    tpl_js = " ".join(c for a, c in re.findall(r"<script([^>]*)>([\s\S]*?)</script>", doc) if "ld+json" not in a)
    # never rebuild headings or big blocks: the rebuilt copy only needs the element itself
    removed_ids = {i: (f'<div id="{i}"></div>' if re.search(r"<h[1-6]\b", h) else h)
                   for i, h in removed_ids.items() if i in tpl_js}
    globals_ = sorted(i for i in removed_ids if re.search(r"(?<![\w'\"#.$-])" + re.escape(i) + r"(?![\w'\"-])", tpl_js))
    p_var, a_var, on = VARMAP.get(key, ("--ink", "--ink", "#fff"))
    content = (f'<div class="asx-pg" style="--P:var({p_var});--A:var({a_var});--ON:{on}">{body_html}</div>')
    doc = doc[:s] + content + doc[e:]
    # template in-page anchors point back to the home page
    head_end = doc.find("</head>")
    head, rest = doc[:head_end], doc[head_end:]
    rest = re.sub(r'href="#(?!")([^"]*)"', lambda m: f'href="{home_url}#{m.group(1)}"' if m.group(1) not in ("", "top")
                  else f'href="{home_url}"', rest)
    doc = head + rest
    doc = re.sub(r'<script type="application/ld\+json">[\s\S]*?</script>', "", doc)
    doc = re.sub(r"<title>[\s\S]*?</title>", f"<title>{H(title)}</title>", doc, count=1)
    doc = re.sub(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{H(desc, quote=True)}">', doc, count=1)
    doc = re.sub(r'<link rel="canonical" href="[^"]*">', f'<link rel="canonical" href="{H(canon, quote=True)}">', doc, count=1)
    doc = doc.replace("</head>", ld_html + f"<style>{PAGE_CSS}</style></head>", 1)
    doc = re.sub(r'<div class="asx-bar"[\s\S]*?</a></div>', lambda m: bar_html, doc, count=1)
    doc = wrap_scripts(doc)
    # template scripts that read elements as globals (window.find, window.msv...): give them the rebuilt ones
    pre = ("<script>(function(){var I=" + json.dumps(globals_) + ";I.forEach(function(i){"
           "if(/^[A-Za-z_$][\\w$]*$/.test(i)&&!window.__asxHas(i)){try{window[i]=window.__asxMake(i)}catch(e){}}})})();</script>")
    k = doc.find("<script>try{")
    if k >= 0:
        doc = doc[:k] + shim(removed_ids) + pre + doc[k:]
    return doc


def explore_section(p, base, sv, key):
    p_var, a_var, on = VARMAP.get(key, ("--ink", "--ink", "#fff"))
    links = " · ".join(f'<a href="{base}services/{s["slug"]}/">{H(s["short"])}</a>' for s in sv)
    areas = " · ".join(f'<a href="{base}areas/{slugify(c)}/">{H(c)}</a>' for c in cities_for(p))
    return (f'<section class="asx-explore asx-pg" style="--P:var({p_var});--A:var({a_var});--ON:{on}">'
            f'<h2>Explore {H(p["name"])}</h2>{subnav(base, None, p)}'
            f'<p><b>Services:</b> {links}</p><p><b>Areas:</b> {areas}</p>'
            f'<p><a href="{base}faq/">Plumbing questions, answered</a> · <a href="{base}blog/">Tips</a> · '
            f'<a href="{base}about/">About</a> · <a href="{base}contact/">Contact</a></p></section>'
            f"<style>{PAGE_CSS}</style>")


def add_explore_to_home(doc, p, base, sv, key):
    s, e = main_region(doc)
    return doc[:e] + explore_section(p, base, sv, key) + doc[e:]


def build_pages(home_doc, key, p, niche, niche_dir, base, today, chip, biz_json, bar_for):
    """Returns {relative_path: html} for every subpage of one theme tree.
    base = "/slug/" or "/slug/tN/"; bar_for(subpath) -> preview bar html."""
    content = load_content(niche_dir)
    sv = services_for(p, content)
    root = "https://demo.aispeaks.io"
    base_url = root + base
    pages = {}

    def add(rel, body_faqs, title, desc, trail, service=None):
        body, faqs = body_faqs
        url = base_url + rel
        ldh = page_ld(p, niche, biz_json, url, trail, faqs, service, base_url)
        pages[rel] = shell(home_doc, key, body, title, desc, url, ldh, base, bar_for(rel))

    def d(txt):
        return re.sub(r"\s+", " ", txt).strip()[:300]

    for s in sv:
        rel = f"services/{s['slug']}/"
        add(rel, service_page(p, s, base, sv, content, chip), make_title(s["label"], p),
            d(f"{p['name']} {s['answer']} in {p['city']}, {p['state']} and nearby. {s['intro'].split('. ')[0]}. Call {p['_display_phone']}."),
            [("services/", "Services"), (rel, s["label"])], service=s)
    for c in cities_for(p):
        rel = f"areas/{slugify(c)}/"
        add(rel, city_page(p, c, base, sv, content, chip), make_title("Plumber", dict(p, city=c)),
            d(f"Plumber in {c}, {p['state']}: {p['name']} handles {', '.join(s['short'].lower() for s in sv[:4])} and more. Questions answered. Call {p['_display_phone']}."),
            [("areas/", "Areas"), (rel, f"Plumber in {c}")])
    add("services/", services_index(p, base, sv, chip), make_title("Plumbing Services", p),
        d(f"Plumbing services from {p['name']} in {p['city']}, {p['state']}: {', '.join(s['short'].lower() for s in sv)}. Call {p['_display_phone']}."),
        [("services/", "Services")])
    add("areas/", areas_index(p, base, sv, chip), make_title("Areas We Serve", p),
        d(f"{p['name']} serves {', '.join(cities_for(p))}, {p['state']}. Find your city, see services and get answers. Call {p['_display_phone']}."),
        [("areas/", "Areas")])
    add("about/", about_page(p, base, sv, chip), make_title("About Us", p),
        d(f"About {p['name']}, a local plumber in {p['city']}, {p['state']} serving {', '.join(cities_for(p)[:4])}. Call {p['_display_phone']}."),
        [("about/", "About")])
    add("faq/", faq_page(p, base, sv, content, chip), make_title("Plumbing FAQ", p),
        d(f"Answers to common plumbing questions from {p['name']} in {p['city']}, {p['state']}: costs, water heaters, drains, leaks and more. Call {p['_display_phone']}."),
        [("faq/", "FAQ")])
    add("blog/", blog_index(p, base, content, today, chip), make_title("Plumbing Tips", p),
        d(f"Plain-language plumbing tips from {p['name']} in {p['city']}, {p['state']}: shutoff valves, water heaters, drains. Call {p['_display_phone']}."),
        [("blog/", "Tips")])
    for b in content["blog"]:
        rel = f"blog/{b['slug']}/"
        add(rel, blog_post(p, b, base, today, chip), make_title(b.get("short") or b["title"], p),
            d(f"{b['summary']} From {p['name']}, a local plumber in {p['city']}, {p['state']}. Call {p['_display_phone']}."),
            [("blog/", "Tips"), (rel, b["title"])])
    add("contact/", contact_page(p, base, chip), make_title("Contact", p),
        d(f"Contact {p['name']} in {p['city']}, {p['state']}. Call {p['_display_phone']}. Serving {', '.join(cities_for(p)[:5])}."),
        [("contact/", "Contact")])
    return pages
