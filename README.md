# Ai Speaks previews

Prospect demo websites served at `https://demo.aispeaks.io/{slug}/`.

## Layout

| Path | What it is |
| --- | --- |
| `engine/build.py` | Fills a niche pack's templates with one prospect's facts |
| `niches/<niche>/templates/` | The 7 original designs, unchanged |
| `niches/<niche>/niche.json` | Per-template settings: demo names to swap, color variables, claims to verify, theme rules |
| `niches/<niche>/sample-prospect.json` | Fictional example of a prospect file |
| `<slug>/` | A published preview: `index.html` is the chosen theme, `t1/`–`t7/` power the switcher |

## Build one preview

```
python3 engine/build.py path/to/prospect.json --niche plumbing
```

Prospect files are kept out of this repo; only the built pages are published.

## Rules

- Only sourced facts appear. Unknown facts become a dashed "confirm on call" chip.
- Claims listed under `claims_to_verify` must be true for the prospect, or rewritten with the prospect file's `copy` map.
- Every page is `noindex`, carries the Ai Speaks preview bar, a 16-day countdown and an expired state.
- Template designs are never edited by a build.

## Hand-off to GHL (after a preview is live)

Run once the demo URL returns HTTP 200:

```
python3 engine/ghl_handoff.py /home/claude/prospects/<slug>.json --contact <ghlContactId> --niche plumbing
```

It prints three GHL calls to run in order with the GHL connector:
1. `update-contact`: Demo Link, Preview Slug, Preview Theme, Preview Expires and the niche_* fields from `niche.json → ghl_fields`.
2. `add-tags`: `preview-live`, `demo-outreach`, `niche-<key>`. Then remove `preview-queue`.
3. `Upsert-opportunity`: Website Outreach → Site Sent. This starts the Site Sent sequence (once published), so it always runs last.

Sample and test slugs (`sample-*`, `test-*`) are refused.

## Demo opened → Engaged

Every built page (except `sample-*` / `test-*`) sends one POST per browser to the
"[CoWork] Demo Opened → Engaged" inbound webhook (`OPEN_PING_URL` in `engine/build.py`) with
`{slug, page, opened_at}` only: no personal data, no cookies. Add `?noping` to a demo URL to open it without counting.
The workflow finds the contact by Preview Slug, moves the Website Outreach card forward to Engaged
(never backward; prospects who already gave SMS consent only get tagged), tags `demo-opened` and alerts Ali.

## Run a batch from Outscraper

No browser and no per-site approvals: one export file in, built demo sites and reports out.

### Alfred or Ali: make the export (5 minutes)

1. Sign in at outscraper.com (connect@aispeaks.ai) → **Services → Google Maps Scraper**.
2. **Queries**, one per line, trade + city + state, e.g.
   `plumber, Tomball, TX` · `plumber, Cypress, TX` · `plumber, Spring, TX` · `plumber, Magnolia, TX`
3. **Limit per query: 50.** Language English, country United States.
4. Turn on **Enrichments → Emails & Contacts** (adds email, Facebook, Instagram, site title/description).
5. Leave the default columns on. They must include: name, site, phone, full_address, street, city,
   postal_code, state_code, latitude, longitude, time_zone, type, subtypes, category, rating, reviews,
   working_hours, logo, business_status, description, booking_appointment_link, place_id.
6. File format **CSV** (XLSX also works) → **Get Data** → download when the task finishes.
7. Drop the file in the Ai Speaks chat and say **"new batch"**.

Cost: first 500 businesses each 30 days free, then $3 per 1,000; the Emails & Contacts enrichment is billed separately.

### Claude: what happens after the file lands

1. **Dedupe against GHL.** Search GHL contacts by phone and website domain for every row, save the hits as
   `existing.json` (`{"phones": [...], "domains": [...]}`).
2. **Import, pick, build (local only):**
   `python3 engine/outscraper_import.py <export.csv> --batch <n> --existing existing.json`
   - skips: not operating, not plumbing (well drillers, supply stores), franchises/national brands
     (`niche.json → outscraper.blocklist`), lead-gen listings ("near me", names made only of trade + city words),
     chains with 3+ locations in the export, rows with no phone, duplicates, contacts already in GHL;
   - writes one prospect file per business with only stated facts (rating only at 4.5+ with a count,
     year founded only if stated, 24/7 only if the hours or text say so, street printed only if commercial);
   - brand colors from the Google logo image (`engine/logo_colors.py`); if the image can't be downloaded
     here, the template palette stays and the card says "colors pending";
   - picks the template (`engine/pick_template.py`) and builds each demo into `<out>/sites/`;
   - writes `results.json`, `summary.md` and `ghl_plan.json` (contacts to create with tags `batch-<n>-review`
     + `niche-<key>` and the contact's time zone). Nothing is sent to GHL.
3. **Score their current website** (businesses with a site): WebFetch can read any site whose URL came in
   the user's CSV. Run WebFetch on the site with the prompt from
   `python3 engine/site_audit_from_text.py --print-prompt`, save the JSON answer, then
   `python3 engine/site_audit_from_text.py --facts facts.json --write-to <prospect>.json`
   (add `--robots`, `--sitemap-found`, `--llms-found` from fetching those files). Unknowns stay "needs_check".
4. **Review page + Website Opportunity Reports** are regenerated for Alfred.
5. **Only after Alfred says "approve batch <n>":** create the contacts from `ghl_plan.json`, push the demo
   sites live, then run `engine/ghl_handoff.py` per contact after the dry run and his "publish".

Test fixture: `tests/fixtures/outscraper_sample.csv`
(`python3 engine/outscraper_import.py tests/fixtures/outscraper_sample.csv --batch T --out /tmp/bt --today 2026-12-17`).

## Client launch (after the client pays and signs)

The demo becomes the client's real, indexable site in their own GHL sub-account. Nothing here touches GHL.

    python3 engine/client_launch.py clients/<slug>.json --plan gold --domain https://www.clientsite.com
    # -> _launches/<slug>-gold/: site/ (reference copy), ghl/pages/<page>/{seo.json,schema.json,body.html,head_schema.html},
    #    ghl/blog/*.json (create-blog-post drafts), ghl/domain/{robots.txt,llms.txt,sitemap-pages.txt}, CHECKLIST.md, launch_report.json

Plans: silver (5 pages), gold (+ service pages, 3-5 city pages, FAQ, tips + blog posts), platinum/diamond (+ every city, cost guides).
Extra client-file fields used at launch: `launch_cities`, `city_notes` {city: "local notes, 120+ words"}, `prices` {service-slug: "text"},
`license`, `hours`, `og_image`. Blockers (unconfirmed facts, thin city pages, demo assets, demo forms) are listed in the report.

After the domain is live, score the real thing (raw HTML, no JavaScript) for the Signal Delivery Report:

    python3 engine/client_launch.py verify --sitemap https://www.clientsite.com/sitemap.xml
