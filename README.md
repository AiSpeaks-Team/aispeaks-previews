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
