#!/usr/bin/env python3
"""Score a page against the Ai Speaks Signal Standard (automatable checks only).

  python3 engine/signal_audit.py page.html [--robots robots.txt] [--sitemap sitemap.xml] [--llms llms.txt]
  python3 engine/signal_audit.py --demo <built-demo-dir>      # scores <dir>/index.html with <dir>/_launch files

Human checks (GBP, reviews, speed, directories, pricing, off-site) come back as "needs_check":
they are never guessed. Output is a plain summary; use --json for machine output.
"""
import argparse
import html as H
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from signal_standard import STANDARD, BY_ID  # noqa: E402

AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "PerplexityBot"]
TRADE = re.compile(r"\bplumb", re.I)


def visible_text(doc):
    d = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<noscript[\s\S]*?</noscript>", " ", doc)
    d = re.sub(r"<[^>]+>", " ", d)
    return re.sub(r"\s+", " ", H.unescape(d)).strip()


def jsonld(doc):
    out = []
    for raw in re.findall(r'<script type="application/ld\+json">([\s\S]*?)</script>', doc):
        try:
            v = json.loads(raw.replace("<\\/", "</"))
            out += v if isinstance(v, list) else [v]
        except Exception:
            pass
    return out


def robots_blocks(robots, agent):
    """True if robots.txt disallows '/' for this agent (or for * with no specific group)."""
    if robots is None:
        return None
    groups, cur = {}, []
    for line in robots.splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        k, _, v = line.partition(":")
        k, v = k.strip().lower(), v.strip()
        if k == "user-agent":
            cur = [v.lower()] if not cur or groups.get(cur[-1]) else cur + [v.lower()]
            for a in cur:
                groups.setdefault(a, [])
        elif k in ("allow", "disallow") and cur:
            for a in cur:
                groups[a].append((k, v))
    rules = groups.get(agent.lower(), groups.get("*", []))
    return any(k == "disallow" and v == "/" for k, v in rules) and not any(k == "allow" and v == "/" for k, v in rules)


def audit(doc, robots=None, sitemap=None, llms=None, url=None, site=None):
    r = {}
    txt = visible_text(doc)
    ld = jsonld(doc)
    biz = next((x for x in ld if x.get("@type") in ("Plumber", "LocalBusiness", "HomeAndConstructionBusiness")), None)
    faq_ld = next((x for x in ld if x.get("@type") == "FAQPage"), None)

    def put(cid, status, note=""):
        w = BY_ID[cid]["w"]
        earned = {"pass": w, "partial": round(w / 2, 1), "fail": 0}.get(status)
        r[cid] = dict(status=status, earned=earned, note=note)

    t = re.search(r"<title>([\s\S]*?)</title>", doc)
    title = H.unescape(t.group(1)).strip() if t else ""
    put("C3", "pass" if 20 <= len(title) <= 65 and TRADE.search(title) and re.search(r",\s*[A-Z]{2}|\bin\b", title)
        else ("partial" if title else "fail"), title[:80])
    m = re.search(r'<meta name="description" content="([^"]*)"', doc)
    desc = H.unescape(m.group(1)) if m else ""
    put("C4", "pass" if 70 <= len(desc) <= 300 else ("partial" if desc else "fail"), f"{len(desc)} chars")
    h1 = re.findall(r"<h1[^>]*>([\s\S]*?)</h1>", doc)
    put("C5", "pass" if len(h1) == 1 and visible_text(h1[0]) else ("partial" if h1 else "fail"), f"{len(h1)} H1")
    h2 = len(re.findall(r"<h2\b", doc))
    put("C6", "pass" if h2 >= 4 else ("partial" if h2 >= 2 else "fail"), f"{h2} H2")
    svc_words = ["water heater", "drain", "leak", "sewer", "repipe", "toilet", "gas line", "faucet", "slab", "tankless",
                 "garbage disposal", "water softener", "backflow", "hydro"]
    found = sorted({w for w in svc_words if w in txt.lower()})
    put("C7", "partial" if len(found) >= 4 else "fail", f"{len(found)} services named; dedicated pages need a live multi-page site")
    cities = (biz or {}).get("areaServed") or []
    cities = cities if isinstance(cities, list) else [cities]
    named = [c for c in cities if isinstance(c, str) and c in txt]
    put("C8", "pass" if len(named) >= 3 else ("partial" if named else "fail"), f"{len(named)} areas in text")
    links = len(re.findall(r'href="#[a-z]', doc)) + len(re.findall(r'href="/(?!/)', doc))
    put("C9", "pass" if links >= 6 else ("partial" if links >= 3 else "fail"), f"{links} internal links")
    tel = len(re.findall(r'href="tel:', doc))
    vp = 'name="viewport"' in doc
    put("C10", "pass" if vp and tel >= 2 else ("partial" if vp or tel else "fail"), f"viewport={vp}, {tel} tel links")
    canon = 'rel="canonical"' in doc
    https = (url or "https://").startswith("https://")
    put("C12", "pass" if canon and https else ("partial" if canon or https else "fail"), f"canonical={canon}")
    if sitemap is None:
        put("C13", "fail", "no sitemap.xml")
    else:
        put("C13", "pass" if "<urlset" in sitemap and "<loc>" in sitemap else "fail", "")
    if robots is None:
        put("C14", "partial", "no robots.txt (crawlers default to allowed)")
    else:
        star = robots_blocks(robots, "*")
        put("C14", "fail" if star else ("pass" if "sitemap:" in robots.lower() else "partial"),
            "blanket Disallow" if star else "")
    imgs = re.findall(r"<img\b[^>]*>", doc)
    noalt = [i for i in imgs if "alt=" not in i]
    put("C15", "pass" if not noalt else "fail", f"{len(noalt)} of {len(imgs)} images missing alt")
    b0 = doc.find("<body")
    head = doc[b0: b0 + 9000] if b0 >= 0 else doc[:9000]
    put("C17", "pass" if 'href="tel:' in head or re.search(r"[Bb]ook", visible_text(head)) else "fail", "")

    # AI half
    if robots is None:
        put("A1", "pass", "no robots.txt: all crawlers allowed")
    else:
        blocked = [b for b in AI_BOTS if robots_blocks(robots, b)]
        put("A1", "fail" if blocked else "pass", ("blocked: " + ", ".join(blocked)) if blocked else "all allowed")
    words = len(txt.split())
    js_faq = (bool(re.search(r"innerHTML\s*=\s*F\.map", doc)) and not re.search(r'id="(faqs|accs)"[^>]*>\s*<div', doc)
              and not re.search(r"<summary[^>]*>[^<]*\?", doc))
    put("A2", "pass" if words >= 300 and not js_faq else ("partial" if words >= 300 else "fail"),
        f"{words} words in HTML" + ("; FAQs drawn by script only" if js_faq else ""))
    first = txt[: max(len(txt) * 3 // 10, 400)]
    digits = re.sub(r"\D", "", (biz or {}).get("telephone", ""))[-10:]
    phone_early = bool(digits) and digits in re.sub(r"\D", "", first)
    city0 = cities[0] if cities else ""
    hits = [bool(TRADE.search(first)), bool(city0 and city0 in first), phone_early]
    put("A3", "pass" if all(hits) else ("partial" if sum(hits) >= 2 else "fail"),
        f"trade={hits[0]}, city={hits[1]}, phone={hits[2]}")
    qa = len(re.findall(r"<summary[^>]*>[^<]*\?", doc)) + len(re.findall(r"<h3>[^<]*\?</h3>\s*<p>", doc)) \
        + len(re.findall(r'<div class="(?:q|acc)"><button>[^<]*\?', doc))
    put("A4", "pass" if qa >= 5 else ("partial" if qa >= 2 else "fail"), f"{qa} visible Q&As")
    ok5 = bool(biz and biz.get("name") and biz.get("telephone") and (biz.get("address") or biz.get("areaServed")))
    put("A5", "pass" if ok5 else ("partial" if biz else "fail"), (biz or {}).get("@type", "none"))
    if faq_ld:
        qs = [q.get("name", "") for q in faq_ld.get("mainEntity", [])]
        vis = [q for q in qs if q[:40] in txt]
        put("A6", "pass" if qs and len(vis) == len(qs) else "partial", f"{len(qs)} in schema, {len(vis)} visible")
    else:
        put("A6", "fail", "no FAQPage")
    oc = ((biz or {}).get("hasOfferCatalog") or {}).get("itemListElement", [])
    put("A7", "pass" if len(oc) >= 3 else ("partial" if oc else "fail"), f"{len(oc)} services in schema")
    rating_ld = any("aggregateRating" in x or x.get("@type") == "Review" for x in ld)
    name_ok = bool(biz) and biz.get("name", "")[:12] in txt
    phone_ok = bool(digits) and digits in re.sub(r"\D", "", txt)
    put("A8", "pass" if name_ok and phone_ok and not rating_ld else ("partial" if name_ok or phone_ok else "fail"),
        "unsupported rating markup" if rating_ld else "")
    facts = [bool(re.search(r"\b(Mon|Monday|Call for hours|24/7|hours)\b", txt)), len(named) >= 1,
             bool(re.search(r"licen[sc]", txt, re.I)), bool(re.search(r"\b(since|est\.?)\s*(19|20)\d\d", txt, re.I))]
    put("A9", "pass" if sum(facts) >= 3 else ("partial" if sum(facts) == 2 else "fail"),
        "hours/area/license/year = " + "/".join("y" if f else "n" for f in facts) + " (human confirms they are true)")
    if llms is None:
        put("A11", "fail", "no llms.txt")
    else:
        put("A11", "pass" if digits and digits[-4:] in llms and len(llms) > 80 else "partial", "")
    dated = re.findall(r"\b(20\d\d)-(\d\d)-\d\d\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, 20\d\d", doc)
    put("A13", "partial" if re.search(r"(blog|tips|article)", txt, re.I) else "fail",
        "tips/blog section present; recency checked on the live site" if dated or re.search(r"(blog|tips)", txt, re.I) else "no blog")

    if site:
        _site_overrides(r, put, site)
    for c in STANDARD:
        if c["id"] not in r:
            r[c["id"]] = dict(status="needs_check", earned=None, note=c["who"])
    return r


def score(r):
    auto = [c for c in STANDARD if r[c["id"]]["earned"] is not None]
    got = sum(r[c["id"]]["earned"] for c in auto)
    possible = sum(c["w"] for c in auto)
    halves = {}
    for h in ("classic", "ai"):
        cs = [c for c in auto if c["half"] == h]
        halves[h] = (sum(r[c["id"]]["earned"] for c in cs), sum(c["w"] for c in cs))
    return dict(earned=round(got, 1), possible=possible, halves=halves,
                pending=[c["id"] for c in STANDARD if r[c["id"]]["earned"] is None])


def read(path):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    return None


# ---------- whole-site audit (multi-page demos and live sites) ----------

# when each non-automatable check is delivered after a client signs (the "Path to 100")
DELIVERY = {
    "C1": "onboarding (week 1-4)", "C2": "onboarding (week 1-4)", "C11": "onboarding (week 1-4)",
    "C18": "onboarding (week 1-4)", "A10": "onboarding (week 1-4)", "A12": "onboarding (week 1-4)",
    "C16": "monthly", "A14": "monthly",
}
PAGE_CHECKS = ["C3", "C4", "C5", "C6", "C9", "C10", "C12", "C15", "C17", "A2", "A3", "A4", "A5", "A6", "A7", "A8"]


def _site_overrides(r, put, site):
    """Site-level facts replace single-page guesses: service pages, cities across the site, blog freshness."""
    n_svc = site.get("service_pages", 0)
    put("C7", "pass" if n_svc >= 4 else ("partial" if n_svc else r["C7"]["status"]),
        f"{n_svc} dedicated service pages")
    cities = site.get("cities_named", [])
    put("C8", "pass" if len(cities) >= 3 else ("partial" if cities else "fail"), f"{len(cities)} areas named across the site")
    days = site.get("newest_post_days")
    if days is not None:
        put("A13", "pass" if days <= 90 else "partial", f"newest dated post {days} days old")


def site_pages(root):
    out = []
    for dp, dn, fn in os.walk(root):
        rel = os.path.relpath(dp, root)
        top = rel.split(os.sep)[0]
        if top == "_launch" or re.fullmatch(r"t\d", top):
            dn[:] = []
            continue
        if "index.html" in fn:
            out.append(("" if rel == "." else rel.replace(os.sep, "/") + "/", os.path.join(dp, "index.html")))
    return sorted(out)


def audit_site(root, today=None, launch_dir=None):
    import datetime as dt
    today = today or dt.date.today()
    pages = site_pages(root)
    docs = {rel: read(p) for rel, p in pages}
    home = docs.get("")
    lp = launch_dir or os.path.join(root, "_launch")
    robots, sitemap, llms = (read(os.path.join(lp, n)) for n in ("robots.txt", "sitemap.xml", "llms.txt"))
    biz = None
    for x in jsonld(home or ""):
        if x.get("@type") in ("Plumber", "LocalBusiness", "HomeAndConstructionBusiness"):
            biz = x
    areas = (biz or {}).get("areaServed") or []
    alltxt = " ".join(visible_text(d) for d in docs.values())
    dates = []
    for rel, d in docs.items():
        if rel.startswith("blog/") and rel != "blog/":
            for t in re.findall(r'<time datetime="(\d{4}-\d\d-\d\d)"', d):
                dates.append((today - dt.date.fromisoformat(t)).days)
    site = dict(service_pages=sum(1 for rel in docs if re.fullmatch(r"services/[^/]+/", rel)),
                cities_named=[c for c in areas if isinstance(c, str) and c in alltxt],
                newest_post_days=min(dates) if dates else None)
    res = audit(home, robots, sitemap, llms, url="https://launch", site=site)
    per_page = {rel: audit(d, robots, sitemap, llms, url="https://launch", site=site) for rel, d in docs.items()}
    misses = {}
    for cid in PAGE_CHECKS:
        bad = [rel or "/" for rel, rr in per_page.items() if rr[cid]["status"] != "pass"]
        if bad:
            misses[cid] = bad
            ok = len(per_page) - len(bad)
            w = BY_ID[cid]["w"]
            st = "partial" if ok * 2 >= len(per_page) else "fail"
            res[cid] = dict(status=st, earned={"partial": round(w / 2, 1), "fail": 0}[st],
                            note=f"{ok}/{len(per_page)} pages pass; e.g. {', '.join(bad[:3])}")
        else:
            res[cid]["note"] = f"all {len(per_page)} pages pass. " + res[cid]["note"]
    sc = score(res)
    path = [dict(id=c["id"], title=c["title"], points=c["w"], when=DELIVERY.get(c["id"], "onboarding (week 1-4)"))
            for c in STANDARD if res[c["id"]]["earned"] is None]
    return dict(results=res, score=sc, pages=len(per_page), page_misses=misses,
                path_to_100=dict(now=sc["earned"], now_of=sc["possible"], remaining=path,
                                 total_after=round(sc["earned"] + sum(x["points"] for x in path), 1)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?")
    ap.add_argument("--demo")
    ap.add_argument("--robots")
    ap.add_argument("--sitemap")
    ap.add_argument("--llms")
    ap.add_argument("--url")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--site", help="score a whole multi-page demo/site directory")
    a = ap.parse_args()
    if a.site:
        out = audit_site(a.site)
        if a.json:
            print(json.dumps(out, indent=2))
            return
        s = out["score"]
        print(f"Site ({out['pages']} pages): {s['earned']} of {s['possible']} automatable points")
        for c in STANDARD:
            x = out["results"][c["id"]]
            print(f"  {c['id']:<4}{x['status']:<12}{c['title']}  {x['note']}")
        print("Path to 100:", ", ".join(f"{x['id']} {x['points']}pt {x['when']}" for x in out["path_to_100"]["remaining"]))
        return
    if a.demo:
        doc = read(os.path.join(a.demo, "index.html"))
        lp = os.path.join(a.demo, "_launch")
        res = audit(doc, read(os.path.join(lp, "robots.txt")), read(os.path.join(lp, "sitemap.xml")),
                    read(os.path.join(lp, "llms.txt")), url="https://launch")
    else:
        res = audit(read(a.page), read(a.robots), read(a.sitemap), read(a.llms), a.url)
    s = score(res)
    if a.json:
        print(json.dumps(dict(results=res, score=s), indent=2))
        return
    print(f"Automatable checks: {s['earned']} of {s['possible']} points "
          f"(classic {s['halves']['classic'][0]}/{s['halves']['classic'][1]}, AI {s['halves']['ai'][0]}/{s['halves']['ai'][1]})")
    for c in STANDARD:
        x = res[c["id"]]
        print(f"  {c['id']:<4}{x['status']:<12}{c['title']}  {x['note']}")
    print("Needs a person: " + ", ".join(s["pending"]))


if __name__ == "__main__":
    main()
