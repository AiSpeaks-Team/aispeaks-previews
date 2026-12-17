"""Client Launch: turn a signed client's demo into the launch package for their GHL website.

    python3 engine/client_launch.py CLIENT.json --plan gold --domain https://www.clientsite.com [--out DIR]
    python3 engine/client_launch.py verify --sitemap https://www.clientsite.com/sitemap.xml   # after-score, run where the site is reachable

What it builds (in OUT/<slug>-<plan>/):
  site/                 every page as a full HTML file, laid out by URL path, plus robots.txt, sitemap.xml, llms.txt.
                        This is the reference copy we audit with signal_audit.
  ghl/pages/<name>/     what goes into each GHL website page:
                          seo.json        Page Settings > SEO Meta Data (title, description, canonical, social image)
                          schema.json     SEO & AI search optimization > Schema Markup > JSON View (one entry per block)
                          body.html       one Custom JS/HTML element, full width, no padding (styles + content + scripts)
                          head_schema.html  fallback: the same JSON-LD as <script> tags for the page's head tracking code
  ghl/blog/<slug>.json  create-blog-post payloads (status DRAFT) for the GHL Blog (Gold and up)
  ghl/domain/           robots.txt and llms.txt to paste into the domain settings; sitemap-pages.txt lists what to tick
  CHECKLIST.md          the launch steps, marked UI / API / CLIENT / ALFRED
  launch_report.json    plan, pages, blockers, city-page uniqueness, Signal score and the path to 100

Plans (Ai Speaks SaaS plans):
  silver    5 pages: home, services (one section per service), areas (one section per city), about + FAQ, contact
  gold      + a page per core service, 3-5 city pages (launch_cities or the main city + first areas), FAQ hub,
            tips index + posts (posts go to the GHL Blog)
  platinum  + a page for every city served + cost-guide pages (hub + one per service)
  diamond   same site as platinum (ads and landing pages are run by the ads workstream)

Honesty: same rules as the demo. Any fact the client has not confirmed (shown in the demo as a "confirmed with you"
chip) is removed from the live pages and listed as a fact to collect. Typical cost ranges stay labeled as planning
ranges until the client's own prices are in the client file ("prices": {service-slug: "text"}).
"""
import argparse
import copy
import datetime as dt
import html
import itertools
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build as B  # noqa: E402
import pages as PG  # noqa: E402
import signal_audit as SA  # noqa: E402

H = html.escape
PLANS = ("silver", "gold", "platinum", "diamond")
DEMO_RE = re.compile(r"https://demo\.aispeaks\.io/(?!niches/)")
# city pages more alike than this (5-word shingles, names masked) read as doorway pages
SIM_LIMIT = 0.72
UNIQUE_SHARE = 0.20   # at least this share of a city page's wording found on no other city page ...
NOTES_MIN = 120       # ... from at least this many words of real local notes (city_notes) per city


# ---------- helpers ----------

def remove_element(doc, open_re):
    """Remove the first element whose opening tag matches open_re, counting nested tags of the same name."""
    m = re.search(open_re, doc)
    if not m:
        return doc
    tag = re.match(r"<(\w+)", m.group(0)).group(1)
    i, depth = m.end(), 1
    tok = re.compile(rf"<{tag}\b[^>]*>|</{tag}>", re.I)
    while depth:
        t = tok.search(doc, i)
        if not t:
            return doc
        depth += -1 if t.group(0).startswith("</") else 1
        i = t.end()
    return doc[:m.start()] + doc[i:]


def strip_preview(doc):
    """Remove everything that only belongs on a demo: preview bar, expiry box and timer, demo chat."""
    doc = remove_element(doc, r'<div class="asx-bar"[^>]*>')
    doc = remove_element(doc, r'<div class="asx-exp"[^>]*>')
    doc = re.sub(r"<script>\(function\(\)\{var E=new Date\([\s\S]*?</script>", "", doc)
    doc = remove_element(doc, r'<div class="chat" id="chat"[^>]*>')
    doc = remove_element(doc, r'<button class="chatbtn"[^>]*>')
    doc = doc.replace(" Preview site built by Ai Speaks.", "").replace("Preview site built by Ai Speaks.", "")
    doc = re.sub(r"<span>[^<]*built by Ai Speaks[^<]*</span>", "", doc)
    return doc


def drop_unconfirmed(doc):
    """Unconfirmed facts never ship: drop the list item / Q&A that holds a 'confirmed with you' chip."""
    found = sorted(set(html.unescape(x) for x in re.findall(r'<span class="asx-fill"[^>]*>([^<]*)</span>', doc)))
    doc = re.sub(r"<li>(?:(?!</li>)[\s\S])*?asx-fill[\s\S]*?</li>", "", doc)
    doc = re.sub(r"<details>(?:(?!</details>)[\s\S])*?asx-fill[\s\S]*?</details>", "", doc)
    doc = re.sub(r'<span class="asx-fill"[^>]*>([^<]*)</span>', "", doc)
    return doc, found


def short(t, n):
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def blog_html(body, p, domain):
    """Post body for the GHL Blog: the blog template prints the title as the page H1, so ours drops to H2;
    breadcrumbs and the site sub-nav are left to the blog template."""
    body = DEMO_RE.sub(domain + "/", body)
    body = re.sub(r'<p class="asx-crumbs">[\s\S]*?</p>', "", body, count=1)
    body = re.sub(r'<nav aria-label="Site">[\s\S]*?</nav>', "", body, count=1)
    body = re.sub(r"<h1>[\s\S]*?</h1>", "", body, count=1)
    c = p.get("colors") or {}
    style = f'--P:{c.get("primary", "#0b3b60")};--A:{c.get("accent", "#f59e0b")};--ON:#fff'
    return f'<style>{PG.PAGE_CSS}</style><div class="asx-pg" style="{style}">{body}</div>'


def page_name(rel):
    return "home" if rel == "" else rel.strip("/").replace("/", "--")


def visible(doc):
    return SA.visible_text(doc)


def main_text(doc):
    m = re.search(r'<div class="asx-pg"[\s\S]*', doc)
    return visible(m.group(0) if m else doc)


def shingles(text, n=5):
    w = re.findall(r"[a-z0-9$']+", text.lower())
    return set(tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1))), set(w)


# ---------- plan-specific page bodies ----------

def services_hub_full(p, base, sv, content, chip, own_pages):
    """Services page with a section per service that has no page of its own (Silver: all of them)."""
    body, faqs = PG.services_index(p, base, sv, chip)
    secs = ""
    for s in sv:
        if f"services/{s['slug']}/" in own_pages:
            continue
        secs += (f'<div class="asx-sec" id="{s["slug"]}"><h2>{H(s["label"])} in {H(p["city"])}</h2>'
                 f'<p>{H(p["name"])} {H(s["answer"])}. {H(s["intro"])}</p>'
                 '<ul class="asx-list">' + "".join(f"<li>{H(x)}</li>" for x in s["what"][:4]) + "</ul>"
                 f"{PG.cost_box(content, s['cost'])}</div>")
    if secs:
        body = body.replace('<div class="asx-sec asx-qa">', secs + '<div class="asx-sec asx-qa">', 1)
    return body, faqs


def city_section(p, c, sv):
    notes = city_notes(p, c)
    return (f'<div class="asx-sec" id="{PG.slugify(c)}"><h2>Plumber in {H(c)}, {H(p["state"])}</h2>'
            f'<p>{PG.lead(p, "handles " + ", ".join(s["short"].lower() for s in sv[:4]) + " and more", where=c)}</p>'
            + (f"<p>{H(notes)}</p>" if notes else "") + "</div>")


def areas_hub_full(p, base, sv, chip, own_pages):
    body, faqs = PG.areas_index(p, base, sv, chip)
    secs = "".join(city_section(p, c, sv) for c in PG.cities_for(p) if f"areas/{PG.slugify(c)}/" not in own_pages)
    if secs:
        body = body.replace('<div class="asx-sec asx-qa">', secs + '<div class="asx-sec asx-qa">', 1)
    return body, faqs


def about_faq(p, base, sv, content, chip):
    body, faqs = PG.about_page(p, base, sv, chip)
    more = []
    for s in sv[:6]:
        q, a = s["faqs"][0]
        more.append((q, H(s["cost"]) + " <small>(" + H(content["cost_label"]) + ")</small>" if a == "COST" else H(a)))
    body = body.replace('<div class="asx-sec asx-band">', PG.qa_block(more, "Common plumbing questions") + '<div class="asx-sec asx-band">', 1)
    return body, faqs + more


def city_notes(p, c):
    n = (p.get("city_notes") or {}).get(c)
    if isinstance(n, list):
        n = " ".join(n)
    return (n or "").strip()


def city_page_local(p, c, base, sv, content, chip):
    body, faqs = PG.city_page(p, c, base, sv, content, chip)
    notes = city_notes(p, c)
    if notes:
        sec = f'<div class="asx-sec"><h2>Plumbing in {H(c)}: what we see locally</h2>' + "".join(
            f"<p>{H(x.strip())}</p>" for x in re.split(r"\n\s*\n", notes) if x.strip()) + "</div>"
        body = body.replace('<div class="asx-sec asx-qa">', sec + '<div class="asx-sec asx-qa">', 1)
    return body, faqs


def factors(cost):
    parts = cost.split("What moves the price:")
    rng = parts[0].strip().rstrip(".")
    fac = [x.strip().rstrip(".") for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", parts[1])] if len(parts) > 1 else []
    return rng, [f for f in fac if f]


def cost_page(p, s, base, sv, content, chip):
    rng, fac = factors(s["cost"])
    cities = PG.cities_for(p)
    faqs = [(q, H(s["cost"]) + " <small>(" + H(content["cost_label"]) + ")</small>" if a == "COST" else H(a)) for q, a in s["faqs"]]
    faqs.insert(0, (f"How much does {s['short'].lower()} cost in {p['city']}?",
                    H(f"{rng}. {content['cost_label']}")))
    faqs = faqs[:6]
    body = (PG.crumbs(base, [("cost/", "Cost guides"), ("", f"{s['short']} cost")]) + PG.subnav(base, None, p)
            + f'<h1>How much does {H(s["short"].lower())} cost in {H(p["city"])}, {H(p["state"])}?</h1>'
            + PG.answer(p, f"<b>{H(rng)}.</b> " + H(content["cost_label"]) + " "
                        + PG.lead(p, "gives you the price before any work starts"))
            + PG.facts(p, chip) + PG.buttons(p, base)
            + f'<div class="asx-sec"><h2>Typical price ranges</h2>{PG.cost_box(content, s["cost"])}</div>'
            + ('<div class="asx-sec"><h2>What moves the price</h2><ul class="asx-list">'
               + "".join(f"<li>{H(x[0].upper() + x[1:])}</li>" for x in fac) + "</ul></div>" if fac else "")
            + '<div class="asx-sec"><h2>Catch it early and pay less</h2><ul class="asx-list">'
            + "".join(f"<li>{H(x)}</li>" for x in s["signs"]) + "</ul></div>"
            + PG.qa_block(faqs, "Cost questions homeowners ask")
            + f'<div class="asx-sec"><h2>Costs in nearby areas</h2><p>The same ranges apply across '
              f'{H(", ".join(cities))}. Ask about any trip fee for your address when you call.</p></div>'
            + f'<div class="asx-sec"><h2>Related</h2><p><a href="{base}services/{s["slug"]}/">{H(s["label"])}</a> · '
              f'<a href="{base}cost/">All cost guides</a></p></div>'
            + PG.band(p, base, f'Want a real price for {H(s["short"].lower())}? Call.'))
    return body, faqs


def cost_hub(p, base, sv, content, chip):
    faqs = [(f"How much does {s['short'].lower()} cost?", H(factors(s["cost"])[0] + ".")) for s in sv[:6]]
    body = (PG.crumbs(base, [("", "Cost guides")]) + PG.subnav(base, None, p)
            + f'<h1>Plumbing costs in {H(p["city"])}, {H(p["state"])}</h1>'
            + PG.answer(p, PG.lead(p, "explains what common plumbing jobs cost, before you call"))
            + PG.facts(p, chip)
            + '<div class="asx-sec"><h2>Cost guides</h2><div class="asx-cards">'
            + "".join(f'<a class="asx-card" href="{base}cost/{s["slug"]}/"><b>{H(s["short"])} cost</b>'
                      f'<small>{H(factors(s["cost"])[0])}.</small></a>' for s in sv) + "</div>"
            + f'<p class="asx-meta">{H(content["cost_label"])}</p></div>'
            + '<div class="asx-sec"><h2>How pricing works</h2><ol class="asx-list"><li>Tell us what is going on.</li>'
              '<li>We find the cause and explain the options.</li><li>You get the price before any work starts.</li></ol></div>'
            + PG.qa_block(faqs, "Quick cost answers")
            + f'<div class="asx-sec"><h2>Areas we serve</h2><p>{H(", ".join(PG.cities_for(p)))}, {H(p["state"])}.</p></div>'
            + PG.band(p, base, "Get the real price for your home. Call."))
    return body, faqs


# ---------- link repair ----------

def repair_links(doc, have):
    """Point links at pages this plan does not include to the right section (or drop them from nav)."""
    def target(path):
        if path in have:
            return path
        m = re.fullmatch(r"/(services|areas|cost)/([^/]+)/", path)
        if m and f"/{m.group(1)}/" in have:
            return f"/{m.group(1)}/#{m.group(2)}" if m.group(1) != "cost" else f"/services/#{m.group(2)}"
        if path == "/faq/" and "/about/" in have:
            return "/about/"
        if path.startswith("/blog/") and "/blog/" in have:
            return "/blog/"
        return None

    def li(m):
        t = target(m.group(1))
        return m.group(0) if t == m.group(1) else ("" if t is None else m.group(0).replace(f'href="{m.group(1)}"', f'href="{t}"'))
    doc = re.sub(r'<li><a href="(/[^"#]*)"[^>]*>[^<]*</a></li>', li, doc)

    def a(m):
        path, frag = m.group(2), m.group(3) or ""
        t = target(path)
        if t == path:
            return m.group(0)
        if t is None:
            return m.group(5)
        return m.group(0).replace(f'href="{path}{frag}"', f'href="{t}"', 1)
    return re.sub(r'<a ([^>]*?)href="(/[^"#]*)(#[^"]*)?"([^>]*)>([\s\S]*?)</a>', a, doc)


# ---------- build ----------

def plan_paths(p, plan, sv, content):
    cities = PG.cities_for(p)
    paths = ["", "services/", "areas/", "about/", "contact/"]
    if plan == "silver":
        return paths, []
    picked = p.get("launch_cities") or cities[:5]
    if plan in ("platinum", "diamond"):
        picked = cities
    picked = [c for c in picked if c in cities]
    paths += [f"services/{s['slug']}/" for s in sv]
    paths += [f"areas/{PG.slugify(c)}/" for c in picked]
    paths += ["faq/", "blog/"]
    if plan in ("platinum", "diamond"):
        paths += ["cost/"] + [f"cost/{s['slug']}/" for s in sv]
    return paths, picked


def build_launch(client_path, plan, domain, out, niche_name="plumbing", today=None, blog_path="/blog/"):
    today = today or dt.date.today()
    domain = domain.rstrip("/")
    niche_dir = os.path.join(B.ROOT, "niches", niche_name)
    with open(os.path.join(niche_dir, "niche.json")) as f:
        niche = json.load(f)
    p = B.load_prospect(client_path)
    p["launch_indexable"] = True
    p["website"] = domain
    content = copy.deepcopy(PG.load_content(niche_dir))
    if p.get("prices"):  # the client's own confirmed prices replace the planning ranges (Signal A10)
        for s in content["services"]:
            if p["prices"].get(s["slug"]):
                s["cost"] = p["prices"][s["slug"]]
        content["cost_label"] = f"Prices from {p['name']}. Your exact price is confirmed in a written quote before work starts."
    PG.load_content = lambda _d, c=content: c  # build_pages and helpers read the launch copy
    sv = PG.services_for(p, content)
    p_ld = dict(p)
    if not p.get("services"):
        p_ld["services"] = [s["label"] for s in sv]
    biz_json = '<script type="application/ld+json">' + B.build_jsonld(p_ld, niche["schema_type"]) + "</script>"

    key = p["theme"]
    cfg = niche["templates"][key]
    with open(os.path.join(niche_dir, "templates", cfg["file"])) as f:
        tpl = f.read()
    B.OPEN_PING_URL = ""  # no demo tracking on a client site
    home = B.render(tpl, key, cfg, niche, p, today + dt.timedelta(days=3650), today)
    home = strip_preview(home)

    paths, picked = plan_paths(p, plan, sv, content)
    own = set(paths)
    base = "/"
    base_url = domain + "/"
    docs = {}

    def add(rel, body_faqs, title, desc, trail, service=None):
        body, faqs = body_faqs
        url = base_url + rel
        ldh = PG.page_ld(p, niche, biz_json, url, trail, faqs, service, base_url)
        docs[rel] = PG.shell(home, key, body, title, desc, url, ldh, base, "")

    def d(t):
        return re.sub(r"\s+", " ", t).strip()[:300]

    T = PG.make_title
    nm, ph, city, st = p["name"], p["_display_phone"], p["city"], p["state"]
    if plan == "silver":
        add("services/", services_hub_full(p, base, sv, content, B.chip, own), T("Plumbing Services", p),
            d(f"Plumbing services from {nm} in {city}, {st}: {', '.join(s['short'].lower() for s in sv)}. Typical costs and answers. Call {ph}."),
            [("services/", "Services")])
        add("about/", about_faq(p, base, sv, content, B.chip), T("About Us & FAQ", p),
            d(f"About {nm}, a local plumber in {city}, {st}, plus answers to common plumbing questions. Call {ph}."),
            [("about/", "About")])
    else:
        add("services/", PG.services_index(p, base, sv, B.chip), T("Plumbing Services", p),
            d(f"Plumbing services from {nm} in {city}, {st}: {', '.join(s['short'].lower() for s in sv)}. Call {ph}."),
            [("services/", "Services")])
        add("about/", PG.about_page(p, base, sv, B.chip), T("About Us", p),
            d(f"About {nm}, a local plumber in {city}, {st} serving {', '.join(PG.cities_for(p)[:4])}. Call {ph}."),
            [("about/", "About")])
        add("faq/", PG.faq_page(p, base, sv, content, B.chip), T("Plumbing FAQ", p),
            d(f"Answers to common plumbing questions from {nm} in {city}, {st}: costs, water heaters, drains, leaks and more. Call {ph}."),
            [("faq/", "FAQ")])
        add("blog/", PG.blog_index(p, base, content, today, B.chip), T("Plumbing Tips", p),
            d(f"Plain-language plumbing tips from {nm} in {city}, {st}. Call {ph}."), [("blog/", "Tips")])
        for s in sv:
            rel = f"services/{s['slug']}/"
            b, fq = PG.service_page(p, s, base, sv, content, B.chip)
            if "cost/" in own:
                b = b.replace(PG.cost_box(content, s["cost"]) + "</div>",
                              PG.cost_box(content, s["cost"]) + f'<p><a href="{base}cost/{s["slug"]}/">Full {H(s["short"].lower())} cost guide →</a></p></div>', 1)
            add(rel, (b, fq), T(s["label"], p),
                d(f"{nm} {s['answer']} in {city}, {st} and nearby. {s['intro'].split('. ')[0]}. Call {ph}."),
                [("services/", "Services"), (rel, s["label"])], service=s)
        for c in picked:
            rel = f"areas/{PG.slugify(c)}/"
            add(rel, city_page_local(p, c, base, sv, content, B.chip), T("Plumber", dict(p, city=c)),
                d(f"Plumber in {c}, {st}: {nm} handles {', '.join(s['short'].lower() for s in sv[:4])} and more. Call {ph}."),
                [("areas/", "Areas"), (rel, f"Plumber in {c}")])
        if "cost/" in own:
            add("cost/", cost_hub(p, base, sv, content, B.chip), T("Plumbing Costs", p),
                d(f"What plumbing jobs cost in {city}, {st}: {', '.join(s['short'].lower() for s in sv[:5])}. From {nm}. Call {ph}."),
                [("cost/", "Cost guides")])
            for s in sv:
                rel = f"cost/{s['slug']}/"
                add(rel, cost_page(p, s, base, sv, content, B.chip), T(f"{s['short']} Cost", p),
                    d(f"How much {s['short'].lower()} costs in {city}, {st}: {factors(s['cost'])[0]}. What moves the price, from {nm}. Call {ph}."),
                    [("cost/", "Cost guides"), (rel, f"{s['short']} cost")])
    add("areas/", areas_hub_full(p, base, sv, B.chip, own), T("Areas We Serve", p),
        d(f"{nm} serves {', '.join(PG.cities_for(p))}, {st}. Services and answers for each city. Call {ph}."),
        [("areas/", "Areas")])
    add("contact/", PG.contact_page(p, base, B.chip), T("Contact", p),
        d(f"Contact {nm} in {city}, {st}. Call {ph}. Serving {', '.join(PG.cities_for(p)[:5])}."), [("contact/", "Contact")])
    docs[""] = PG.add_explore_to_home(home, p, base, sv, key)

    # blog posts: shipped to the GHL Blog, linked from the tips page
    posts = []
    if plan != "silver":
        for b in content["blog"]:
            body, faqs = PG.blog_post(p, b, base, today, B.chip)
            posts.append((b, body, faqs))
    post_docs = {}  # reference copies of the blog posts (audit + preview only; they ship through the GHL Blog)
    for b, body, faqs in posts:
        rel = blog_path.strip("/") + f"/{b['slug']}/"
        url = base_url + rel
        post_docs[rel] = PG.shell(home, key, body, T(b.get("short") or b["title"], p), d(f"{b['summary']} From {nm}. Call {ph}."),
                                  url, PG.page_ld(p, niche, biz_json, url, [("blog/", "Tips"), (rel, b["title"])], faqs, None, base_url), base, "")

    have = {"/" + r for r in docs} | ({blog_path + b["slug"] + "/" for b, _, _ in posts} if blog_path == "/blog/" else set())
    unconfirmed, leftovers = set(), {}
    for rel in list(docs):
        doc = DEMO_RE.sub(domain + "/", docs[rel])
        doc = doc.replace(f"{domain}/{p['slug']}/", domain + "/")
        doc = repair_links(doc, have)
        doc, miss = drop_unconfirmed(doc)
        unconfirmed |= set(miss)
        if rel == "":
            doc = home_faqs(doc, p, base)
            doc = PG.wrap_scripts(doc)
        docs[rel] = doc

    for rel in list(post_docs):
        post_docs[rel], _ = drop_unconfirmed(repair_links(DEMO_RE.sub(domain + "/", post_docs[rel]), have))
    root = os.path.join(out, f"{p['slug']}-{plan}")
    site = os.path.join(root, "site")
    for rel, doc in list(docs.items()) + list(post_docs.items()):
        os.makedirs(os.path.join(site, rel), exist_ok=True)
        with open(os.path.join(site, rel, "index.html"), "w") as f:
            f.write(doc)

    # domain files
    urls = [domain + "/" + r for r in sorted(docs, key=lambda r: (r.count("/"), r))]
    urls += [domain + blog_path + b["slug"] + "/" for b, _, _ in posts]
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "PerplexityBot",
            "Google-Extended", "Bingbot", "Googlebot", "Applebot"]
    robots = ("".join(f"User-agent: {b}\nAllow: /\n\n" for b in bots) + "User-agent: *\nAllow: /\n\n"
              + f"Sitemap: {domain}/sitemap.xml\n")
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               + "".join(f"  <url><loc>{H(u)}</loc><lastmod>{today.isoformat()}</lastmod></url>\n" for u in urls) + "</urlset>\n")
    pro = niche.get("ghl_fields", {}).get("niche_pro", "pro")
    L = [f"# {p['name']}", "", f"> Local {pro} in {city}, {st}. Call {ph}.", "", "## Facts", f"- Phone: {ph}",
         f"- Service area: {', '.join(PG.cities_for(p))}, {st}"]
    if p.get("address"):
        L.append(f"- Address: {p['address']}, {city}, {st} {p.get('zip', '')}".rstrip())
    L.append(f"- Hours: {p['hours']}" if p.get("hours") else f"- Hours: call {ph}")
    if p.get("emergency_24_7"):
        L.append("- Emergency service: 24/7")
    if p.get("year_founded"):
        L.append(f"- In business since: {p['year_founded']}")
    L += ["", "## Services"] + [f"- [{s['label']}]({domain}/services/{s['slug']}/)" if f"services/{s['slug']}/" in own
                                 else f"- {s['label']}" for s in sv]
    L += ["", "## Pages"] + [f"- [{(u[len(domain) + 1:].strip('/') or 'Home')}]({u})" for u in urls]
    llms = "\n".join(L) + "\n"
    for nm_, body in (("robots.txt", robots), ("sitemap.xml", sitemap), ("llms.txt", llms)):
        with open(os.path.join(site, nm_), "w") as f:
            f.write(body)

    # GHL split
    gp = os.path.join(root, "ghl", "pages")
    og_img = p.get("og_image") or p.get("logo_url") or ""
    page_rows = []
    for rel, doc in sorted(docs.items(), key=lambda kv: (kv[0].count("/"), kv[0])):
        pd = os.path.join(gp, page_name(rel))
        os.makedirs(pd, exist_ok=True)
        head = doc[doc.find("<head"):doc.find("</head>")]
        body = re.search(r"<body[^>]*>([\s\S]*)</body>", doc).group(1)
        styles = "".join(re.findall(r"<style[^>]*>[\s\S]*?</style>", head))
        links = "".join(x for x in re.findall(r"<link [^>]*>", head) if 'rel="canonical"' not in x and "icon" not in x)
        lds = re.findall(r'<script type="application/ld\+json">([\s\S]*?)</script>', doc)
        title = html.unescape(re.search(r"<title>([\s\S]*?)</title>", doc).group(1))
        desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', doc).group(1))
        seo = {"page_name": page_name(rel), "url_path": "/" + rel.rstrip("/") if rel else "/",
               "title": title, "description": desc, "canonical": domain + "/" + rel,
               "social_title": title, "social_description": short(desc, 155), "social_image": og_img,
               "robots": "index, follow", "h1_count": len(re.findall(r"<h1\b", body))}
        with open(os.path.join(pd, "seo.json"), "w") as f:
            json.dump(seo, f, indent=2)
        with open(os.path.join(pd, "schema.json"), "w") as f:
            json.dump([json.loads(x.replace("<\\/", "</")) for x in lds], f, indent=2, ensure_ascii=False)
        with open(os.path.join(pd, "head_schema.html"), "w") as f:
            f.write("".join(f'<script type="application/ld+json">{x}</script>\n' for x in lds))
        with open(os.path.join(pd, "body.html"), "w") as f:
            f.write(f"<!-- {seo['url_path']} : paste into ONE Custom JS/HTML element, full-width section, no padding -->\n"
                    + links + styles + body)
        page_rows.append(seo)

    gb = os.path.join(root, "ghl", "blog")
    os.makedirs(gb, exist_ok=True)
    for b, body, faqs in posts:
        txt = visible(body)
        payload = {"body": {"title": b["title"], "blogId": "<client blog id>", "description": b["summary"],
                            "rawHTML": blog_html(body, p, domain)
                            + "".join(PG.ld(x) for x in [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                                {"@type": "Question", "name": PG.plain(q), "acceptedAnswer": {"@type": "Answer", "text": PG.plain(a)}}
                                for q, a in faqs]}]),
                            "status": "DRAFT", "urlSlug": b["slug"], "canonicalLink": domain + blog_path + b["slug"] + "/",
                            "wordCount": len(txt.split()), "readTimeInMinutes": max(1, round(len(txt.split()) / 220)),
                            "imageAltText": b["title"]}}
        with open(os.path.join(gb, b["slug"] + ".json"), "w") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    gd = os.path.join(root, "ghl", "domain")
    os.makedirs(gd, exist_ok=True)
    for nm_, body in (("robots.txt", robots), ("llms.txt", llms), ("sitemap-pages.txt", "\n".join(urls) + "\n")):
        with open(os.path.join(gd, nm_), "w") as f:
            f.write(body)

    # checks
    uniq = city_uniqueness(docs, p, picked)
    alltxt = "".join(docs.values())
    leftovers = {
        "demo_assets": sorted(set(re.findall(r"https://demo\.aispeaks\.io/[^\s\"')]+", alltxt))),
        "aispeaks_refs": sorted(set(x for x in ("800-5080", "YhuZbXDNMGYocFzZ39Zn", "Ai Speaks") if x in alltxt)),
        "forms": sum(len(re.findall(r"<form\b", d)) for d in docs.values()),
        "noindex_pages": [r or "/" for r, d in docs.items() if "noindex" in d],
        "h1_not_one": [r["url_path"] for r in page_rows if r["h1_count"] != 1],
        "duplicate_titles": [t for t, n in itertools.groupby(sorted(r["title"] for r in page_rows)) if len(list(n)) > 1],
    }
    audit = SA.audit_site(site, today=today, launch_dir=site)
    blockers = []
    if unconfirmed:
        blockers.append("Facts to collect (removed from pages until confirmed): " + ", ".join(sorted(unconfirmed)))
    thin = [u["city"] for u in uniq if u["status"] != "ok"]
    if thin:
        blockers.append("Thin city pages (doorway risk): add 'city_notes' for " + ", ".join(thin))
    if leftovers["demo_assets"]:
        blockers.append(f"{len(leftovers['demo_assets'])} asset(s) still on demo.aispeaks.io: upload to the client's GHL Media and swap")
    if leftovers["aispeaks_refs"]:
        blockers.append("Ai Speaks references on client pages: " + ", ".join(leftovers["aispeaks_refs"]))
    if leftovers["forms"]:
        blockers.append(f"{leftovers['forms']} demo form(s): swap for the client's GHL form or booking embed")
    if leftovers["noindex_pages"] or leftovers["h1_not_one"] or leftovers["duplicate_titles"]:
        blockers.append("SEO defects: " + json.dumps({k: leftovers[k] for k in ("noindex_pages", "h1_not_one", "duplicate_titles")}))
    if not p.get("prices") and plan in ("platinum", "diamond"):
        blockers.append("Cost guides use typical planning ranges: add the client's confirmed 'prices' (Signal A10)")

    report = {"client": p["name"], "slug": p["slug"], "plan": plan, "domain": domain, "theme": key,
              "website_pages": len(docs), "blog_posts": len(posts), "city_pages": picked,
              "pages": [r["url_path"] for r in page_rows], "blockers": blockers,
              "city_uniqueness": uniq, "checks": leftovers,
              "signal": {"score": audit["score"], "page_misses": audit["page_misses"], "path_to_100": audit["path_to_100"]},
              "out": root}
    with open(os.path.join(root, "launch_report.json"), "w") as f:
        json.dump(report, f, indent=2)
    with open(os.path.join(root, "CHECKLIST.md"), "w") as f:
        f.write(checklist(report, p, domain, page_rows, posts, blog_path))
    return report


def home_faqs(doc, p, base):
    """Keep at least 5 visible Q&As on the home page after unconfirmed ones are dropped; schema rebuilt to match."""
    have = B.extract_faqs(doc)
    seen = {q.lower() for q, _, _ in have}
    html_n = sum(1 for *_, src in have if src == "html")
    add = [(q, a) for q, a in PG.general_faqs(p, base) if q.lower() not in seen][:max(0, 6 - html_n)]
    if add:
        k = doc.find('<section class="asx-explore')
        e = doc.find("</section>", k)
        if k >= 0 and e > 0:
            doc = doc[:e] + PG.qa_block(add, "Quick answers") + doc[e:]
    doc = re.sub(r'<script type="application/ld\+json">\{"@context": "https://schema.org", "@type": "FAQPage"[\s\S]*?</script>', "", doc)
    return doc.replace("</head>", B.faq_jsonld(B.extract_faqs(doc)) + "</head>", 1)


def city_uniqueness(docs, p, picked):
    names = [re.escape(x) for x in sorted(PG.cities_for(p) + list(p.get("neighborhoods") or []), key=len, reverse=True)]
    mask = re.compile("|".join(names), re.I) if names else None
    texts = {}
    for c in picked:
        t = main_text(docs[f"areas/{PG.slugify(c)}/"])
        texts[c] = mask.sub(" CITY ", t) if mask else t
    sh = {c: shingles(t) for c, t in texts.items()}
    out = []
    for c in picked:
        others = [o for o in picked if o != c]
        sims = [len(sh[c][0] & sh[o][0]) / max(1, len(sh[c][0] | sh[o][0])) for o in others]
        rest = set().union(*[sh[o][0] for o in others]) if others else set()
        own = sh[c][0]
        share = round(len(own - rest) / max(1, len(own)), 2) if others else 1.0
        words = len(city_notes(p, c).split())
        mx = round(max(sims), 2) if sims else 0.0
        ok = mx <= SIM_LIMIT or (share >= UNIQUE_SHARE and words >= NOTES_MIN)
        out.append(dict(city=c, max_similarity=mx, unique_share=share, local_note_words=words, status="ok" if ok else "thin"))
    return out


def checklist(r, p, domain, rows, posts, blog_path):
    s = r["signal"]["score"]
    L = [f"# Client Launch checklist: {r['client']} ({r['plan'].title()})", "",
         f"Domain: {domain} · Theme: {r['theme']} · {r['website_pages']} website pages · {r['blog_posts']} blog posts",
         f"Automated Signal score of the package: {s['earned']} of {s['possible']}", "",
         "Legend: UI = done in the client's GHL sub-account by a person (or a browser agent with Alfred watching).",
         "API = the GHL connector can do it (drafts only until Alfred says publish). CLIENT = needs the client. ALFRED = approval gate.", ""]
    if r["blockers"]:
        L += ["## Blockers (clear before step 6)"] + [f"- [ ] {b}" for b in r["blockers"]] + [""]
    L += ["## Steps",
          "1. [ ] ALFRED: plan, page list and blockers above approved.",
          "2. [ ] UI: in the client sub-account, Sites > Websites > New website (blank). Settings tab: turn OFF 'Auto-generate schema' (we supply schema).",
          "3. [ ] UI: create one page per row below, in this order, with the exact URL path. For each page:",
          "   - add one full-width section, no padding; add a Custom JS/HTML element; paste body.html",
          "   - Settings > SEO Meta Data: paste title, description, social image, canonical from seo.json",
          "   - SEO & AI search optimization > Schema Markup > + New Schema > JSON View: paste each object in schema.json, Validate & Save",
          "     (fallback if a type will not validate: paste head_schema.html into the page's head tracking code instead; never both)",
          "   - Save. Do not publish to the live domain yet.",
          "4. [ ] UI: RENDER TEST on the first page (home): preview/publish it on the GHL temporary or a test subdomain, then fetch the raw HTML",
          "   (no JavaScript) and confirm the H1, the answer paragraph and the JSON-LD are in it. If the text is missing from raw HTML,",
          "   STOP: the custom element is client-rendered for this account and pages must be rebuilt with native Heading/Text elements.",
          f"5. [ ] API: create the {len(posts)} blog posts as DRAFT in the client's GHL Blog from ghl/blog/*.json (fill blogId; UI first creates the blog).",
          f"   Check the live post URL pattern; links assume {blog_path}<slug>/. If GHL uses another path, add 301s or rerun with --blog-path.",
          "6. [ ] ALFRED: review the pages on the temporary URL and say 'publish' for the domain switch.",
          "7. [ ] CLIENT: point DNS (CNAME/A record as GHL shows) at GHL; UI: Settings > Domains > add the domain, set default page = home, SSL on.",
          "   Keep the client's old URLs: add 301 redirects (Settings > URL Redirects) from every old page to its closest new page.",
          "8. [ ] UI: Domains > Manage > robots.txt: paste ghl/domain/robots.txt. llms.txt: paste ghl/domain/llms.txt.",
          "9. [ ] UI: Domains > Manage > XML Sitemap: tick exactly the pages in ghl/domain/sitemap-pages.txt (+ blog), Generate & Save.",
          "10. [ ] UI: Sites > Chat Widget: install the client's chat widget / Conversation AI on the website (replaces the demo chat).",
          "11. [ ] UI: swap any demo forms for the client's GHL form or booking calendar embed; test one submission lands in the client's CRM.",
          "12. [ ] CLIENT/UI: Google Search Console + Bing Webmaster: verify the domain, submit the sitemap, request indexing of home + services.",
          "13. [ ] API/agent: run `client_launch.py verify --sitemap " + domain + "/sitemap.xml` and attach the after-score to the Signal Delivery Report.",
          "14. [ ] UI: move the opportunity to 'Launched' (Handover workflow fires).", "",
          "## Pages", "", "| # | URL path | Title | Folder |", "|---|---|---|---|"]
    L += [f"| {i} | {x['url_path']} | {x['title']} | ghl/pages/{x['page_name']}/ |" for i, x in enumerate(rows, 1)]
    if posts:
        L += ["", "## Blog posts (GHL Blog)", ""] + [f"- {b['title']} → {domain}{blog_path}{b['slug']}/" for b, _, _ in posts]
    L += ["", "## Path to 100 (after launch)", ""] + [f"- {x['id']} ({x['points']} pt): {x['title']}, {x['when']}"
                                                       for x in r["signal"]["path_to_100"]["remaining"]]
    return "\n".join(L) + "\n"


# ---------- after-score of the live site ----------

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (AiSpeaks launch check)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def verify(sitemap_url, out=None):
    """Fetch the LIVE site's raw HTML (no JavaScript) and score it exactly like the package."""
    import tempfile
    origin = re.match(r"https?://[^/]+", sitemap_url).group(0)
    sm = fetch(sitemap_url)
    urls = [html.unescape(u) for u in re.findall(r"<loc>([^<]+)</loc>", sm)]
    tmp = out or tempfile.mkdtemp(prefix="launch-verify-")
    problems = []
    for u in urls:
        rel = u[len(origin):].lstrip("/")
        try:
            doc = fetch(u)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{u}: {e}")
            continue
        if "noindex" in doc.lower():
            problems.append(f"{u}: noindex on the live page")
        c = re.search(r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', doc)
        if not c or c.group(1).rstrip("/") != u.rstrip("/"):
            problems.append(f"{u}: canonical is {c.group(1) if c else 'missing'}")
        if len(re.findall(r"<h1\b", doc)) != 1:
            problems.append(f"{u}: {len(re.findall(r'<h1', doc))} H1 tags in raw HTML")
        os.makedirs(os.path.join(tmp, rel), exist_ok=True)
        with open(os.path.join(tmp, rel, "index.html"), "w") as f:
            f.write(doc)
    for n in ("robots.txt", "llms.txt"):
        try:
            body = fetch(f"{origin}/{n}")
        except Exception:  # noqa: BLE001
            body = ""
            problems.append(f"/{n} not reachable")
        with open(os.path.join(tmp, n), "w") as f:
            f.write(body)
    with open(os.path.join(tmp, "sitemap.xml"), "w") as f:
        f.write(sm)
    res = SA.audit_site(tmp, launch_dir=tmp)
    return dict(site=origin, pages=len(urls), score=res["score"], page_misses=res["page_misses"],
                problems=problems, path_to_100=res["path_to_100"])


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "verify":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("--sitemap", required=True)
        ap.add_argument("--out")
        a = ap.parse_args()
        print(json.dumps(verify(a.sitemap, a.out), indent=2))
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("client")
    ap.add_argument("--plan", required=True, choices=PLANS)
    ap.add_argument("--domain", help="the client's live domain, e.g. https://www.example.com (default: client 'website')")
    ap.add_argument("--niche", default="plumbing")
    ap.add_argument("--out", default=os.path.join(B.ROOT, "_launches"))
    ap.add_argument("--today")
    ap.add_argument("--blog-path", default="/blog/")
    a = ap.parse_args()
    with open(a.client) as f:
        dom = a.domain or json.load(f).get("website")
    if not dom or not dom.startswith("https://"):
        sys.exit("need --domain https://... (or 'website' in the client file)")
    today = dt.date.fromisoformat(a.today) if a.today else None
    r = build_launch(a.client, a.plan, dom, a.out, a.niche, today, a.blog_path)
    s = r["signal"]["score"]
    print(json.dumps({k: r[k] for k in ("client", "plan", "website_pages", "blog_posts", "city_pages", "blockers", "out")}, indent=2))
    print(f"Signal (automatable): {s['earned']} of {s['possible']}")
    for u in r["city_uniqueness"]:
        print(f"  city {u['city']:<12} sim {u['max_similarity']:<5} unique {u['unique_share']:<5} notes {u['local_note_words']:<4} {u['status']}")
    if r["signal"]["page_misses"]:
        print("Page misses:", json.dumps(r["signal"]["page_misses"]))


if __name__ == "__main__":
    main()
