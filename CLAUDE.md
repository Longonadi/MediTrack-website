# MediTrack — project instructions

MediTrack is a pharmacy and medicine-shop operations platform (Django). These instructions apply to
every task in this repository.

## Mandatory design standard

`unvibe.md` in the project root is the design standard for this project. **Read it before any task
that touches templates, CSS, JavaScript, copy or page structure, and follow it.** Its order of
authority applies: the user's brief > the 11 house rules > the design principles > the finish
defaults. Do not skip, selectively apply or replace its rules. At the end of every phase, run its
audit mode (search list, contrast list, primary-colour count, 390px and 1440px check) and fix what
it finds before calling the phase done.

The project's own decisions under that standard are recorded in `docs/DESIGN_SYSTEM.md`. Use its
tokens; do not add raw hex values, new fonts, new radii or off-scale spacing inside components.

## MediTrack design requirements

- Quality line: *reads like a well-kept dispensary ledger: every figure checkable at a glance, every
  risky action hard to do by accident.* Settle trade-offs with it.
- Fonts: Atkinson Hyperlegible Next (interface) and Atkinson Hyperlegible Mono (batch numbers,
  barcodes, receipt figures). Self-hosted in `static/fonts/`. No other families.
- Palette: cool and restrained. Brand teal (`--accent`) marks only the main action on a screen and
  the current nav item. Status colours always come with a word or icon, never colour alone.
- The one highlight idea (house rule 3) is the **label print**: lot codes, barcodes and expiry dates
  set in the mono face inside a thin outlined box, like a printed carton label. Use it only for
  those values.
- No gradients, eyebrow labels, middot rows, thick side borders, decorative numbering, emoji icons,
  big soft shadows, purple-blue schemes or template hero layouts. Lines only where they do a job
  (tables, form fields, the ledger).
- Every text/background pair must pass WCAG 2.2 AA. Recalculate ratios when a colour changes and
  update the table in `docs/DESIGN_SYSTEM.md`.
- Every control has default, hover, pressed, focus-visible, disabled and loading states; tap targets
  ≥ 44×44px; labels above fields; inline errors next to the field; submit buttons say what they do
  and show progress.
- Responsive at 1440px, 1024px, 768px and 390px with no horizontal page scroll. Wide tables stack
  into labelled rows on phones.
- `prefers-reduced-motion: reduce` removes movement. Motion 150–400ms, opacity/transform only.
- Copy: sentence case, plain verbs, no hype words, no exclamation marks, no "Oops"/"Submit"/"Click
  here".

## Engineering rules

- Every tenant-owned query goes through `for_business(request.business)` or filters on
  `business=request.business`. Never fetch a tenant object by id alone. Add a cross-business test
  for every new view that takes an object id.
- Permissions are declared once in `core/permissions.py` (capability → roles). Views use
  `@require_capability(...)` / `CapabilityRequiredMixin`; templates use `{% if perms_mt.cap %}`.
- Stock only changes through `inventory/services.py` (receive, allocate FEFO, adjust, return).
  Every change writes a `StockMovement`. Expired batches are never sellable. Stock never goes
  negative. Wrap stock changes in `transaction.atomic()` with `select_for_update()`.
- All money is `Decimal`, never float.
- Important actions write an `AuditLog` entry via `audit.services.record()`.
- Regulatory rules are configurable data (`inventory.ProductSchedule`), not hard-coded law. Do not
  invent Nigerian regulations; anything uncertain goes into `docs/REGULATORY_NOTES.md` for
  validation by a qualified Nigerian pharmacist.
- Do not claim a feature works unless it is implemented and tested. Offline sync is designed for,
  not implemented.
- Run tests with `.\.venv\Scripts\python.exe manage.py test` before declaring work done.
- Never commit or print secrets. Configuration comes from environment variables (`.env.example`).

## Layout

- `config/` settings and URLs (details in `docs/ARCHITECTURE.md`)
- `accounts/` businesses, branches, users, roles, registration, staff
- `core/` tenancy middleware, permissions, dashboard, shared templates and template tags
- `inventory/` products, schedules, categories, batches, stock movements, stock services
- `purchasing/` suppliers, purchases, stock receiving
- `sales/` POS, sales, payments, receipts, prescriptions, returns
- `reports/` report builders and Excel/PDF export
- `audit/` audit log
- `docs/` design system, architecture, roadmap, regulatory notes, progress log
