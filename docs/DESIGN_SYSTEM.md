# MediTrack design system

Written under `unvibe.md`. Tokens live in `static/css/tokens.css`; components in
`static/css/app.css`.

## Quality line

> Reads like a well-kept dispensary ledger: every figure checkable at a glance, every risky action
> hard to do by accident.

Who uses it: pharmacists, owners and sales attendants at a counter, often on a shared desktop or a
tablet, sometimes on a phone in a stock room. Tasks are repetitive and high-stakes: a misread
strength or an expired batch is a safety problem, not a styling problem. So the look comes from
pharmacy labels and ledgers: dense but calm, square-ish corners, printed-label codes, numbers that
line up.

## Typography

**Atkinson Hyperlegible Next** for the interface and **Atkinson Hyperlegible Mono** for codes.
Why: the family was designed by the Braille Institute so that easily confused characters
(I/l/1, O/0, rn/m, 5/S) stay distinct, which is exactly the failure that causes dispensing errors
when reading drug names, strengths and lot numbers. It is not on the banned list and has a plain,
clinical character without being a generic grotesque. Both are SIL Open Font License variable
fonts, self-hosted (`static/fonts/`), `font-display: swap`, interface face preloaded.

Two weights per screen: 400 and 700 (mono uses 400 and 600 for lot codes).

| Token | rem | px | Line height | Use |
|---|---|---|---|---|
| `--step--1` | 0.8125 | 13 | 1.4 | table captions, helper text (never body copy) |
| `--step-0` | 1.0625 | 17 | 1.5 | body, table cells, inputs |
| `--step-1` | 1.25 | 20 | 1.3 | card titles, section headings |
| `--step-2` | 1.5625 | 25 | 1.2 | page titles |
| `--step-3` | 2 | 32 | 1.1 | dashboard figures, POS total |
| `--step-4` | 2.625 | 42 | 1.05 | sign-in / registration heading |

Headings use `text-wrap: balance`, paragraphs `text-wrap: pretty`, body measure `max-width: 65ch`.
All figures in tables, totals and quantities use `font-variant-numeric: tabular-nums`.

## Colour tokens and contrast (calculated, WCAG 2.2 relative luminance)

Ratios computed with the WCAG formula (script kept in the progress log). AA thresholds: 4.5:1 text,
3:1 large text, UI components and focus rings.

| Token | Hex | Job |
|---|---|---|
| `--bg` | #F3F5F6 | page ground |
| `--surface` | #FFFFFF | panels, tables, inputs |
| `--sunken` | #E9EDEF | table headers, read-only fields |
| `--text` | #14212B | body text |
| `--text-muted` | #4B5B67 | secondary text |
| `--line` | #C9D1D7 | table rules (decorative separators only) |
| `--control` | #7A8792 | input and checkbox borders |
| `--accent` | #0B6152 | the main action, current nav item |
| `--accent-hover` | #084A3F | pressed/hover main action |
| `--accent-soft` | #E3F1EE | selected row, success panel ground |
| `--danger` | #A8261D | expired, out of stock, destructive actions, errors |
| `--danger-soft` | #FBEAE8 | error panel ground |
| `--notice` | #1D4F91 | expiring soon, low stock, information; also focus ring |
| `--notice-soft` | #E7EEF8 | notice panel ground |
| `--ok` | #1C6B3A | in stock, completed |
| `--ok-soft` | #E6F2EA | ok panel ground |
| `--nav-bg` | #14212B | sidebar |
| `--nav-text` | #D9E1E6 | sidebar links |
| `--nav-muted` | #9FB0BC | sidebar secondary text |
| `--nav-focus` | #9CC7FF | focus ring on the sidebar |
| `--disabled-text` / `--disabled-bg` | #55636E / #E2E7EA | disabled controls |
| `--selection` | #BFE0D9 | `::selection` |

| Pair | Ratio | Passes |
|---|---|---|
| text on bg | 14.98:1 | AA/AAA body |
| text on surface | 16.38:1 | AA/AAA body |
| text on sunken | 13.90:1 | AA/AAA body |
| text-muted on surface | 7.02:1 | AA body |
| text-muted on bg | 6.42:1 | AA body |
| text-muted on sunken | 5.96:1 | AA body |
| accent on surface | 7.38:1 | AA body |
| accent on bg | 6.75:1 | AA body |
| white on accent (primary button) | 7.38:1 | AA body |
| white on accent-hover | 10.19:1 | AA body |
| accent on accent-soft | 6.35:1 | AA body |
| danger on surface | 7.09:1 | AA body |
| danger on danger-soft | 6.09:1 | AA body |
| white on danger (destructive button) | 7.09:1 | AA body |
| notice on surface | 8.14:1 | AA body |
| notice on notice-soft | 6.97:1 | AA body |
| ok on surface | 6.53:1 | AA body |
| ok on ok-soft | 5.68:1 | AA body |
| control border on surface | 3.68:1 | AA UI component |
| control border on bg | 3.36:1 | AA UI component |
| focus ring (notice) on surface | 8.14:1 | AA focus |
| focus ring (notice) on bg | 7.44:1 | AA focus |
| focus ring (notice) on accent-soft | 7.01:1 | AA focus |
| nav-text on nav-bg | 12.37:1 | AA body |
| nav-muted on nav-bg | 7.34:1 | AA body |
| white on nav-bg | 16.38:1 | AA body |
| nav-focus ring on nav-bg | 9.38:1 | AA focus |
| text on selection | 11.60:1 | AA body |
| disabled-text on disabled-bg | 4.96:1 | AA body (not required, met anyway) |
| text on accent/notice/danger soft | 14.0:1+ | AA body |

`--line` (1.55:1) is only used for table rules next to text that already carries the structure;
input borders use `--control`, which passes 3:1.

Why no amber for warnings: house rule 7 rules out warm accents. "Expiring soon" and "low stock" use
the cool `--notice` blue with the words "Expiring" / "Low stock" and an icon; red is kept for
states that block a sale (expired, out of stock) so it stays alarming.

## The highlight idea: label print

Lot codes, barcodes and expiry dates are shown in the mono face inside a 1px outlined box with a
4px radius (`.label-print`), like the stamped panel on a carton. It is the only decorative device
in the product, and it does a job: these are the values staff compare against the physical pack.

## Spacing and layout

Scale (`--space-*`): 4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 160 px. Inside a group ≤ 12px; between
groups ≥ 24px. Page max width 1440px; text max 65ch. Phone gutter 16px.

App shell: fixed 248px dark sidebar on ≥ 1024px; below that a top bar with a menu button opens the
same nav as a drawer. Main area uses a 12-column CSS grid where needed.

## Shape and depth

Radii: `--radius-s` 4px (inputs, label print, badges), `--radius-m` 8px (buttons, panels),
`--radius-l` 12px (dialogs, sign-in panel). Nested corners: inner = outer − padding. One shadow,
used only for the mobile drawer and dialog: `0 8px 24px rgb(20 33 43 / .16)`. Panels are separated
by background (`--surface` on `--bg`), not shadows.

## Components

- **Buttons.** Primary (accent fill, one per screen), secondary (surface with control border),
  quiet (text only, underlined on hover), danger (red fill, only in confirmations). Min height
  44px. States: hover darkens, pressed shifts 1px down, focus-visible 3px notice ring offset 2px,
  disabled uses disabled tokens with `cursor: not-allowed`, loading replaces the label with
  "Saving…"-style text on a neutral busy fill, keeps width (`min-width` locked by JS) and sets
  `aria-busy` and `disabled`. No spinner: the words say what is happening.
- **Fields.** Label above, helper text below label, error below field in danger with an icon and
  `aria-describedby`. Inputs 44px high, 1px `--control` border, focus ring as above.
- **Tables.** Sunken header row, 1px `--line` row rules (a ledger: lines do a job here), numeric
  columns right-aligned with tabular figures. Under 640px, tables with `.table--stack` turn into
  labelled rows.
- **Status.** `.status` text with a small icon: in stock (ok), low stock (notice), expiring
  (notice), expired / out of stock (danger), prescription-only (text with Rx icon). Never colour
  alone.
- **Messages.** Flash messages at the top of main content: success (ok-soft), error (danger-soft),
  info (notice-soft), each with an icon and a dismiss button. No side borders.
- **Empty states.** One sentence on what will appear here and the action that creates it.

## Navigation

Sidebar groups (no group headings in capitals): Dashboard, Point of sale, Sales, Inventory
(Products, Batches and expiry, Stock movements), Purchasing (Purchases, Suppliers), Reports, Audit
log, Staff, Business settings. Items are hidden when the role lacks the capability. Current item
has `aria-current="page"` and the accent marker (a filled background, not a side border). Page title
is always an `h1` naming the place; detail pages show a "Back to …" link above the title.

## Screen concepts

- **Dashboard.** Anchor: today's sales figure with transaction count. Next to it: stock alerts
  (expired, expiring, low stock) as counts that link to filtered lists, then recent transactions
  table and an alerts list. Figures are different sizes by importance, not a 3-up identical grid.
- **Inventory.** Search bar (name, generic, barcode) with filters (category, status, stock state)
  above a dense table: product (brand + generic + strength + form), schedule, stock, reorder level,
  price, status. Row links to product detail with batches in FEFO order.
- **POS.** Two panes on desktop: left search (autofocused, barcode scanners type and press Enter)
  with results; right the cart as a ledger with quantity steppers, line totals, discount, payment
  and one primary "Complete sale" button. Prescription-only items open a prescription section in
  the cart. On phones the cart collapses into a sticky total bar that expands.
- **Mobile.** Single column, top bar with menu button, stacked tables, sticky POS total, 44px
  targets, no horizontal scroll at 390px.

## Motion

Hover/press 150ms, drawer and message reveal 250ms, `ease-out`, transform/opacity only, ≤ 16px
travel. `prefers-reduced-motion: reduce` sets transitions to opacity-only and removes transforms.
