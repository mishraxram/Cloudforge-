# Brand assets

| File | Use |
|---|---|
| `logo-mark.svg` | Icon only (cloud + `>_` + forge spark) — avatars, favicons, docs |
| `logo-light.svg` | Full lockup for light backgrounds (dark wordmark) |
| `logo-dark.svg` | Full lockup for dark backgrounds (light wordmark) |
| `social-preview.png` | GitHub **Social preview** image (1280×640, <1 MB) |
| `wizard-demo.png` | README screenshot of the interactive wizard |

Palette: cyan `#22d3ee` → indigo `#818cf8` → fuchsia `#e879f9` gradient,
amber `#fbbf24` spark, on slate navy. Wordmark: Arial/Helvetica 800.

## Regenerating the PNGs

```bash
pip install Pillow
python3 scripts/brand_images.py   # redraws social-preview.png + wizard-demo.png
```

## Setting the GitHub social preview (one-time, manual — no public API exists)

1. Open <https://github.com/mishraxram/Cloudforge-/settings> → **Social preview** → **Edit**
2. Upload `assets/social-preview.png` (1280×640, 170 KB — within the <1 MB limit)
3. Share the repo URL somewhere to confirm the preview card renders
   (platforms cache previews; use a fresh link/debugger if an old card shows)

The SVG logos are the editable source of truth — if the wordmark changes,
update the SVGs first, then re-run `scripts/brand_images.py`.
