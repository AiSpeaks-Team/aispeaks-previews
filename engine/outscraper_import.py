#!/usr/bin/env python3
"""
Outscraper Google Maps export -> filtered, deduped prospects -> picked templates -> demo sites built
locally -> a GHL import plan. No browser, no GHL writes, nothing published.

  python3 engine/outscraper_import.py <export.csv|.xlsx> --batch 2 [--niche plumbing]
        [--out /home/claude/golive/batch2] [--existing existing.json] [--today YYYY-MM-DD]
        [--no-build] [--max 50]

--existing: JSON {"phones": ["2815550101", ...], "domains": ["example.com", ...]} of contacts already in
GHL. Without it, the plan lists the GHL lookups Claude must run first (ghl_lookups) and every new
contact stays flagged "check_dedupe" until that is done.

Writes to --out:
  <slug>.json          one prospect file per kept business (engine/build.py + pick_template.py schema)
  sites/<slug>/        built demo (only when --no-build is not given)
  results.json         every row: kept or skipped, with reasons and the template pick
  ghl_plan.json        contacts to create (tags batch-<n>-review + niche-<key>, timezone), never executed here
  summary.md           human-readable table for the review page

Rules (see README "Run a batch from Outscraper"):
- Never invent facts: rating/review count only when rating >= 4.5 and a count exists; year founded only
  when stated; 24/7 only when every day is "Open 24 hours" or the text says 24/7 / 24 hour; street
  address printed only when it looks commercial (Suite, Hwy, FM...), never a likely home address.
- Colors come from the logo image when it can be downloaded (engine/logo_colors.py); otherwise the
  template palette is kept and the prospect is flagged colors_pending.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from logo_colors import colors_from_logo  # noqa: E402

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
ABBR = {"Monday": "Mon", "Tuesday": "Tue", "Wednesday": "Wed", "Thursday": "Thu", "Friday": "Fri",
        "Saturday": "Sat", "Sunday": "Sun"}
STATE_TZ = {  # primary zone per state; TX west of -104.9 (El Paso) is Mountain
    "TX": "America/Chicago", "OK": "America/Chicago", "LA": "America/Chicago", "AR": "America/Chicago",
    "NM": "America/Denver", "CO": "America/Denver", "AZ": "America/Phoenix", "UT": "America/Denver",
    "CA": "America/Los_Angeles", "NV": "America/Los_Angeles", "OR": "America/Los_Angeles", "WA": "America/Los_Angeles",
    "FL": "America/New_York", "GA": "America/New_York", "NY": "America/New_York", "NC": "America/New_York",
    "TN": "America/Chicago", "AL": "America/Chicago", "MS": "America/Chicago", "MO": "America/Chicago",
    "KS": "America/Chicago", "NE": "America/Chicago", "IL": "America/Chicago", "MN": "America/Chicago",
}
STATE_ABBR = {"texas": "TX", "oklahoma": "OK", "louisiana": "LA", "new mexico": "NM", "arkansas": "AR"}
COMMERCIAL_ADDR = re.compile(r"\b(suite|ste\.?|unit|#\s*\d|bldg|building|hwy|highway|fm\s*\d|pkwy|parkway|blvd|"
                             r"fwy|freeway|loop|interstate|i-\d)", re.I)


# ---------------- reading ----------------

def read_rows(path):
    if path.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it)]
        rows = [{head[i]: ("" if v is None else str(v)) for i, v in enumerate(r) if i < len(head)} for r in it]
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    # Outscraper capitalises some enrichment columns (Facebook, Instagram): normalise keys
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def digits10(phone):
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else ""


def domain_of(url):
    m = re.match(r"(?:https?://)?(?:www\.)?([^/:?#]+)", (url or "").strip().lower())
    return m.group(1) if m and "." in m.group(1) else ""


def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")


def truthy(v):
    return str(v).strip().lower() in ("true", "1", "yes", "y")


# ---------------- filters ----------------

def niche_ok(row, cfg):
    cats = " | ".join([row.get("type", ""), row.get("category", ""), row.get("subtypes", "")]).lower()
    if not any(k in cats for k in cfg["category_keywords"]):
        return False, f"not a {cfg.get('_niche', 'niche')} business ({row.get('type') or row.get('category') or 'no category'})"
    primary = (row.get("type") or row.get("category") or "").lower()
    if any(x in primary for x in cfg["exclude_keywords"]):
        return False, f"primary category excluded ({primary})"
    return True, ""


def blocked(name, cfg):
    low = name.lower()
    for b in cfg["blocklist"]:
        if b in low:
            return f"franchise / national brand ({b})"
    return ""


def lead_gen(name, cities, cfg):
    low = name.lower()
    if "near me" in low:
        return "lead-generation listing (\"near me\" name)"
    words = [w for w in re.split(r"[^a-z0-9/&]+", low) if w]
    generic = set(cfg["generic_name_words"]) | {w for c in cities for w in c.lower().split()}
    distinctive = [w for w in words if w not in generic]
    if not distinctive:
        return "lead-generation listing (name is only trade + city words)"
    return ""


# ---------------- facts ----------------

def parse_hours(row):
    """Return {Day: 'text'} or {}."""
    raw = row.get("working_hours") or ""
    out = {}
    if raw.startswith("{"):
        try:
            d = json.loads(raw)
        except Exception:
            try:
                d = json.loads(raw.replace("'", '"'))
            except Exception:
                d = {}
        for k, v in d.items():
            if isinstance(v, list):
                v = ", ".join(v)
            out[k.strip().title()] = str(v).strip()
    elif raw:
        for part in re.split(r"\s*\|\s*", raw):
            k, _, v = part.partition(":")
            if v:
                out[k.strip().title()] = v.strip()
    if not out and row.get("working_hours_csv_compatible"):
        for part in row["working_hours_csv_compatible"].split("|"):
            k, _, v = part.partition(",")
            if v:
                out[k.strip().title()] = v.strip()
    return {d: out[d] for d in DAYS if d in out}


def fmt_time(t):
    t = t.strip().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))?(AM|PM|am|pm)", t)
    if not m:
        return t
    h, mi, ap = m.group(1), m.group(2), m.group(3).lower()
    return f"{h}{':' + mi if mi and mi != '00' else ''}{ap}"


def fmt_span(v):
    if re.search(r"24 hours", v, re.I):
        return "24 hours"
    if re.search(r"closed", v, re.I):
        return "Closed"
    parts = re.split(r"\s*[-–]\s*", v)
    return "–".join(fmt_time(p) for p in parts) if len(parts) == 2 else v


def hours_line(h):
    if not h:
        return ""
    if len(h) == 7 and all(re.search(r"24 hours", v, re.I) for v in h.values()):
        return "Open 24 hours, 7 days"
    groups = []
    for d in DAYS:
        if d not in h:
            continue
        span = fmt_span(h[d])
        if groups and groups[-1][2] == span and DAYS.index(groups[-1][1]) == DAYS.index(d) - 1:
            groups[-1][1] = d
        else:
            groups.append([d, d, span])
    bits = []
    for a, b, span in groups:
        if span == "Closed":
            continue
        days = ABBR[a] if a == b else f"{ABBR[a]}–{ABBR[b]}"
        bits.append(f"{days} {span}")
    return " · ".join(bits)


def all_text(row):
    return " ".join(row.get(k, "") for k in ("about", "description", "website_description", "website_title"))


def year_founded(text, year_now):
    m = re.search(r"\b(?:since|established(?: in)?|est\.?|founded(?: in)?)\s*((?:19|20)\d\d)\b", text, re.I)
    if m and 1900 <= int(m.group(1)) <= year_now:
        return int(m.group(1))
    return None


def services_from(row, cfg):
    blob = (row.get("subtypes", "") + " | " + all_text(row)).lower()
    out = []
    for k, v in cfg["service_map"].items():
        if k in blob and v not in out and v != "Emergency plumbing":
            out.append(v)
    return out


def timezone_for(row, st):
    tz = row.get("time_zone", "")
    if re.match(r"^[A-Za-z]+/[A-Za-z_]+", tz):
        return tz
    try:
        lng = float(row.get("longitude") or 0)
    except ValueError:
        lng = 0
    if st == "TX" and lng and lng < -104.9:
        return "America/Denver"
    return STATE_TZ.get(st, "America/Chicago")


def short_name(name):
    s = re.split(r"\s+(?:Plumbing|Plumbers?|Waterworks|Pipe Works|Pipeworks|Drain|Rooter|Services?)\b", name)[0].strip()
    return s if s and len(s) <= 24 else name.split()[0]


def to_prospect(row, cfg, niche, today, year_now):
    name = re.sub(r"\s+", " ", row["name"]).strip()
    st = row.get("state_code") or STATE_ABBR.get((row.get("state") or row.get("us_state") or "").lower(), "") \
        or (row.get("state") or "")[:2].upper()
    city = row.get("city") or ""
    hours = parse_hours(row)
    text = all_text(row)
    h247 = len(hours) == 7 and all(re.search(r"24 hours", v, re.I) for v in hours.values())
    t247 = bool(re.search(r"\b24\s*/\s*7\b|\b24[- ]hours?\b|around the clock", text, re.I))
    emergency_247 = h247 or t247
    emergency = emergency_247 or "emergency" in (row.get("subtypes", "") + text).lower()
    yf = year_founded(text, year_now)
    try:
        rating = float(row.get("rating") or 0)
    except ValueError:
        rating = 0
    try:
        count = int(float(row.get("reviews") or 0))
    except ValueError:
        count = 0
    site = row.get("site") or row.get("website") or ""
    logo = row.get("logo") if (row.get("logo") or "").startswith("https://") else ""
    street = row.get("street") or ""
    p = {
        "name": name,
        "short_name": short_name(name),
        "slug": slugify(name),
        "phone": "+1" + digits10(row.get("phone") or row.get("phone_1")),
        "city": city,
        "state": st,
        "zip": row.get("postal_code", ""),
        "region": f"{city} {niche.get('default_region_suffix', 'area')}".strip(),
        "areas": [city] if city else [],
        "emergency_24_7": emergency_247,
        "timezone": timezone_for(row, st),
        "cues": {
            "emergency_24_7": emergency_247,
            "emergency": emergency,
            "has_website": bool(site),
            "services": services_from(row, cfg),
            "family_owned": bool(re.search(r"family[- ]owned|family owned|\b(&|and) sons?\b|\bfamily\b", name + " " + text, re.I)),
            "commercial": bool(re.search(r"\bcommercial\b", row.get("subtypes", "") + " " + text, re.I)),
            "online_booking": bool(row.get("booking_appointment_link")),
        },
        "src": {"all": f"Outscraper Google Maps export ({today.isoformat()})"},
    }
    if p["cues"]["services"] and re.search(r"water heater", p["cues"]["services"][0], re.I):
        p["cues"]["water_heater_lead"] = True
    if yf:
        p["year_founded"] = yf
        p["cues"]["year_founded"] = yf
        p["src"]["year_founded"] = "stated in Google profile / website description"
    if rating >= 4.5 and count > 0:
        p["rating"], p["review_count"] = rating, count
        p["src"]["rating"] = f"Google {rating} ({count})"
    elif rating:
        p["src"]["rating"] = f"Google {rating} ({count}): not shown (below 4.5 or no count)"
    hl = hours_line(hours)
    if hl:
        p["hours"] = hl
        p["src"]["hours"] = "Google working hours"
    if site:
        p["website"] = site
    if logo:
        p["logo_url"] = logo
    if street and COMMERCIAL_ADDR.search(street):
        p["address"] = street
    elif street:
        p["src"]["address"] = "street not printed (may be a home address)"
    lic = re.search(r"\b(?:license|lic\.?)\s*(?:#|no\.?)?\s*([A-Z]{1,4}[- ]?\d{3,6})", text, re.I) \
        or re.search(r"\b(M-?\d{4,6}|RMP-?\d{4,6}|MPL\s*#?\d{4,6})\b", text)
    if lic:
        p["license"] = lic.group(1)
        p["src"]["license"] = "stated in Google profile / website description"
    contact = {k: row.get(k) for k in ("email_1", "email_2", "facebook", "instagram", "linkedin", "youtube", "twitter")
               if row.get(k)}
    if contact:
        p["contact"] = contact
    if p["cues"]["has_website"]:
        p["site_audit"] = {"status": "pending", "how": "WebFetch the website URL from this CSV, then engine/site_audit_from_text.py"}
    return p


# ---------------- main ----------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("--batch", required=True)
    ap.add_argument("--niche", default="plumbing")
    ap.add_argument("--out")
    ap.add_argument("--existing")
    ap.add_argument("--today")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--max", type=int, default=200)
    a = ap.parse_args()

    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    niche = json.load(open(os.path.join(ROOT, "niches", a.niche, "niche.json")))
    cfg = dict(niche["outscraper"], _niche=a.niche)
    key = niche.get("ghl_fields", {}).get("niche_key", a.niche)
    out = a.out or f"/home/claude/golive/batch{a.batch}"
    os.makedirs(out, exist_ok=True)

    existing = {"phones": set(), "domains": set()}
    if a.existing:
        e = json.load(open(a.existing))
        existing = {"phones": {digits10(x) for x in e.get("phones", [])}, "domains": {domain_of(x) or x for x in e.get("domains", [])}}

    rows = read_rows(a.export)
    cities = {r.get("city", "") for r in rows if r.get("city")}
    name_count = {}
    for r in rows:
        if r.get("name"):
            n = r["name"].strip().lower()
            name_count.setdefault(n, set()).add(r.get("place_id") or r.get("google_id") or r.get("phone"))

    results, kept, seen_p, seen_d, seen_id = [], [], set(), set(), set()
    for r in rows:
        name = (r.get("name") or "").strip()
        why = ""
        if not name:
            why = "no name"
        elif (r.get("business_status") or "OPERATIONAL").upper() != "OPERATIONAL":
            why = f"not operating ({r.get('business_status')})"
        else:
            ok, msg = niche_ok(r, cfg)
            why = "" if ok else msg
        why = why or blocked(name, cfg) or lead_gen(name, cities, cfg)
        if not why and len(name_count.get(name.lower(), ())) >= cfg.get("chain_min_rows", 3):
            why = f"multi-location chain ({len(name_count[name.lower()])} locations in this export)"
        ph, dom = digits10(r.get("phone") or r.get("phone_1")), domain_of(r.get("site") or r.get("website"))
        pid = r.get("place_id") or r.get("google_id")
        if not why and not ph:
            why = "no usable phone number"
        if not why and (pid and pid in seen_id or ph in seen_p or (dom and dom in seen_d)):
            why = "duplicate row in this export"
        if not why and (ph in existing["phones"] or (dom and dom in existing["domains"])):
            why = "already in GHL"
        if why:
            results.append({"name": name, "city": r.get("city"), "kept": False, "reason": why})
            continue
        seen_p.add(ph)
        if dom:
            seen_d.add(dom)
        if pid:
            seen_id.add(pid)
        if len(kept) >= a.max:
            results.append({"name": name, "city": r.get("city"), "kept": False, "reason": f"over --max {a.max}"})
            continue
        p = to_prospect(r, cfg, niche, today, today.year)
        col = colors_from_logo(p.get("logo_url")) if p.get("logo_url") else None
        if col:
            p["colors"] = col
            p["src"]["colors"] = "extracted from the Google logo image"
        else:
            p["colors_pending"] = True
        kept.append((p, r))

    plan = {"batch": a.batch, "niche": key, "created": today.isoformat(),
            "rules": "Create contacts only after Alfred approves the batch. Tags never include demo-outreach or preview-queue here.",
            "ghl_lookups": [], "contacts": []}
    for p, r in kept:
        fn = os.path.join(out, f"{p['slug']}.json")
        with open(fn, "w") as f:
            json.dump(p, f, indent=2, ensure_ascii=False)
        pick = json.loads(subprocess.check_output(
            [sys.executable, os.path.join(HERE, "pick_template.py"), fn, "--write", "--today", today.isoformat()]))
        built = None
        if pick.get("theme") and not a.no_build:
            b = subprocess.run([sys.executable, os.path.join(HERE, "build.py"), fn, "--niche", a.niche,
                                "--out", os.path.join(out, "sites"), "--today", today.isoformat()],
                               capture_output=True, text=True)
            built = {"ok": b.returncode == 0, "error": b.stderr[-300:] if b.returncode else ""}
        results.append({"name": p["name"], "city": p["city"], "kept": True, "slug": p["slug"], "theme": pick.get("theme"),
                        "needs_review": pick.get("needs_review"), "why": pick.get("reasons"),
                        "colors_pending": bool(p.get("colors_pending")), "built": built,
                        "website": p.get("website", ""), "site_audit": "pending" if p.get("website") else "no website"})
        if not a.existing:
            plan["ghl_lookups"].append({"name": p["name"], "phone": p["phone"], "domain": domain_of(p.get("website"))})
        body = {"companyName": p["name"], "name": p["name"], "phone": p["phone"], "city": p["city"], "state": p["state"],
                "postalCode": p.get("zip", ""), "website": p.get("website", ""), "timezone": p["timezone"],
                "source": f"Outscraper batch {a.batch}", "tags": [f"batch-{a.batch}-review", f"niche-{key}"]}
        if p.get("address"):
            body["address1"] = p["address"]
        if (p.get("contact") or {}).get("email_1"):
            body["email"] = p["contact"]["email_1"]
        plan["contacts"].append({"operationId": "create-contact", "check_dedupe": not a.existing,
                                 "params": {"body": {k: v for k, v in body.items() if v}}})

    with open(os.path.join(out, "results.json"), "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    with open(os.path.join(out, "ghl_plan.json"), "w") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
    lines = [f"# Batch {a.batch} from {os.path.basename(a.export)}", "",
             f"{sum(1 for x in results if x['kept'])} kept, {sum(1 for x in results if not x['kept'])} skipped.", "",
             "| Business | City | Result | Template | Notes |", "|---|---|---|---|---|"]
    for x in results:
        if x["kept"]:
            notes = "; ".join(filter(None, ["review copy" if x["needs_review"] else "", "colors pending" if x["colors_pending"] else "",
                                            "site audit pending" if x["website"] else "no website"]))
            lines.append(f"| {x['name']} | {x['city']} | kept | {x['theme']} | {notes} |")
        else:
            lines.append(f"| {x['name']} | {x['city']} | skipped | | {x['reason']} |")
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
