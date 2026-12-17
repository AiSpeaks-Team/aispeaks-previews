# Template matching: plumbing

How the preview factory picks a prospect's template (t1–t7) and brand colors.
Code: `engine/pick_template.py`. It only reads research facts in the
prospect file's `cues` block, and it never invents a fact.

## 1. Research the prospect (facts only, with a source)

Fill `cues` from the prospect's own website first, then a directory listing
(Google/Birdeye/Angi/HomeGuide/YellowPages). Leave a field out if no source
states it. A reviewer's comment is not a business claim.

| Cue | Meaning |
|---|---|
| `emergency_24_7` | The business itself advertises 24/7 or 24-hour service |
| `emergency` | Emergency calls offered, but not round the clock |
| `family_owned` | The business calls itself family owned, or the name says "& Sons" / "and Sons" |
| `year_founded` | Year stated by the business (not a directory's guess) |
| `commercial` | Commercial or construction work is a real share of the business |
| `online_booking` | They take bookings online today |
| `has_website` | A working website of their own was found |
| `services` | List of services as the business words them |
| `niche_mismatch` | Mostly not plumbing (e.g. water-well drilling): do not build a plumbing demo |

## 2. Score each template

| Template | Points |
|---|---|
| t1 Rapid Response | +3 `emergency_24_7` · +1 `emergency` |
| t2 Search & Schedule | +1 base (clean default) · +1 `has_website` and a clear service list (4+ services) |
| t3 Hometown | +3 `family_owned` · +2 founded 25+ years ago · +1 founded 10–24 years ago |
| t4 Problem Solver | +2 repair-heavy services (repipe, slab/leak, sewer line) · +1 `emergency` or `emergency_24_7` |
| t5 Book-First Pro | +3 `commercial` · +1 `online_booking` |
| t6 Hot & Cold | +2 water heaters are a lead service (tankless, water heater listed first or as a category) |
| t7 Photo Quote | +2 no website found · +1 install-heavy services (fixtures, water heater installs, repipes) |

Ties break in this order: t3, t1, t4, t2, t6, t7, t5 (warmest, most specific first).

## 3. Guard rails

- **No emergency service** (neither cue set): t1, t4, t5 and t6 make emergency or
  fast-response claims, so they are only used with `needs_review: true`, and the
  factory tags the contact `preview-needs-review`. The pick falls back to the best
  of t2, t3 and t7 unless the score gap is 3 or more.
- **Rating shown only at 4.5 stars or higher** with a stated review count.
  Lower ratings are left off the page.
- **Owner name, license, year founded** only when the business states them.
- **Home addresses** (a residential street for a sole operator) are never printed.
- `niche_mismatch`: no demo; flag for Alfred.

## 4. Brand colors

1. Take `primary` and `accent` from the prospect's logo or site CSS (hex only).
2. Primary must reach 4.5:1 contrast against white text. If not, it is darkened
   step by step (same hue) until it does.
3. Accent must differ visibly from primary (hue gap 30°+ or lightness gap 0.2+).
   If not, the accent is dropped.
4. No colors found: leave `colors` out. The template keeps its designed palette,
   which is always on-brand for the template.
5. The engine then matches each color's brightness to the template's design
   (`engine/build.py`, `color_overrides`), so contrast stays as designed.
