# Mailfilter house style (default)

The neutral, futuristic look a fresh Mailfilter install has. It is the product's own style, not a company brand; an admin can replace it under **System › Branding**. The RHIS house style (`huisstijl/` root) is only a preset there.

## Logo

`mailfilter-mark.svg` is the mark: an envelope whose flap runs into a funnel, so mail goes in and only clean mail comes out. It sits on a rounded square with the cyan-to-violet gradient. `mailfilter-logo-light.svg` and `mailfilter-logo-dark.svg` add the word "Mailfilter" in Archivo Expanded (bold, `font-stretch: 125%`) for light and dark backgrounds.

- Minimum size of the mark: 16 px (the browser icon).
- Keep clear space of a quarter of the mark's width around it.
- On a custom accent colour the web app draws the mark in that colour instead of the gradient.

## Colours

| Token | Light | Dark | Use |
|---|---|---|---|
| Ink (`--ink`, `--nacht`) | `#0B1020` | `#EEF1FA` | Text, dark surfaces |
| Accent (`--accent`) | `#4F46E5` | `#4F46E5` | Main buttons, links, active items |
| Accent text | `#4338CA` | `#A5B4FC` | Accent-coloured text |
| Accent soft | `#E0E7FF` | `#25255A` | Badges, selected rows |
| Surface | `#F7F8FC` | `#070B16` | Page background |
| Raised | `#FFFFFF` | `#0F1629` | Cards, menu |
| Line | `#E3E7F0` | `#1E2A44` | Borders |
| Muted | `#4A5470` | `#8B9AB8` | Secondary text |
| Gradient | `#22D3EE → #6366F1 → #A855F7` | same | Logo mark, active menu bar |

Status colours (ok, warning, error, info) are shared with every theme; see `frontend/src/styles/app.css`.

## Type

Archivo (SIL Open Font License, in `huisstijl/fonts/`). Headings and the word mark use the expanded width (`font-stretch: 125%`), which gives the wide, technical look.
