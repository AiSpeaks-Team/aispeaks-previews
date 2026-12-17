#!/usr/bin/env python3
"""
Score a prospect's CURRENT website against the Signal Standard without a browser.

Two ways in:
  1. Raw HTML you already have:      python3 engine/site_audit_from_text.py --html page.html [--robots robots.txt]
  2. Facts read with WebFetch:       python3 engine/site_audit_from_text.py --facts facts.json

WebFetch returns a reading of the page, not its source, so route 2 works from a facts file. Get it by
running WebFetch on the site URL from the Outscraper CSV with the prompt printed by --print-prompt, then
save the answer as JSON (same keys). Fetch <site>/robots.txt, /sitemap.xml and /llms.txt the same way
when possible. Anything the facts don't settle (null / missing) is scored "needs_check", never guessed.

  python3 engine/site_audit_from_text.py --print-prompt
  python3 engine/site_audit_from_text.py --facts f.json [--json] [--write-to prospect.json]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from signal_standard import STANDARD, BY_ID  # noqa: E402
import signal_audit  # noqa: E402

PROMPT = """Read this page and answer ONLY with a JSON object with these keys (use null when you cannot tell; never guess):
{"reachable": true/false, "http_error": "text or null", "title": "page title or null", "meta_description": "text or null",
 "h1": ["each H1 text"], "h2_count": number or null, "word_count": approximate number of words of main text,
 "services_named": ["each distinct plumbing service named, e.g. water heaters, drain cleaning, repipes"],
 "cities_named": ["each city or neighborhood named in the text"], "phone_visible": true/false,
 "call_or_book_top": true/false (a phone number or Book button in the header or first screen),
 "faq_questions": ["each question shown in an FAQ section, verbatim"],
 "jsonld_types": ["schema.org @types if the page shows structured data, else null"],
 "hours_stated": true/false, "license_stated": true/false, "year_or_since_stated": true/false,
 "blog_or_news_recent": true/false/null (a dated post in the last 90 days),
 "looks_like_js_app_with_little_text": true/false/null, "https": true/false}"""


def from_facts(f, robots=None, sitemap_found=None, llms_found=None):
    r = {}

    def put(cid, status, note=""):
        w = BY_ID[cid]["w"]
        earned = {"pass": w, "partial": round(w / 2, 1), "fail": 0}.get(status)
        r[cid] = dict(status=status, earned=earned, note=note)

    if f.get("reachable") is False:
        for c in STANDARD:
            r[c["id"]] = dict(status="fail" if c["who"] == "agent" else "needs_check",
                              earned=0 if c["who"] == "agent" else None,
                              note=f"site unreachable: {f.get('http_error') or 'no response'}")
        return r

    t = f.get("title")
    if t is not None:
        good = 20 <= len(t) <= 65 and "plumb" in t.lower() and bool(f.get("cities_named")) and \
            any(c.lower() in t.lower() for c in f.get("cities_named") or [])
        put("C3", "pass" if good else ("partial" if t else "fail"), t[:80])
    d = f.get("meta_description")
    if d is not None:
        put("C4", "pass" if 70 <= len(d) <= 300 else ("partial" if d else "fail"), f"{len(d)} chars")
    h1 = f.get("h1")
    if h1 is not None:
        put("C5", "pass" if len(h1) == 1 else ("partial" if h1 else "fail"), f"{len(h1)} H1")
    if f.get("h2_count") is not None:
        n = f["h2_count"]
        put("C6", "pass" if n >= 4 else ("partial" if n >= 2 else "fail"), f"{n} H2")
    if f.get("services_named") is not None:
        n = len(f["services_named"])
        put("C7", "partial" if n >= 4 else "fail", f"{n} services named; dedicated pages checked by a person")
    if f.get("cities_named") is not None:
        n = len(f["cities_named"])
        put("C8", "pass" if n >= 3 else ("partial" if n else "fail"), f"{n} areas named")
    if f.get("https") is not None:
        put("C12", "partial" if f["https"] else "fail", "https" if f["https"] else "no https; canonical not visible to WebFetch")
    if sitemap_found is not None:
        put("C13", "pass" if sitemap_found else "fail", "")
    if robots is not None:
        star = signal_audit.robots_blocks(robots, "*")
        put("C14", "fail" if star else ("pass" if "sitemap:" in robots.lower() else "partial"), "")
        blocked = [b for b in signal_audit.AI_BOTS if signal_audit.robots_blocks(robots, b)]
        put("A1", "fail" if blocked else "pass", ("blocked: " + ", ".join(blocked)) if blocked else "all allowed")
    if f.get("call_or_book_top") is not None:
        put("C17", "pass" if f["call_or_book_top"] else "fail", "")
    wc, js = f.get("word_count"), f.get("looks_like_js_app_with_little_text")
    if wc is not None:
        put("A2", "pass" if wc >= 300 and not js else ("partial" if wc >= 150 else "fail"), f"~{wc} words")
    q = f.get("faq_questions")
    if q is not None:
        put("A4", "pass" if len(q) >= 5 else ("partial" if len(q) >= 2 else "fail"), f"{len(q)} visible Q&As")
    types = f.get("jsonld_types")
    if types is not None:
        tl = [str(x).lower() for x in types]
        biz = any(x in tl for x in ("plumber", "localbusiness", "homeandconstructionbusiness"))
        put("A5", "pass" if biz else "fail", ", ".join(types) or "none")
        put("A6", ("pass" if q else "partial") if "faqpage" in tl else "fail", "")
    facts = [f.get("hours_stated"), bool(f.get("cities_named")), f.get("license_stated"), f.get("year_or_since_stated")]
    if all(x is not None for x in facts):
        n = sum(bool(x) for x in facts)
        put("A9", "pass" if n >= 3 else ("partial" if n == 2 else "fail"),
            "hours/area/license/year = " + "/".join("y" if x else "n" for x in facts))
    if llms_found is not None:
        put("A11", "pass" if llms_found else "fail", "")
    if f.get("blog_or_news_recent") is not None:
        put("A13", "pass" if f["blog_or_news_recent"] else "fail", "")
    for c in STANDARD:
        if c["id"] not in r:
            r[c["id"]] = dict(status="needs_check", earned=None, note=c["who"])
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts")
    ap.add_argument("--html")
    ap.add_argument("--robots")
    ap.add_argument("--sitemap-found", choices=["yes", "no"])
    ap.add_argument("--llms-found", choices=["yes", "no"])
    ap.add_argument("--print-prompt", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write-to", help="prospect.json to store the result under site_audit")
    a = ap.parse_args()
    if a.print_prompt:
        print(PROMPT)
        return
    robots = open(a.robots).read() if a.robots else None
    if a.html:
        res = signal_audit.audit(open(a.html, encoding="utf-8", errors="replace").read(), robots)
    elif a.facts:
        f = json.load(open(a.facts))
        yn = {"yes": True, "no": False, None: None}
        res = from_facts(f, robots, yn[a.sitemap_found], yn[a.llms_found])
    else:
        ap.error("give --facts or --html")
    s = signal_audit.score(res)
    out = dict(results=res, score=s)
    if a.write_to:
        p = json.load(open(a.write_to))
        p["site_audit"] = {"status": "done", "score": s, "results": res}
        json.dump(p, open(a.write_to, "w"), indent=2, ensure_ascii=False)
    if a.json:
        print(json.dumps(out, indent=2))
        return
    print(f"Current site: {s['earned']} of {s['possible']} checkable points "
          f"(classic {s['halves']['classic'][0]}/{s['halves']['classic'][1]}, AI {s['halves']['ai'][0]}/{s['halves']['ai'][1]})")
    for c in STANDARD:
        x = res[c["id"]]
        print(f"  {c['id']:<4}{x['status']:<12}{c['title']}  {x['note']}")


if __name__ == "__main__":
    main()
