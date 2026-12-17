# Style lock: PCbro Listing Tracker

Established: 2026-12-17. Source: starter scaffolding (`scripts/generate_palette.py --mood technical --seed 42`) + user preferences (standalone interactive HTML dashboard, encrypted private GitHub Pages).

## Palette
- Background: #070c08 (dark mode default canvas)
- Surface: #111713 (sidebar, panels, cards, inputs)
- Secondary: #1f3424 (subtle active/selected fills, chart band tints)
- Primary: #37844f (primary actions, active indicator, primary trend series)
- On-primary: #ffffff (contrast vs Primary: 4.59, WCAG AA pass)
- Accent: #ab8dd9 (secondary highlight, verified/special badge, secondary series; contrast vs bg: 7.08, vs surface: 6.53)
- Text primary: #eaf5ec (contrast vs bg: 17.62, vs surface: 16.24)
- Text muted: #94a898 (contrast vs bg: 7.81, vs surface: 7.19)
- Border: #1d231e (1px hairline structural dividers, decorative)
- Positive delta: #4ade80 (contrast vs bg: 11.31, vs surface: 10.43)
- Negative delta: #f87171 (contrast vs bg: 7.13, vs surface: 6.57)
- Dark mode: runtime toggle (both modes ship, user-switchable, defaults from `prefers-color-scheme` and persists in `localStorage`)

### Light mode companion (same seed 42)
- Background: #f2faf3
- Surface: #e8f0e9
- Secondary: #cce6d1
- Primary: #37844f (contrast vs On-primary `#ffffff`: 4.59; vs bg: 4.31)
- On-primary: #ffffff
- Accent: #8063ab (contrast vs bg: 4.60, vs On-primary: 4.89)
- Text primary: #151d16 (contrast vs bg: 16.19, vs surface: 14.82)
- Text muted: #4a5e4e (contrast vs bg: 6.58, vs surface: 6.02)
- Border: #d8dfd9
- Positive delta: #166534 (contrast vs bg: 6.70, vs surface: 6.14)
- Negative delta: #b91c1c (contrast vs bg: 6.08, vs surface: 5.57)

## Color contract

Verified via `scripts/check_contrast.py --matrix` for both modes:
- Dark Text-safe (>=4.5): `text/bg`, `text/surface`, `muted/bg`, `muted/surface`, `bg/accent`, `surface/accent`, `primary/on-primary`, `bg/up`, `surface/up`, `bg/down`, `surface/down`
- Dark UI-safe (>=3.0): `bg/primary`, `surface/primary`, `primary/border`
- Dark Decorative (<3.0): `bg/border`, `surface/border`, `bg/surface` (hairlines and surface separation only, never sole state indicator)
- Light Text-safe (>=4.5): `text/bg`, `text/surface`, `muted/bg`, `muted/surface`, `bg/accent`, `primary/on-primary`, `accent/on-primary`, `bg/up`, `surface/up`, `bg/down`, `surface/down`
- Light UI-safe (>=3.0): `bg/primary`, `surface/primary`, `surface/accent`, `primary/border`
- Light Decorative (<3.0): `bg/border`, `surface/border`, `bg/surface`

## Typography
- Display/heading font: `Archivo` (semi-bold/bold, tight tracking `-0.02em`)
- Body font: `IBM Plex Sans` (regular/medium, clean legibility at compact table sizes)
- Data/numeric font: `IBM Plex Mono` (reserved strictly for metrics, timestamps, counts, deltas, RON prices, tabular numerals; never long-form prose)
- Scale: compact app-shell scale (12px labels, 13px table rows, 14px body, 20px section headings, 28px KPI numerals)

## Shape language
- Corner radius: sharp technical corners (`4px` controls/badges, `6px` cards/panels, `2px` table bars)
- Shadow depth: flat, zero decorative drop shadows (depth via `surface` vs `bg` and 1px hairline `border`)
- Border usage: 1px solid hairline borders (`var(--border)`), active/focus rings in `var(--primary)` (2px solid offset)

## Density & spacing
- Base unit: 4px
- Compact/dense card internal padding: `space-4` (16px) for KPI tiles and sidebar rows (`space-3` / 12px for table cells)
- Content panel internal padding: `space-6` (24px) for primary chart container and vault lock card
- Outer grid gaps: `space-4` (16px) to `space-6` (24px), respecting internal <= external
- Overall density: dense, information-heavy analytics app shell
- Section separation: hairline 1px dividers + consistent `surface` cards on `bg` canvas

## Navigation chrome
- Sidebar background: `Surface` (`--surface`) | Content area background: `Background` (`--bg`)
- Topbar: `Background` with 1px `Border` bottom hairline
- Active nav item treatment: `Secondary` fill with 3px `Primary` left border and `Text primary` label
- Inactive hover treatment: subtle `Background` tint shift on `Surface` (pointer-gated)
- Shell density: 36px nav row height, 13px table/control copy

## Reference intelligence
- Design read: Private hardware marketplace analytics dashboard for personal daily monitoring, mode Operate, Technical / builder visual lane.
- Dials: variance 4, motion 3, density 8, art direction 6.
- Foundation: standalone HTML + Chart.js 4 + GSAP 3 + inlined IBM Carbon SVG icons (no build toolchain required for GitHub Pages).
- Anti-references: generic indigo/purple SaaS gradients, floating glassmorphism cards, emoji icons, cluttered multi-widget marketing hero above data.

## Mood descriptors
Crisp, technical, restrained, data-first.

## Assets
- Anchor asset: `design/assets/mark.svg` (geometric stepped trend mark in locked palette)
- Asset style: IBM Carbon 16px/20px outline/filled icons (`design/assets/icons/*.svg`), zero emojis
- Logo: `design/assets/mark.svg` paired with `Archivo` wordmark

## Motion
- Feel: quick and restrained (app-shell track)
- Curves: `power2.out` (GSAP) and `cubic-bezier(0.23, 1, 0.32, 1)` (CSS)
- Durations: 140ms hover/focus transitions, 220ms panel/tab transitions, 260ms vault unlock reveal
- Reduced motion: `prefers-reduced-motion: reduce` disables transforms and keeps instant state changes
- Verified by: `scripts/audit_motion.py`, `scripts/anti_slop_scan.py`, `scripts/taste_score.py`

## Do not
- No em dashes anywhere in shipped UI copy.
- No emojis as UI icons.
- No `transition: all`, `ease-in`, or layout-property animations.
- No plaintext listing data committed to git or published unencrypted.
