#!/usr/bin/env python3
"""
GHL hand-off for one built preview (preview factory, step 5).

Prints the three GHL calls that put a freshly built demo into the outreach pipeline,
in the order they must run. It calls nothing itself: Claude runs each call with the
GHL connector (execute_operation) and only after the demo URL returns HTTP 200.

  python3 engine/ghl_handoff.py <prospect.json> --contact <ghlContactId> --niche plumbing [--today YYYY-MM-DD]

Order matters:
  1. update-contact  -> Demo Link, Preview Slug/Theme/Expires + niche_* fields (emails read these)
  2. add-tags        -> preview-live, demo-outreach, niche-<key>
  3. Upsert-opportunity -> Website Outreach / Site Sent (this is what starts the Site Sent sequence once published)

The demo page itself pings "[CoWork] Demo Opened -> Engaged" (workflow 4a24f9fd-a392-4562-ae51-cd6245aaea83),
which finds the contact by Preview Slug, so step 1 must always write Preview Slug.
"""
import argparse, datetime as dt, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPELINE_ID = "6cSawIioEDgDdjDD9kMw"          # Website Outreach
STAGE_SITE_SENT = "66ce9d7d-0079-4f73-b84f-9aa40cb29d78"
PREVIEW_DAYS = 16
FIELD_IDS = {                                  # contact custom field ids, Ai Speaks sub-account
    "demo_link": "3qrF6dW2WTo8CJXGYsEh",
    "preview_slug": "VPsQd9ftGsBZwhYlHOhT",
    "preview_theme": "NxBpjZInQpww18tdaBY2",
    "preview_expires": "jZuhNhKU6LHtvsLXeOYm",
    "niche_key": "i8grMQNnsuRgodRUkHFy",
    "niche_name": "Tk4df9iRGuqWLwTP5r4E",
    "niche_pro": "8r6BNkP0vD5I71hvpF84",
    "niche_pro_plural": "Fcx3nwiXEOVj28ydDPXS",
    "niche_customer": "Zz7b1nHtOBlvDVUqyqkE",
    "niche_job_example": "TXC3MSHqnfW96SpBGxJq",
    "niche_urgent_example": "W5aLcVfIC7H3CUd4LBQU",
    "niche_top_jobs": "16uJvV8OhFavDeqX6bed",
    "niche_small_jobs": "YaAY8iJqBJqX9gykbwtg",
    "niche_pro_search": "kcpINKudzBzz5gjskrZi",
}
THEME_LABELS = {"t1": "1 Rapid Response", "t2": "2 Search & Schedule", "t3": "3 Hometown", "t4": "4 Problem Solver",
                "t5": "5 Book-First Pro", "t6": "6 Hot & Cold", "t7": "7 Photo Quote"}


def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prospect")
    ap.add_argument("--contact", required=True, help="GHL contact id")
    ap.add_argument("--niche", default="plumbing")
    ap.add_argument("--today")
    a = ap.parse_args()

    p = json.load(open(a.prospect))
    niche = json.load(open(os.path.join(ROOT, "niches", a.niche, "niche.json")))
    slug = p.get("slug") or slugify(p["name"])
    if re.match(r"(sample|test)-", slug):
        sys.exit("refusing: sample/test slug is not a real prospect")
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    expires = p.get("expires") or (today + dt.timedelta(days=PREVIEW_DAYS)).isoformat()
    theme = p.get("theme", "t1")

    values = {
        "demo_link": f"https://demo.aispeaks.io/{slug}/",
        "preview_slug": slug,
        "preview_theme": THEME_LABELS.get(theme, THEME_LABELS["t1"]),
        "preview_expires": expires,
        **niche.get("ghl_fields", {}),
        **p.get("ghl_fields", {}),            # per-prospect override, rarely needed
    }
    custom = [{"id": FIELD_IDS[k], "field_value": v} for k, v in values.items() if k in FIELD_IDS]
    key = values.get("niche_key", a.niche)

    calls = [
        {"step": 1, "operationId": "update-contact",
         "params": {"path": {"contactId": a.contact}, "body": {"customFields": custom}}},
        {"step": 2, "operationId": "add-tags",
         "params": {"path": {"contactId": a.contact}, "body": {"tags": ["preview-live", "demo-outreach", f"niche-{key}"]}}},
        {"step": 3, "operationId": "Upsert-opportunity",
         "params": {"body": {"pipelineId": PIPELINE_ID, "pipelineStageId": STAGE_SITE_SENT, "contactId": a.contact,
                             "name": f'{p["name"]} · demo', "status": "open"}}},
    ]
    print(json.dumps({"slug": slug, "contact": a.contact, "calls": calls,
                      "then": "remove tag preview-queue (remove-tags)"}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
