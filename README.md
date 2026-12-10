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
