# Progress log

Resume from the first phase not marked done. Each entry records what was checked.

## 2026-12-12: MVP phases 1–7 built

### Done and tested

| Phase | Result |
|---|---|
| 1. Foundation | Env-driven settings (SQLite dev / PostgreSQL via `DATABASE_URL`), custom email user, `TenantModel` + `for_business()`, tenant middleware, design tokens, base layout, 403/404/500 pages. |
| 2. Accounts | Registration for pharmacy or PPMV (creates business, main branch, owner), email sign-in with throttling (5 failures / 15 min), POST-only sign-out, own password change, staff add/edit/deactivate/reset, role limits (admins cannot create or edit owners, last owner protected), business settings (discount limits, expiry warning period). |
| 3. Inventory | Seeded configurable schedules (OTC, PHARM, POM, CD), products with search and filters, per-business barcode uniqueness, batches in FEFO order, direct receipt, count adjustment and write-off with reasons, immutable stock movement history. |
| 4. Purchasing | Suppliers, purchases with line entry (batch, manufacture and expiry dates, cost), draft or receive-now, receive later, cancel draft, supplier history. Receiving updates the product's usual cost. |
| 5. POS and sales | Search and barcode Enter-to-add, cart with steppers, role discount limits, payment and change, prescription capture, pharmacist approval by a registered pharmacist's own credentials (throttled), idempotent submission, receipts, sales history (attendants see their own), returns with refund from the price actually paid, restock to the original batch unless expired. |
| 6. Dashboard, reports, audit | Dashboard (today, yesterday, month revenue and gross profit, stock units and value, expired/expiring/low counts, recent sales, alerts). Eight reports with HTML, Excel and PDF. Audit log with filters. |
| 7. Finish and QA | Unvibe audit, browser QA at 1440, 1024, 768 and 390px, 87 automated tests. |

### Automated tests (87, all passing)

FEFO order; expired and same-day-expiry stock never allocated; insufficient stock rejected; database
blocks negative quantity; receipts top up and average cost; expired receipt refused; PPMV cannot
receive, list or sell prescription-only products; POM needs prescription and a registered
pharmacist; attendants need pharmacist approval and failures lock out; pharmacists from another
business cannot approve; discount limits per role; discount split sums exactly; prices come from
the database; payment rules; idempotent resubmission; per-business sale numbers; returns refund
exactly what was paid and never exceed sold quantities; expired batches not restocked; purchases
create batches only when received; every report renders and exports valid XLSX and PDF; report
figures net of returns; role matrix; cross-business access returns 404 for products, batches,
sales, receipts, returns, suppliers, staff and audit entries; registration, sign-in throttling,
inactive users and businesses, open-redirect protection.

### Unvibe audit (phase 7)

- Search list: no gradients, no thick side borders, no `<hr>`, no uppercase eyebrows, no middots,
  no banned fonts, no `transition: all`, no `outline: none`. One fix: the radio-card dot used a
  `radial-gradient`; replaced with a flat fill and inset ring. The loading spinner (infinite
  animation) was removed; loading is shown by the button text ("Completing sale…") and a disabled,
  busy state.
- Contrast: all pairs calculated (see `DESIGN_SYSTEM.md`); lowest text pair is disabled text at
  4.96:1.
- Primary colour: used for the one main action per screen, the current nav item and the selected
  radio card only.
- Fixes from browser QA: a visually hidden table header label escaped its scroll container and
  caused page-level horizontal scroll at 1024px (fixed with `position: relative` on `.table-wrap`);
  stacked table cells clipped long schedule names at 390px (now wrap); filters at 390px now sit two
  per row.
- No horizontal page scroll at 390px on dashboard, POS, sales, sale detail, products, product
  detail, batches, purchases (list, form, detail), reports, audit log or staff.

### Known limits and next steps

- Remaining inline `style` attributes use tokens only (`var(--space-*)`); move them into classes
  when those templates are next touched.
- One branch per business in the UI; branch management and transfers are planned.
- Offline operation and sync are designed for (`Sale.uuid`) but **not implemented**.
- Login throttling uses the in-memory cache locally and the database cache on Vercel (`DJANGO_CACHE=database` elsewhere). `migrate` creates its table.
- Regulatory defaults need review by a qualified Nigerian pharmacist (`REGULATORY_NOTES.md`).
- Not yet tested with a physical barcode scanner or receipt printer; scanners that type and press
  Enter work with the POS search in browser testing.

## 2026-12-12: Vercel deployment support

- Added `vercel.json` (60-second limit for `config/wsgi.py`), `.python-version` (3.13) and
  `.vercelignore`. Vercel detects Django, runs `collectstatic` and serves static files from its CDN.
- Settings: Vercel deployment addresses are trusted automatically; on Vercel the app refuses to
  start without PostgreSQL, keeps no connections open between requests, disables server-side
  cursors (for poolers) and uses the database cache for the login lockout.
- `DATABASE_URL` query options such as `?sslmode=require` now reach the driver.
- WhiteNoise added so any host can serve static files; psycopg moved into `requirements.txt`
  because Vercel installs only that file.
- Checked: Vercel settings with SQLite refuse to start; with a Postgres URL they produce the
  expected hosts, SSL option and cache; CSS, fonts and scripts serve with `DJANGO_DEBUG=false`;
  `check --deploy` raises only the deliberate HSTS-preload warning; 87 tests pass with both the
  memory and database cache.
- Not tested: a real deployment on Vercel and a real PostgreSQL database (none available here).

## 2026-12-12: Fix sign-in on Vercel (missing cache table)

- Symptom: after registering and signing out, signing in on the live site failed. Vercel's logs
  showed a server error: `relation "meditrack_cache" does not exist`.
- Cause: the setup script ran `createcachetable` with local settings (in-memory cache), which
  creates nothing, so the database cache table used by the sign-in lockout was never made.
- Fix: migration `core/0001_cache_table` creates the table, so `migrate` alone prepares a
  database whatever cache the machine running it uses. The setup script now runs only `migrate`.
- Tests: the cache table exists after migrations; sign-in, a failed attempt, sign-out and sign-in
  again work with the database cache. Reproduced the bug on a scratch database and confirmed
  `migrate` adds a working table to a database set up the old way.
